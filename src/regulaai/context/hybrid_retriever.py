"""Hybrid Retrieval: SQLite FTS5 BM25 + dense cosine vectors + RRF (k=60) + light reranker."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from regulaai.gateway.providers import cosine_similarity, deterministic_embed
from regulaai.schemas import Citation

_STOPWORDS = {
    "el", "la", "los", "las", "de", "del", "en", "y", "o", "un", "una", "por", "para", "con",
    "que", "cual", "cuales", "como", "es", "son", "si", "se", "al", "the", "of", "in", "to",
    "for", "and", "or", "is", "are", "what", "how", "when", "does", "do", "a", "an", "on", "at",
}


def _fts_query_terms(text: str) -> str:
    tokens = re.findall(r"[a-zA-Z0-9áéíóúÁÉÍÓÚñÑ]{2,}", text.lower())
    filtered = [t for t in tokens if t not in _STOPWORDS][:12]
    if not filtered:
        return ""
    # Escape FTS5 special operators by wrapping each term in double quotes.
    return " OR ".join(f'"{t}"' for t in filtered)


class HybridRetriever:
    """Combines lexical FTS5 BM25 and dense cosine similarity via Reciprocal Rank Fusion."""

    def __init__(self, db_path: Path, rrf_k: int = 60) -> None:
        self.db_path = db_path
        self.rrf_k = rrf_k

    def retrieve(self, query: str, top_k: int = 5) -> tuple[list[Citation], float]:
        """Return (ranked_citations, max_semantic_relevance) for abstention gating."""
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                """
                SELECT chunk_id, doc_id, title, regulation, category,
                       section, content, contextual_text, embedding_json
                FROM doc_chunks
                """
            ).fetchall()
            if not rows:
                return [], 0.0

            q_emb = deterministic_embed(query)
            by_id: dict[str, sqlite3.Row] = {r["chunk_id"]: r for r in rows}

            # 1. Lexical ranking via SQLite FTS5 BM25 (lower bm25 score = better match).
            bm25_ranks: dict[str, int] = {}
            fts_q = _fts_query_terms(query)
            if fts_q:
                try:
                    fts_rows = conn.execute(
                        """
                        SELECT chunk_id, bm25(doc_chunks_fts) AS rank_score
                        FROM doc_chunks_fts
                        WHERE doc_chunks_fts MATCH ?
                        ORDER BY rank_score ASC
                        LIMIT 20
                        """,
                        (fts_q,),
                    ).fetchall()
                    for idx, fr in enumerate(fts_rows, start=1):
                        bm25_ranks[fr["chunk_id"]] = idx
                except sqlite3.OperationalError:
                    bm25_ranks = {}

            # 2. Dense vector similarity ranking.
            vec_scores: list[tuple[str, float]] = []
            for r in rows:
                emb = json.loads(r["embedding_json"])
                sim = cosine_similarity(q_emb, emb)
                vec_scores.append((r["chunk_id"], sim))
            vec_scores.sort(key=lambda item: item[1], reverse=True)
            vec_ranks = {cid: idx for idx, (cid, _) in enumerate(vec_scores[:20], start=1)}
            vec_sim_map = dict(vec_scores)
            max_sim = vec_scores[0][1] if vec_scores else 0.0

            # 3. Reciprocal Rank Fusion + lightweight domain-code / section reranker.
            q_lower = query.lower()
            fused: list[tuple[float, str]] = []
            for cid, row in by_id.items():
                score = 0.0
                if cid in bm25_ranks:
                    score += 1.0 / (self.rrf_k + bm25_ranks[cid])
                if cid in vec_ranks:
                    score += 1.0 / (self.rrf_k + vec_ranks[cid])
                if score == 0.0:
                    continue
                # Light reranker bonus when query explicitly cites doc code, category, or key acronym.
                bonus = 0.0
                if row["doc_id"].lower() in q_lower:
                    bonus += 0.015
                if row["category"].replace("_", " ") in q_lower:
                    bonus += 0.005
                for token in re.findall(r"[a-z0-9]{3,}", q_lower):
                    if token in row["title"].lower() or token in row["section"].lower():
                        bonus += 0.003
                fused.append((score + bonus, cid))

            fused.sort(key=lambda item: item[0], reverse=True)
            # If query has zero lexical overlap and weak vector similarity, surface empty relevance.
            lexical_hit_count = len(bm25_ranks)
            effective_relevance = max_sim if lexical_hit_count > 0 else max_sim * 0.55

            citations: list[Citation] = []
            for rrf_score, cid in fused[:top_k]:
                row = by_id[cid]
                # Blend normalized score for UI display clarity while preserving RRF ordering.
                sim_val = max(0.0, vec_sim_map.get(cid, 0.0))
                display_score = round(min(1.0, rrf_score * 18.0 + sim_val * 0.35), 4)
                snippet = row["content"].strip()
                if len(snippet) > 460:
                    snippet = snippet[:460].rsplit(" ", 1)[0] + "..."
                citations.append(
                    Citation(
                        chunk_id=cid,
                        doc_id=row["doc_id"],
                        title=row["title"],
                        regulation=row["regulation"],
                        section=row["section"],
                        snippet=snippet,
                        score=display_score,
                        bm25_rank=bm25_ranks.get(cid),
                        vector_rank=vec_ranks.get(cid),
                    )
                )
            return citations, round(effective_relevance, 4)
        finally:
            conn.close()

    def get_document_chunks(self, doc_id: str) -> dict[str, object] | None:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                """
                SELECT chunk_id, doc_id, title, regulation, category, section, content
                FROM doc_chunks WHERE doc_id = ? ORDER BY chunk_id ASC
                """,
                (doc_id,),
            ).fetchall()
            if not rows:
                return None
            first = rows[0]
            return {
                "doc_id": first["doc_id"],
                "title": first["title"],
                "regulation": first["regulation"],
                "category": first["category"],
                "chunks": [dict(r) for r in rows],
            }
        finally:
            conn.close()
