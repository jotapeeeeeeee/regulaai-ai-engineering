"""Read-only parameterized SQL telemetry tools for Tabular RAG (Chip Huyen Ch. 6)."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from regulaai.schemas import SqlEvidence

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|VACUUM|PRAGMA|REINDEX)\b",
    re.IGNORECASE,
)


def assert_readonly_sql(sql: str) -> None:
    """Reject any mutating, DDL, pragma, or multi-statement SQL string."""
    stripped = sql.strip()
    if not stripped.upper().startswith("SELECT "):
        raise ValueError("Only single SELECT queries are allowed on telemetry tables")
    if ";" in stripped.rstrip(";"):
        raise ValueError("Multiple SQL statements are forbidden")
    if _FORBIDDEN_SQL_RE.search(stripped):
        raise ValueError("Mutating or administrative SQL keywords are forbidden")


class TabularSQLTools:
    """Executes safe, allowlisted, parameterized read-only inspections over risk telemetry."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    def _run_select(
        self, tool_name: str, table: str, sql: str, params: list[Any], anomaly_fn: Any
    ) -> SqlEvidence:
        assert_readonly_sql(sql)
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()
        anomalies = sum(1 for r in rows if anomaly_fn(r))
        return SqlEvidence(
            tool_name=tool_name,
            table=table,
            sql=sql.strip(),
            params=params,
            rows=rows,
            anomaly_count=anomalies,
        )

    def inspect_relevant(self, query: str) -> list[SqlEvidence]:
        """Select and execute only the operational SQL tools relevant to the query."""
        q = query.lower()
        results: list[SqlEvidence] = []

        if any(
            k in q
            for k in (
                "capital", "cet1", "tier 1", "tier1", "lcr", "nsfr", "liquidez", "liquidity",
                "pgnme", "pgme", "moneda extranjera", "fx", "rpc", "breach", "incumplimiento", "estado",
            )
        ):
            results.append(
                self._run_select(
                    tool_name="inspect_capital_liquidity",
                    table="capital_liquidity_metrics",
                    sql=(
                        "SELECT metric_code, current_value_pct, regulatory_min_pct, "
                        "internal_warning_pct, status, as_of_date "
                        "FROM capital_liquidity_metrics ORDER BY metric_code"
                    ),
                    params=[],
                    anomaly_fn=lambda r: r.get("status") in ("BREACH", "WARNING"),
                )
            )

        if any(
            k in q
            for k in (
                "cartera", "portfolio", "mora", "npl", "pyme", "stage 3", "stage 2",
                "ifrs", "niif", "provision", "cobertura", "psi", "drift", "deriva",
                "recalibr", "segmento", "corporativo", "consumo", "hipotecario",
            )
        ):
            segment_filter = None
            for seg_key, seg_val in (
                ("pyme", "PyME_Comercial"),
                ("corporativo", "Corporativo_AAA"),
                ("consumo", "Consumo_Personal"),
                ("hipotecario", "Hipotecario_UVA"),
            ):
                if seg_key in q:
                    segment_filter = seg_val
                    break
            if segment_filter:
                sql = (
                    "SELECT segment, exposure_usd_m, npl_90d_pct, stage2_share_pct, "
                    "provision_coverage_pct, psi_drift, as_of_date "
                    "FROM credit_portfolio_segments WHERE segment = ?"
                )
                params: list[Any] = [segment_filter]
            else:
                sql = (
                    "SELECT segment, exposure_usd_m, npl_90d_pct, stage2_share_pct, "
                    "provision_coverage_pct, psi_drift, as_of_date "
                    "FROM credit_portfolio_segments ORDER BY npl_90d_pct DESC"
                )
                params = []
            results.append(
                self._run_select(
                    tool_name="inspect_credit_portfolio",
                    table="credit_portfolio_segments",
                    sql=sql,
                    params=params,
                    anomaly_fn=lambda r: r.get("provision_coverage_pct", 100) < 65.0
                    or r.get("psi_drift", 0.0) > 0.25,
                )
            )

        if any(
            k in q
            for k in (
                "aml", "uif", "ros", "lavado", "smurfing", "estructuracion", "crypto", "cripto",
                "otc", "alerta", "corredor", "corridor", "transfronterizo",
            )
        ):
            results.append(
                self._run_select(
                    tool_name="inspect_aml_alerts",
                    table="aml_alerts_summary",
                    sql=(
                        "SELECT corridor, open_alerts, high_risk_structuring_cases, "
                        "oldest_pending_days, total_flagged_usd, as_of_date "
                        "FROM aml_alerts_summary ORDER BY oldest_pending_days DESC"
                    ),
                    params=[],
                    anomaly_fn=lambda r: r.get("oldest_pending_days", 0) >= 135,
                )
            )

        if any(
            k in q
            for k in (
                "concentracion", "exposiciones", "contraparte", "vinculada", "vinculado",
                "related", "delta", "andes", "pampa", "grupo", "limite",
            )
        ):
            results.append(
                self._run_select(
                    tool_name="inspect_counterparty_limits",
                    table="counterparty_exposures",
                    sql=(
                        "SELECT group_name, is_related_party, collateral_type, "
                        "tier1_exposure_pct, exposure_usd_m, as_of_date "
                        "FROM counterparty_exposures ORDER BY tier1_exposure_pct DESC"
                    ),
                    params=[],
                    anomaly_fn=lambda r: (
                        r.get("is_related_party") == 1 and r.get("tier1_exposure_pct", 0) > 5
                    )
                    or (
                        r.get("collateral_type") == "sin_garantia"
                        and r.get("tier1_exposure_pct", 0) > 15
                    ),
                )
            )

        return results
