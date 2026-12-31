"""Multi-tier tenant-scoped Exact (SHA-256) + Semantic Cosine Cache (Chip Huyen Ch. 9 & 10)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from regulaai.gateway.providers import cosine_similarity, deterministic_embed
from regulaai.schemas import CacheStatus, RouteType


class TieredCache:
    """Strictly partitions cache entries by (tenant_scope, stage_preset, route) to prevent leaks."""

    def __init__(self, db_path: Path, semantic_threshold: float = 0.90, ttl_seconds: int = 3600) -> None:
        self.db_path = db_path
        self.semantic_threshold = semantic_threshold
        self.ttl_seconds = ttl_seconds

    @staticmethod
    def _normalize(query: str) -> str:
        return " ".join(query.strip().lower().split())

    def _query_hash(self, query: str) -> str:
        return hashlib.sha256(self._normalize(query).encode("utf-8")).hexdigest()

    def lookup(
        self,
        *,
        query: str,
        tenant_scope: str,
        stage_preset: str,
        route: RouteType,
    ) -> tuple[CacheStatus, dict[str, Any] | None, float | None]:
        """Check exact hash first, then scoped cosine similarity. Disabled for AGENTIC_WRITE."""
        if route in ("AGENTIC_WRITE", "OUT_OF_SCOPE"):
            return "BYPASSED", None, None

        now = time.time()
        min_created = now - self.ttl_seconds
        q_hash = self._query_hash(query)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            exact = conn.execute(
                """
                SELECT response_json FROM cache_entries
                WHERE tenant_scope = ? AND stage_preset = ? AND route = ?
                  AND query_hash = ? AND created_at >= ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (tenant_scope, stage_preset, route, q_hash, min_created),
            ).fetchone()
            if exact:
                return "EXACT_HIT", json.loads(exact["response_json"]), 1.0

            q_emb = deterministic_embed(query)
            candidates = conn.execute(
                """
                SELECT embedding_json, response_json FROM cache_entries
                WHERE tenant_scope = ? AND stage_preset = ? AND route = ? AND created_at >= ?
                ORDER BY created_at DESC LIMIT 100
                """,
                (tenant_scope, stage_preset, route, min_created),
            ).fetchall()
            best_sim = -1.0
            best_payload: dict[str, Any] | None = None
            for row in candidates:
                sim = cosine_similarity(q_emb, json.loads(row["embedding_json"]))
                if sim > best_sim:
                    best_sim = sim
                    best_payload = json.loads(row["response_json"])
            if best_payload is not None and best_sim >= self.semantic_threshold:
                return "SEMANTIC_HIT", best_payload, round(best_sim, 4)
            return "MISS", None, round(best_sim, 4) if best_sim > 0 else None
        finally:
            conn.close()

    def store(
        self,
        *,
        query: str,
        tenant_scope: str,
        stage_preset: str,
        route: RouteType,
        response_payload: dict[str, Any],
    ) -> None:
        if route in ("AGENTIC_WRITE", "OUT_OF_SCOPE"):
            return
        cache_key = str(uuid.uuid4())
        q_hash = self._query_hash(query)
        emb = deterministic_embed(query)
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            conn.execute(
                """
                INSERT INTO cache_entries (
                    cache_key, tenant_scope, stage_preset, route, query_text,
                    query_hash, embedding_json, response_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cache_key,
                    tenant_scope,
                    stage_preset,
                    route,
                    query,
                    q_hash,
                    json.dumps(emb),
                    json.dumps(response_payload),
                    time.time(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def clear(self) -> None:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            conn.execute("DELETE FROM cache_entries")
            conn.commit()
        finally:
            conn.close()
