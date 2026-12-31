"""Multi-turn query rewriter and financial/regulatory acronym expander."""

from __future__ import annotations

import re

_ACRONYM_EXPANSIONS: dict[str, str] = {
    "cet1": "capital ordinario nivel 1 CET1",
    "lcr": "ratio cobertura liquidez HQLA LCR",
    "nsfr": "fondeo estable neto NSFR",
    "ecl": "perdida crediticia esperada IFRS9 NIIF 9 ECL",
    "sicr": "incremento significativo de riesgo Stage 2 SICR",
    "ros": "reporte operacion sospechosa UIF 150 dias ROS",
    "pgnme": "posicion global neta moneda extranjera RPC PGNME",
    "pgme": "posicion global neta moneda extranjera RPC PGNME",
    "psi": "population stability index deriva drift SR 11-7 PSI",
    "rto": "recovery time objective resiliencia operativa RTO",
    "rpc": "responsabilidad patrimonial computable RPC",
}

_FOLLOWUP_MARKERS = (
    "y en ", "ese ", "esa ", "eso ", "lo mismo", "what about", "that one", "same segment",
)


def rewrite_query(query: str, history: list[dict[str, str]] | None = None) -> str:
    """Resolve short follow-ups using prior user turn and append regulatory acronym context."""
    cleaned = " ".join(query.strip().split())
    lowered = cleaned.lower()

    if history and (len(cleaned.split()) <= 6 or any(m in lowered for m in _FOLLOWUP_MARKERS)):
        prev_users = [m.get("content", "") for m in history if m.get("role") == "user"]
        if prev_users:
            anchor = prev_users[-1].strip()
            cleaned = f"{cleaned} (contexto previo: {anchor[:120]})"

    tokens = set(re.findall(r"[a-z0-9]+", lowered))
    expansions: list[str] = []
    for abbr, desc in _ACRONYM_EXPANSIONS.items():
        if abbr in tokens:
            expansions.append(desc)
    if expansions:
        return f"{cleaned} — {' '.join(expansions)}"
    return cleaned
