"""SQLite persistence for traces, spans, HITL actions, feedback events, and A/B arena."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from regulaai.schemas import QueryResponse, WriteActionProposal


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ObservabilityStore:
    """Stores full request lineage for auditing, cost attribution, and feedback curation."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        return conn

    def record_trace(self, resp: QueryResponse, query_redacted: str) -> None:
        conn = self._conn()
        try:
            conn.execute(
                """
                INSERT OR REPLACE INTO traces (
                    trace_id, created_at, tenant_scope, stage_preset, provider_used,
                    model_used, model_tier, route, cache_status, input_guardrail,
                    output_guardrail, query_redacted, answer, prompt_version, prompt_hash,
                    ttft_ms, tpot_ms, total_latency_ms, input_tokens, output_tokens,
                    estimated_cost_usd, spans_json, citations_json, sql_evidence_json,
                    response_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resp.trace_id,
                    resp.created_at or utc_now_iso(),
                    resp.tenant_scope,
                    resp.stage_preset,
                    resp.provider_used,
                    resp.model_used,
                    resp.model_tier,
                    resp.route,
                    resp.cache_status,
                    resp.input_guardrail,
                    resp.output_guardrail,
                    query_redacted,
                    resp.answer,
                    resp.prompt_version,
                    resp.prompt_hash,
                    resp.ttft_ms,
                    resp.tpot_ms,
                    resp.total_latency_ms,
                    resp.input_tokens,
                    resp.output_tokens,
                    resp.estimated_cost_usd,
                    json.dumps([s.model_dump() for s in resp.spans]),
                    json.dumps([c.model_dump() for c in resp.citations]),
                    json.dumps([e.model_dump() for e in resp.sql_evidence]),
                    resp.model_dump_json(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def list_traces(self, limit: int = 40) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute(
                """
                SELECT trace_id, created_at, tenant_scope, stage_preset, provider_used,
                       model_used, model_tier, route, cache_status, input_guardrail,
                       output_guardrail, query_redacted, prompt_version, prompt_hash,
                       ttft_ms, tpot_ms, total_latency_ms, input_tokens, output_tokens,
                       estimated_cost_usd, spans_json, citations_json, sql_evidence_json
                FROM traces ORDER BY created_at DESC, rowid DESC LIMIT ?
                """,
                (max(1, min(limit, 200)),),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["spans"] = json.loads(d.pop("spans_json"))
                d["citations_count"] = len(json.loads(d.pop("citations_json")))
                d["sql_tables"] = [ev["table"] for ev in json.loads(d.pop("sql_evidence_json"))]
                out.append(d)
            return out
        finally:
            conn.close()

    def save_hitl_action(self, action: WriteActionProposal) -> None:
        conn = self._conn()
        try:
            conn.execute(
                """
                INSERT INTO hitl_actions (
                    action_id, trace_id, tenant_scope, action_type, severity, title,
                    regulation_refs_json, rationale, payload_json, status,
                    reviewer_note, created_at, decided_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    action.action_id,
                    action.trace_id,
                    action.tenant_scope,
                    action.action_type,
                    action.severity,
                    action.title,
                    json.dumps(action.regulation_refs),
                    action.rationale,
                    json.dumps(action.payload),
                    action.status,
                    action.reviewer_note,
                    action.created_at or utc_now_iso(),
                    action.decided_at,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def list_hitl_actions(self, limit: int = 50) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute(
                "SELECT * FROM hitl_actions ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["regulation_refs"] = json.loads(d.pop("regulation_refs_json"))
                d["payload"] = json.loads(d.pop("payload_json"))
                out.append(d)
            return out
        finally:
            conn.close()

    def decide_hitl_action(
        self, action_id: str, decision: str, reviewer_note: str
    ) -> dict[str, Any] | None:
        conn = self._conn()
        try:
            existing = conn.execute(
                "SELECT * FROM hitl_actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            if not existing:
                return None
            decided_at = utc_now_iso()
            conn.execute(
                """
                UPDATE hitl_actions
                SET status = ?, reviewer_note = ?, decided_at = ?
                WHERE action_id = ?
                """,
                (decision, reviewer_note, decided_at, action_id),
            )
            conn.commit()
            updated = conn.execute(
                "SELECT * FROM hitl_actions WHERE action_id = ?", (action_id,)
            ).fetchone()
            d = dict(updated)
            d["regulation_refs"] = json.loads(d.pop("regulation_refs_json"))
            d["payload"] = json.loads(d.pop("payload_json"))
            return d
        finally:
            conn.close()

    def record_feedback(
        self,
        *,
        trace_id: str,
        rating: str,
        reason_tag: str,
        user_edit: str | None = None,
        implicit_signal: str | None = None,
    ) -> dict[str, Any]:
        fb_id = f"fb-{uuid.uuid4().hex[:10]}"
        ts = utc_now_iso()
        conn = self._conn()
        try:
            exists = conn.execute("SELECT 1 FROM traces WHERE trace_id = ?", (trace_id,)).fetchone()
            if not exists:
                raise LookupError(f"trace_id not found: {trace_id}")
            conn.execute(
                """
                INSERT INTO feedback_events (
                    feedback_id, trace_id, rating, reason_tag, user_edit, implicit_signal, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (fb_id, trace_id, rating, reason_tag, user_edit, implicit_signal, ts),
            )
            conn.commit()
            return {
                "feedback_id": fb_id,
                "trace_id": trace_id,
                "rating": rating,
                "reason_tag": reason_tag,
                "user_edit": user_edit,
                "implicit_signal": implicit_signal,
                "created_at": ts,
            }
        finally:
            conn.close()

    def list_feedback(self, limit: int = 50) -> list[dict[str, Any]]:
        conn = self._conn()
        try:
            rows = conn.execute(
                """
                SELECT f.*, t.query_redacted, t.stage_preset, t.route, t.answer
                FROM feedback_events f
                LEFT JOIN traces t ON t.trace_id = f.trace_id
                ORDER BY f.created_at DESC, f.rowid DESC LIMIT ?
                """,
                (max(1, min(limit, 200)),),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def record_arena_comparison(
        self, comparison_id: str, query_text: str, stage_a: str, stage_b: str, trace_a: str, trace_b: str
    ) -> None:
        conn = self._conn()
        try:
            conn.execute(
                """
                INSERT INTO arena_comparisons (
                    comparison_id, query_text, stage_a, stage_b, trace_a_id, trace_b_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (comparison_id, query_text, stage_a, stage_b, trace_a, trace_b, utc_now_iso()),
            )
            conn.commit()
        finally:
            conn.close()

    def vote_arena(self, comparison_id: str, winner: str, note: str) -> dict[str, Any] | None:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT * FROM arena_comparisons WHERE comparison_id = ?", (comparison_id,)
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE arena_comparisons SET winner = ?, note = ? WHERE comparison_id = ?",
                (winner, note, comparison_id),
            )
            conn.commit()
            updated = conn.execute(
                "SELECT * FROM arena_comparisons WHERE comparison_id = ?", (comparison_id,)
            ).fetchone()
            return dict(updated)
        finally:
            conn.close()
