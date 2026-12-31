"""Pre-retrieval Intent & Complexity Router for cost/latency optimization (Chip Huyen Ch. 10)."""

from __future__ import annotations

from dataclasses import dataclass

from regulaai.schemas import ModelTier, RouteType

_OUT_OF_SCOPE_KEYWORDS = (
    "receta", "pasta", "futbol", "fútbol", "soccer", "chiste", "joke", "poema",
    "weather", "clima en ", "horoscopo", "pelicula", "movie", "criptomoneda favorita",
    "bitcoin price", "cancion", "musica", "videojuego",
)

_WRITE_ACTION_KEYWORDS = (
    "emitir dictamen", "genera un memo", "generar memo", "crear ticket", "registrar alerta",
    "escalar a uif", "escalar alerta", "abrir expediente", "create ticket", "draft memo",
    "file ros", "register breach", "issue remediation", "bloquea desembolso",
)

_SQL_TELEMETRY_KEYWORDS = (
    "actual", "actuales", "nuestra cartera", "nuestro", "segmento", "pyme", "corporativo",
    "consumo", "hipotecario", "estado", "status", "breach", "incumplimiento", "exceso",
    "alerta", "grupo delta", "grupo andes", "corredor", "crypto", "cripto", "otc",
    "mora real", "tabla", "metrica", "psi actual", "cobertura actual", "lcr actual",
    "cuanto tenemos", "current", "our portfolio", "compare our", "breaching",
)

_MULTI_HOP_KEYWORDS = (
    "compar", "cruza", "versus", "vs", "simultane", "impacto", "plan de remediacion",
    "como afecta", "y ademas", "que norma se incumple", "violates", "against",
)


@dataclass(frozen=True)
class RoutingDecision:
    route: RouteType
    model_tier: ModelTier
    use_sql: bool
    reason: str


def classify_route(query: str) -> RoutingDecision:
    """Route queries before retrieval/inference to balance quality, safety, and USD cost."""
    q = query.lower().strip()

    if any(k in q for k in _OUT_OF_SCOPE_KEYWORDS):
        return RoutingDecision(
            route="OUT_OF_SCOPE",
            model_tier="small",
            use_sql=False,
            reason="Off-domain query blocked before retrieval and model invocation.",
        )

    if any(k in q for k in _WRITE_ACTION_KEYWORDS):
        return RoutingDecision(
            route="AGENTIC_WRITE",
            model_tier="frontier",
            use_sql=True,
            reason="Write/escalation intent requires frontier model, SQL checks, and HITL queue.",
        )

    if any(k in q for k in _SQL_TELEMETRY_KEYWORDS) or any(k in q for k in _MULTI_HOP_KEYWORDS):
        return RoutingDecision(
            route="HYBRID_ANALYTICAL",
            model_tier="frontier",
            use_sql=True,
            reason="Analytical/portfolio cross-check routed to frontier tier + Hybrid RAG + SQL.",
        )

    return RoutingDecision(
        route="SIMPLE_FAQ",
        model_tier="small",
        use_sql=False,
        reason="Single-hop regulatory lookup routed to fast low-cost small model tier.",
    )
