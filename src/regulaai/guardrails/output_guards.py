"""Output guardrails: citation verification, numeric grounding checks, and failure policies."""

from __future__ import annotations

import re
from dataclasses import dataclass

from regulaai.schemas import Citation, GuardrailStatus, SqlEvidence

_CITATION_RE = re.compile(r"\[([A-Z0-9\-]+#c\d+)\]")
_OUT_OF_DOMAIN_ABSTAIN_MSG = (
    "No puedo responder esta consulta con certeza verificable porque excede el corpus "
    "regulatorio y los datos de telemetría financiera disponibles en RegulaAI. "
    "Probá consultar sobre BCRA (Capital, PGNME, Grandes Exposiciones), Basilea III (LCR/NSFR), "
    "IFRS 9, UIF AML/CFT, SR 11-7 o Fair Lending."
)


@dataclass
class OutputGuardResult:
    status: GuardrailStatus
    text: str
    removed_citations: list[str]
    numeric_grounded: bool
    note: str | None = None


def verify_output(
    answer: str,
    *,
    citations: list[Citation],
    sql_evidence: list[SqlEvidence],
    max_relevance: float,
    min_relevance: float,
    expect_abstention_if_ungrounded: bool = True,
) -> OutputGuardResult:
    """Validate citations against retrieved chunks and enforce safe abstention on weak context."""
    valid_ids = {c.chunk_id for c in citations}
    has_sql = any(bool(ev.rows) for ev in sql_evidence)

    # Abstain rather than hallucinate when neither vector/lexical retrieval nor SQL matched.
    if expect_abstention_if_ungrounded and not has_sql and max_relevance < min_relevance:
        return OutputGuardResult(
            status="ABSTAINED",
            text=_OUT_OF_DOMAIN_ABSTAIN_MSG,
            removed_citations=[],
            numeric_grounded=True,
            note=f"Low context relevance ({max_relevance:.3f} < {min_relevance:.3f}) and no SQL match.",
        )

    # Strip fabricated/unretrieved citations.
    removed: list[str] = []

    def _replace_cit(match: re.Match[str]) -> str:
        cid = match.group(1)
        if cid in valid_ids:
            return match.group(0)
        removed.append(cid)
        return ""

    cleaned = _CITATION_RE.sub(_replace_cit, answer)
    cleaned = re.sub(r"  +", " ", cleaned).strip()

    # Check whether percentages mentioned in the answer exist in retrieved chunks or SQL rows.
    evidence_blob = " ".join(c.snippet for c in citations) + " " + " ".join(
        str(r) for ev in sql_evidence for r in ev.rows
    )
    evidence_nums = set(re.findall(r"\d+(?:\.\d+)?", evidence_blob))
    answer_pcts = re.findall(r"(\d+(?:\.\d+)?)\s*%", cleaned)
    numeric_ok = all(num in evidence_nums for num in answer_pcts) if answer_pcts else True

    if removed:
        return OutputGuardResult(
            status="REPAIRED",
            text=cleaned,
            removed_citations=removed,
            numeric_grounded=numeric_ok,
            note=f"Removed phantom citation(s): {', '.join(removed)}",
        )
    if not numeric_ok:
        return OutputGuardResult(
            status="REPAIRED",
            text=(
                cleaned
                + "\n\n> *Nota de verificación:* Algunas cifras porcentuales requieren "
                "validación manual contra la fuente original."
            ),
            removed_citations=[],
            numeric_grounded=False,
            note="Flagged percentage(s) not verbatim present in retrieved evidence.",
        )
    return OutputGuardResult(
        status="PASS",
        text=cleaned,
        removed_citations=[],
        numeric_grounded=True,
    )
