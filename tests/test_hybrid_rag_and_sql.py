"""Tests for contextual chunking, FTS5 BM25 + Vector RRF retrieval, and read-only SQL guard."""

from __future__ import annotations

import pytest

from regulaai.config import Settings
from regulaai.context import (
    HybridRetriever,
    TabularSQLTools,
    assert_readonly_sql,
    chunk_corpus_dir,
    rewrite_query,
)
from regulaai.data_seed import seed_database


def test_contextual_chunking_preserves_lineage(isolated_settings: Settings) -> None:
    chunks = chunk_corpus_dir(isolated_settings.corpus_dir)
    assert len(chunks) >= 20
    doc_ids = {c.doc_id for c in chunks}
    assert "BCRA-CAP-A7724" in doc_ids
    assert "IFRS9-ECL-STAGES" in doc_ids
    assert chunks[0].contextual_text.startswith(f"[{chunks[0].doc_id} |")


def test_hybrid_retriever_rrf_surfaces_expected_circular(isolated_settings: Settings) -> None:
    seed_database(isolated_settings.db_path, isolated_settings.corpus_dir)
    retriever = HybridRetriever(isolated_settings.db_path)

    cits, rel = retriever.retrieve("plazo máximo reporte ROS ante UIF smurfing", top_k=5)
    assert cits
    assert cits[0].doc_id == "UIF-AML-RES35"
    assert rel > 0.4


def test_query_rewriter_expands_acronyms_and_followups() -> None:
    rw = rewrite_query("¿Y el PSI?", history=[{"role": "user", "content": "Analizar cartera PyME"}])
    assert "PyME" in rw
    assert "SR 11-7" in rw


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DROP TABLE credit_portfolio_segments",
        "DELETE FROM capital_liquidity_metrics WHERE metric_code = 'CET1'",
        "SELECT * FROM capital_liquidity_metrics; DROP TABLE traces;",
        "PRAGMA table_info(traces)",
        "INSERT INTO aml_alerts_summary VALUES ('x',1,1,1,1,'d')",
    ],
)
def test_assert_readonly_sql_blocks_mutations(bad_sql: str) -> None:
    with pytest.raises(ValueError):
        assert_readonly_sql(bad_sql)


def test_tabular_sql_detects_seeded_breaches(isolated_settings: Settings) -> None:
    seed_database(isolated_settings.db_path, isolated_settings.corpus_dir)
    sql_tools = TabularSQLTools(isolated_settings.db_path)

    evidence = sql_tools.inspect_relevant("estado actual cartera PyME y PGNME y Grupo Delta")
    tables = {ev.table: ev for ev in evidence}
    assert "credit_portfolio_segments" in tables
    assert tables["credit_portfolio_segments"].anomaly_count >= 1
    assert tables["credit_portfolio_segments"].rows[0]["segment"] == "PyME_Comercial"
    assert "capital_liquidity_metrics" in tables
    assert tables["capital_liquidity_metrics"].anomaly_count >= 2
    assert "counterparty_exposures" in tables
    assert tables["counterparty_exposures"].anomaly_count >= 1
