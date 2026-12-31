"""SQLite schema seeding for regulatory corpus (FTS5 + embeddings) and financial SQL tables."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from regulaai.context.chunking import chunk_corpus_dir
from regulaai.gateway.providers import deterministic_embed

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS doc_chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    title TEXT NOT NULL,
    regulation TEXT NOT NULL,
    category TEXT NOT NULL,
    section TEXT NOT NULL,
    content TEXT NOT NULL,
    contextual_text TEXT NOT NULL,
    embedding_json TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS doc_chunks_fts USING fts5(
    chunk_id UNINDEXED,
    doc_id,
    regulation,
    section,
    contextual_text
);

CREATE TABLE IF NOT EXISTS credit_portfolio_segments (
    segment TEXT PRIMARY KEY,
    exposure_usd_m REAL NOT NULL,
    npl_90d_pct REAL NOT NULL,
    stage2_share_pct REAL NOT NULL,
    provision_coverage_pct REAL NOT NULL,
    psi_drift REAL NOT NULL,
    as_of_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS capital_liquidity_metrics (
    metric_code TEXT PRIMARY KEY,
    current_value_pct REAL NOT NULL,
    regulatory_min_pct REAL NOT NULL,
    internal_warning_pct REAL NOT NULL,
    as_of_date TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS aml_alerts_summary (
    corridor TEXT PRIMARY KEY,
    open_alerts INTEGER NOT NULL,
    high_risk_structuring_cases INTEGER NOT NULL,
    oldest_pending_days INTEGER NOT NULL,
    total_flagged_usd REAL NOT NULL,
    as_of_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS counterparty_exposures (
    group_name TEXT PRIMARY KEY,
    is_related_party INTEGER NOT NULL,
    collateral_type TEXT NOT NULL,
    tier1_exposure_pct REAL NOT NULL,
    exposure_usd_m REAL NOT NULL,
    as_of_date TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cache_entries (
    cache_key TEXT PRIMARY KEY,
    tenant_scope TEXT NOT NULL,
    stage_preset TEXT NOT NULL,
    route TEXT NOT NULL,
    query_text TEXT NOT NULL,
    query_hash TEXT NOT NULL,
    embedding_json TEXT NOT NULL,
    response_json TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS traces (
    trace_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    tenant_scope TEXT NOT NULL,
    stage_preset TEXT NOT NULL,
    provider_used TEXT NOT NULL,
    model_used TEXT NOT NULL,
    model_tier TEXT NOT NULL,
    route TEXT NOT NULL,
    cache_status TEXT NOT NULL,
    input_guardrail TEXT NOT NULL,
    output_guardrail TEXT NOT NULL,
    query_redacted TEXT NOT NULL,
    answer TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    prompt_hash TEXT NOT NULL,
    ttft_ms REAL NOT NULL,
    tpot_ms REAL NOT NULL,
    total_latency_ms REAL NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    estimated_cost_usd REAL NOT NULL,
    spans_json TEXT NOT NULL,
    citations_json TEXT NOT NULL,
    sql_evidence_json TEXT NOT NULL,
    response_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hitl_actions (
    action_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    tenant_scope TEXT NOT NULL,
    action_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    regulation_refs_json TEXT NOT NULL,
    rationale TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL,
    reviewer_note TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS feedback_events (
    feedback_id TEXT PRIMARY KEY,
    trace_id TEXT NOT NULL,
    rating TEXT NOT NULL,
    reason_tag TEXT NOT NULL,
    user_edit TEXT,
    implicit_signal TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS arena_comparisons (
    comparison_id TEXT PRIMARY KEY,
    query_text TEXT NOT NULL,
    stage_a TEXT NOT NULL,
    stage_b TEXT NOT NULL,
    trace_a_id TEXT NOT NULL,
    trace_b_id TEXT NOT NULL,
    winner TEXT,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def seed_database(db_path: Path, corpus_dir: Path, *, force_reindex: bool = False) -> dict[str, int]:
    """Initialize all SQLite tables, index corpus chunks + FTS5 + vectors, and seed telemetry."""
    conn = _connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)

        existing_chunks = conn.execute("SELECT COUNT(*) FROM doc_chunks").fetchone()[0]
        if force_reindex or existing_chunks == 0:
            chunks = chunk_corpus_dir(corpus_dir)
            conn.execute("DELETE FROM doc_chunks")
            conn.execute("DELETE FROM doc_chunks_fts")
            for ch in chunks:
                emb = deterministic_embed(ch.contextual_text)
                conn.execute(
                    """
                    INSERT INTO doc_chunks (
                        chunk_id, doc_id, title, regulation, category,
                        section, content, contextual_text, embedding_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ch.chunk_id,
                        ch.doc_id,
                        ch.title,
                        ch.regulation,
                        ch.category,
                        ch.section,
                        ch.content,
                        ch.contextual_text,
                        json.dumps(emb),
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO doc_chunks_fts (
                        chunk_id, doc_id, regulation, section, contextual_text
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (ch.chunk_id, ch.doc_id, ch.regulation, ch.section, ch.contextual_text),
                )

        if conn.execute("SELECT COUNT(*) FROM credit_portfolio_segments").fetchone()[0] == 0:
            conn.executemany(
                """
                INSERT INTO credit_portfolio_segments VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("Corporativo_AAA", 420.5, 1.4, 6.2, 88.0, 0.08, "2026-12-30"),
                    ("PyME_Comercial", 185.2, 6.8, 19.4, 58.0, 0.29, "2026-12-30"),
                    ("Consumo_Personal", 132.0, 4.9, 14.5, 71.5, 0.16, "2026-12-30"),
                    ("Hipotecario_UVA", 264.8, 1.8, 7.1, 82.0, 0.07, "2026-12-30"),
                ],
            )

        if conn.execute("SELECT COUNT(*) FROM capital_liquidity_metrics").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO capital_liquidity_metrics VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("CET1", 11.4, 7.0, 9.5, "2026-12-30", "OK"),
                    ("TIER1", 12.1, 8.5, 10.0, "2026-12-30", "OK"),
                    ("TOTAL_CAPITAL", 13.8, 10.5, 11.5, "2026-12-30", "OK"),
                    ("LCR", 104.2, 100.0, 110.0, "2026-12-30", "WARNING"),
                    ("NSFR", 109.5, 100.0, 105.0, "2026-12-30", "OK"),
                    ("PGNME_ACTIVA", 4.6, 4.0, 3.5, "2026-12-30", "BREACH"),
                ],
            )

        if conn.execute("SELECT COUNT(*) FROM aml_alerts_summary").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO aml_alerts_summary VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("Domestic_Wire_AR", 19, 3, 48, 84500.0, "2026-12-30"),
                    ("Cash_Branch_Retail", 27, 6, 92, 142300.0, "2026-12-30"),
                    ("CrossBorder_Crypto_OTC", 14, 9, 142, 468000.0, "2026-12-30"),
                    ("Trade_Finance_Export", 5, 1, 31, 61000.0, "2026-12-30"),
                ],
            )

        if conn.execute("SELECT COUNT(*) FROM counterparty_exposures").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO counterparty_exposures VALUES (?, ?, ?, ?, ?, ?)",
                [
                    ("Grupo_Andes_Energy", 0, "autoliquidable", 18.4, 152.0, "2026-12-30"),
                    ("Grupo_Pampa_Agro", 0, "sin_garantia", 12.1, 100.2, "2026-12-30"),
                    ("Grupo_Delta_Vinculado", 1, "sin_garantia", 6.2, 51.3, "2026-12-30"),
                    ("Grupo_Sur_Tech", 0, "sin_garantia", 9.4, 77.8, "2026-12-30"),
                ],
            )

        conn.commit()
        return {
            "chunks": conn.execute("SELECT COUNT(*) FROM doc_chunks").fetchone()[0],
            "docs": conn.execute("SELECT COUNT(DISTINCT doc_id) FROM doc_chunks").fetchone()[0],
            "portfolio_rows": conn.execute(
                "SELECT COUNT(*) FROM credit_portfolio_segments"
            ).fetchone()[0],
            "capital_rows": conn.execute("SELECT COUNT(*) FROM capital_liquidity_metrics").fetchone()[0],
            "aml_rows": conn.execute("SELECT COUNT(*) FROM aml_alerts_summary").fetchone()[0],
            "counterparty_rows": conn.execute(
                "SELECT COUNT(*) FROM counterparty_exposures"
            ).fetchone()[0],
        }
    finally:
        conn.close()
