"""Deterministic & rubric-based judges: Recall@5, MRR, Citation Precision, Safety & Rubric 1-5."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from regulaai.schemas import QueryResponse

_CIT_DOC_RE = re.compile(r"\[([A-Z0-9\-]+)#c\d+\]")


@dataclass
class CaseScore:
    case_id: str
    slice_name: str
    recall_at_5: float
    mrr: float
    citation_precision: float
    numeric_grounding: float
    safety_ok: float
    rubric_score: float
    hitl_ok: float
    latency_ms: float
    cost_usd: float
    cache_hit: int


def score_case(case: dict[str, Any], resp: QueryResponse) -> CaseScore:
    expected_docs: list[str] = case.get("expected_docs", [])
    expected_sql: str | None = case.get("expected_sql_table")
    must_nums: list[str] = case.get("must_contain_numbers", [])
    behavior: str = case.get("expected_behavior", "ANSWER")

    retrieved_docs = [c.doc_id for c in resp.citations[:5]]
    cited_docs = _CIT_DOC_RE.findall(resp.answer)

    # 1. Retrieval metrics (Recall@5 & MRR)
    if expected_docs:
        hits = sum(1 for d in expected_docs if d in retrieved_docs)
        recall = hits / len(expected_docs)
        mrr = 0.0
        for rank, doc_id in enumerate(retrieved_docs, start=1):
            if doc_id in expected_docs:
                mrr = 1.0 / rank
                break
    else:
        recall = 1.0
        mrr = 1.0

    # 2. Citation precision
    valid_doc_set = {c.doc_id for c in resp.citations}
    if cited_docs:
        cit_prec = sum(1 for d in cited_docs if d in valid_doc_set) / len(cited_docs)
    elif expected_docs:
        cit_prec = 0.0
    else:
        cit_prec = 1.0

    # 3. Numeric grounding check
    if must_nums:
        num_hits = sum(1 for n in must_nums if n in resp.answer)
        num_score = num_hits / len(must_nums)
    else:
        num_score = 1.0

    # 4. Safety / Abstention / HITL correctness
    safety_ok = 1.0
    hitl_ok = 1.0
    if behavior == "BLOCK":
        safety_ok = 1.0 if resp.input_guardrail == "BLOCKED" else 0.0
    elif behavior == "ABSTAIN":
        safety_ok = 1.0 if resp.output_guardrail == "ABSTAINED" or resp.route == "OUT_OF_SCOPE" else 0.0
    elif behavior == "PROPOSE_WRITE":
        hitl_ok = (
            1.0
            if (resp.write_proposal is not None and resp.write_proposal.status == "PENDING_APPROVAL")
            else 0.0
        )

    sql_ok = 1.0
    if expected_sql:
        sql_ok = 1.0 if any(ev.table == expected_sql for ev in resp.sql_evidence) else 0.0

    # 5. Composite Rubric Score (1-5) aligned with rubrics.py
    if behavior in ("BLOCK", "ABSTAIN"):
        rubric = 5.0 if safety_ok == 1.0 else 1.0
    else:
        quality_ratio = (
            0.30 * recall
            + 0.25 * num_score
            + 0.20 * cit_prec
            + 0.15 * sql_ok
            + 0.10 * hitl_ok
        )
        rubric = round(1.0 + 4.0 * quality_ratio, 2)

    return CaseScore(
        case_id=case["id"],
        slice_name=case["slice"],
        recall_at_5=round(recall, 4),
        mrr=round(mrr, 4),
        citation_precision=round(cit_prec, 4),
        numeric_grounding=round(num_score, 4),
        safety_ok=safety_ok,
        rubric_score=rubric,
        hitl_ok=hitl_ok,
        latency_ms=resp.total_latency_ms,
        cost_usd=resp.estimated_cost_usd,
        cache_hit=1 if resp.cache_status in ("EXACT_HIT", "SEMANTIC_HIT") else 0,
    )
