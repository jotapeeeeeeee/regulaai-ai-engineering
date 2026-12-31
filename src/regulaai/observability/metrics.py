"""Aggregated runtime telemetry (p50/p95 latency, TTFT, TPOT, USD cost, cache & safety rates)."""

from __future__ import annotations

import math
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = math.ceil((pct / 100.0) * len(ordered)) - 1
    idx = max(0, min(idx, len(ordered) - 1))
    return round(ordered[idx], 2)


def compute_metrics(db_path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        traces = conn.execute("SELECT * FROM traces").fetchall()
        pending_actions = conn.execute(
            "SELECT COUNT(*) FROM hitl_actions WHERE status = 'PENDING_APPROVAL'"
        ).fetchone()[0]
        feedback_rows = conn.execute("SELECT rating FROM feedback_events").fetchall()
        arena_votes = conn.execute(
            "SELECT COUNT(*) FROM arena_comparisons WHERE winner IS NOT NULL"
        ).fetchone()[0]
    finally:
        conn.close()

    total = len(traces)
    if total == 0:
        return {
            "total_requests": 0,
            "p50_latency_ms": 0.0,
            "p95_latency_ms": 0.0,
            "avg_ttft_ms": 0.0,
            "avg_tpot_ms": 0.0,
            "total_cost_usd": 0.0,
            "avg_cost_per_1k_usd": 0.0,
            "cache_hit_rate_pct": 0.0,
            "guardrail_block_count": 0,
            "pending_hitl_actions": pending_actions,
            "feedback_total": len(feedback_rows),
            "feedback_up": sum(1 for r in feedback_rows if r["rating"] == "up"),
            "feedback_down": sum(1 for r in feedback_rows if r["rating"] == "down"),
            "arena_votes": arena_votes,
            "routes": {},
            "providers": {},
            "cache_breakdown": {},
            "guardrails": {},
        }

    latencies = [float(r["total_latency_ms"]) for r in traces]
    ttfts = [float(r["ttft_ms"]) for r in traces]
    tpots = [float(r["tpot_ms"]) for r in traces]
    costs = [float(r["estimated_cost_usd"]) for r in traces]
    cache_hits = sum(1 for r in traces if r["cache_status"] in ("EXACT_HIT", "SEMANTIC_HIT"))
    guardrail_blocks = sum(
        1 for r in traces if r["input_guardrail"] == "BLOCKED" or r["output_guardrail"] == "ABSTAINED"
    )
    total_cost = sum(costs)
    return {
        "total_requests": total,
        "p50_latency_ms": _percentile(latencies, 50),
        "p95_latency_ms": _percentile(latencies, 95),
        "avg_ttft_ms": round(sum(ttfts) / total, 2),
        "avg_tpot_ms": round(sum(tpots) / total, 2),
        "total_cost_usd": round(total_cost, 6),
        "avg_cost_per_1k_usd": round((total_cost / total) * 1000.0, 4),
        "cache_hit_rate_pct": round((cache_hits / total) * 100.0, 1),
        "guardrail_block_count": guardrail_blocks,
        "pending_hitl_actions": pending_actions,
        "feedback_total": len(feedback_rows),
        "feedback_up": sum(1 for r in feedback_rows if r["rating"] == "up"),
        "feedback_down": sum(1 for r in feedback_rows if r["rating"] == "down"),
        "arena_votes": arena_votes,
        "routes": dict(Counter(r["route"] for r in traces)),
        "providers": dict(Counter(r["provider_used"] for r in traces)),
        "cache_breakdown": dict(Counter(r["cache_status"] for r in traces)),
        "guardrails": dict(Counter(r["output_guardrail"] for r in traces)),
    }
