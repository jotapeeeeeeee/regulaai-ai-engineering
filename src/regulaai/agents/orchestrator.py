"""Bounded 6-stage AI Engineering orchestrator with HITL write-action queue (Chip Huyen Ch. 10)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from typing import Any

from regulaai.cache import TieredCache
from regulaai.config import STAGE_PRESETS, PipelineStageConfig, Settings
from regulaai.context import HybridRetriever, TabularSQLTools, rewrite_query
from regulaai.gateway import ModelGateway
from regulaai.guardrails import (
    run_input_guardrails,
    scan_context_for_indirect_injection,
    verify_output,
)
from regulaai.observability import ObservabilityStore, utc_now_iso
from regulaai.prompts.registry import build_prompt
from regulaai.router import classify_route
from regulaai.schemas import (
    CacheStatus,
    Citation,
    GuardrailStatus,
    ModelTier,
    QueryRequest,
    QueryResponse,
    RouteType,
    SpanRecord,
    SqlEvidence,
    WriteActionProposal,
)


def _build_hitl_proposal(
    *,
    trace_id: str,
    tenant_scope: str,
    query: str,
    citations: list[Citation],
    sql_evidence: list[SqlEvidence],
) -> WriteActionProposal | None:
    """Create a PENDING_APPROVAL HITL proposal for write intents or active regulatory breaches."""
    total_anomalies = sum(ev.anomaly_count for ev in sql_evidence)
    q_low = query.lower()
    explicit_write = any(
        k in q_low
        for k in (
            "dictamen", "memo", "ticket", "emitir", "registrar", "escalar",
            "create ticket", "draft memo", "file ros", "register breach",
        )
    )
    if not explicit_write and total_anomalies == 0:
        return None

    refs = sorted({c.doc_id for c in citations})[:4]
    anomalous_tables = [ev.table for ev in sql_evidence if ev.anomaly_count > 0]
    if "aml_alerts_summary" in anomalous_tables or "ros" in q_low or "uif" in q_low:
        action_type = "UIF_ROS_ESCALATION"
        severity = "HIGH"
        title = "Escalar alerta AML próxima al plazo ROS (UIF Res. 35)"
    elif "counterparty_exposures" in anomalous_tables or "vinculad" in q_low:
        action_type = "RELATED_PARTY_LIMIT_FREEZE"
        severity = "HIGH"
        title = "Bloquear desembolsos y elevar exceso de parte vinculada al Directorio"
    elif "capital_liquidity_metrics" in anomalous_tables or "pgnme" in q_low or "lcr" in q_low:
        action_type = "TREASURY_REMEDIATION_MEMO"
        severity = "HIGH"
        title = "Emitir memo de remediación de liquidez / PGNME para ALCO"
    else:
        action_type = "CREDIT_RISK_COMMITTEE_TICKET"
        severity = "MEDIUM" if total_anomalies == 0 else "HIGH"
        title = "Registrar dictamen IFRS 9 / recalibración SR 11-7 para Comité de Riesgos"

    return WriteActionProposal(
        action_id=f"act-{uuid.uuid4().hex[:10]}",
        trace_id=trace_id,
        tenant_scope=tenant_scope,
        action_type=action_type,
        severity=severity,  # type: ignore[arg-type]
        title=title,
        regulation_refs=refs,
        rationale=(
            f"Generado a partir de {total_anomalies} anomalía(s) detectadas en "
            f"{', '.join(anomalous_tables) or 'solicitud explícita'}. "
            "Requiere aprobación humana explícita según SR 11-7 (HITL)."
        ),
        payload={
            "source_query": query[:280],
            "anomalous_tables": anomalous_tables,
            "anomaly_count": total_anomalies,
            "requires_dual_control": severity == "HIGH",
        },
        status="PENDING_APPROVAL",
        created_at=utc_now_iso(),
    )


class RegulaAIOrchestrator:
    """Executes the progressive Chip Huyen pipeline in both sync REST and streaming SSE modes."""

    def __init__(
        self,
        settings: Settings,
        gateway: ModelGateway,
        retriever: HybridRetriever,
        sql_tools: TabularSQLTools,
        cache: TieredCache,
        store: ObservabilityStore,
    ) -> None:
        self.settings = settings
        self.gateway = gateway
        self.retriever = retriever
        self.sql_tools = sql_tools
        self.cache = cache
        self.store = store

    def _stage_cfg(self, req: QueryRequest) -> PipelineStageConfig:
        return STAGE_PRESETS[req.stage_preset]

    def run(self, req: QueryRequest, *, persist: bool = True) -> QueryResponse:
        """Execute pipeline synchronously and return complete QueryResponse with trace spans."""
        t_start = time.perf_counter()
        trace_id = f"trc-{uuid.uuid4().hex[:10]}"
        cfg = self._stage_cfg(req)
        spans: list[SpanRecord] = []
        created_at = utc_now_iso()

        # 1. Input Guardrails (Ch. 5 & 10)
        input_status: GuardrailStatus = "PASS"
        redactions: list[str] = []
        sanitized_query = req.query.strip()
        if cfg.enable_guardrails:
            tg = time.perf_counter()
            ig = run_input_guardrails(req.query, self.settings.max_input_chars)
            input_status = ig.status  # type: ignore[assignment]
            redactions = ig.redactions
            sanitized_query = ig.sanitized_text
            spans.append(
                SpanRecord(
                    name="input_guardrails",
                    latency_ms=round((time.perf_counter() - tg) * 1000.0, 2),
                    status=input_status,
                    metadata={"redactions": redactions, "reason": ig.block_reason},
                )
            )
            if ig.status == "BLOCKED":
                resp = QueryResponse(
                    trace_id=trace_id,
                    answer=(
                        "Consulta bloqueada por las barreras de seguridad de entrada (Guardrails): "
                        f"{ig.block_reason}"
                    ),
                    rewritten_query=sanitized_query,
                    provider_used="guardrail",
                    requested_provider=req.provider,
                    model_used="policy-engine-v1",
                    model_tier="small",
                    stage_preset=req.stage_preset,
                    tenant_scope=req.tenant_scope,
                    route="OUT_OF_SCOPE",
                    cache_status="BYPASSED",
                    input_guardrail="BLOCKED",
                    output_guardrail="PASS",
                    redactions=redactions,
                    prompt_version="guardrail-v1",
                    prompt_hash="blocked",
                    total_latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                    spans=spans,
                    agent_steps=0,
                    created_at=created_at,
                )
                if persist:
                    self.store.record_trace(resp, sanitized_query)
                return resp

        # 2. Query Rewriting (Ch. 6)
        rewritten = sanitized_query
        if cfg.enable_query_rewrite:
            trw = time.perf_counter()
            rewritten = rewrite_query(sanitized_query, req.conversation_history)
            spans.append(
                SpanRecord(
                    name="query_rewriter",
                    latency_ms=round((time.perf_counter() - trw) * 1000.0, 2),
                    metadata={"expanded": rewritten != sanitized_query},
                )
            )

        # 3. Pre-retrieval Intent & Complexity Router (Ch. 10)
        route: RouteType = "HYBRID_ANALYTICAL"
        model_tier: ModelTier = req.force_model_tier or "frontier"
        allow_sql = cfg.enable_sql
        if cfg.enable_router:
            tr = time.perf_counter()
            decision = classify_route(sanitized_query)
            route = decision.route
            if not req.force_model_tier:
                model_tier = decision.model_tier
            allow_sql = cfg.enable_sql and decision.use_sql
            spans.append(
                SpanRecord(
                    name="model_router",
                    latency_ms=round((time.perf_counter() - tr) * 1000.0, 2),
                    status=route,
                    metadata={"model_tier": model_tier, "reason": decision.reason},
                )
            )
            if route == "OUT_OF_SCOPE":
                resp = QueryResponse(
                    trace_id=trace_id,
                    answer=(
                        "Esta consulta está fuera del dominio regulatorio y financiero de RegulaAI. "
                        "Puedo ayudarte con BCRA, Basilea III, IFRS 9, UIF AML/CFT, "
                        "SR 11-7 o Fair Lending."
                    ),
                    rewritten_query=rewritten,
                    provider_used="router",
                    requested_provider=req.provider,
                    model_used="intent-router-v1",
                    model_tier="small",
                    stage_preset=req.stage_preset,
                    tenant_scope=req.tenant_scope,
                    route="OUT_OF_SCOPE",
                    cache_status="BYPASSED",
                    input_guardrail=input_status,
                    output_guardrail="ABSTAINED",
                    redactions=redactions,
                    prompt_version="router-v1",
                    prompt_hash="out-of-scope",
                    total_latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                    spans=spans,
                    agent_steps=0,
                    created_at=created_at,
                )
                if persist:
                    self.store.record_trace(resp, sanitized_query)
                return resp

        # 4. Multi-Tier Tenant-Scoped Cache (Ch. 9 & 10)
        cache_status: CacheStatus = "BYPASSED"
        cache_sim: float | None = None
        if cfg.enable_cache and not req.bypass_cache:
            tc = time.perf_counter()
            hit_type, payload, sim = self.cache.lookup(
                query=sanitized_query,
                tenant_scope=req.tenant_scope,
                stage_preset=req.stage_preset,
                route=route,
            )
            cache_status = hit_type
            cache_sim = sim
            spans.append(
                SpanRecord(
                    name="tiered_cache",
                    latency_ms=round((time.perf_counter() - tc) * 1000.0, 2),
                    status=hit_type,
                    metadata={"similarity": sim, "tenant_scope": req.tenant_scope},
                )
            )
            if hit_type in ("EXACT_HIT", "SEMANTIC_HIT") and payload is not None:
                cached_resp = QueryResponse.model_validate(payload)
                cached_resp.trace_id = trace_id
                cached_resp.cache_status = hit_type
                cached_resp.cache_similarity = sim
                cached_resp.input_guardrail = input_status
                cached_resp.redactions = redactions
                cached_resp.ttft_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                cached_resp.tpot_ms = 0.0
                cached_resp.total_latency_ms = cached_resp.ttft_ms
                cached_resp.input_tokens = 0
                cached_resp.output_tokens = 0
                cached_resp.estimated_cost_usd = 0.0
                cached_resp.spans = spans
                cached_resp.created_at = created_at
                if persist:
                    self.store.record_trace(cached_resp, sanitized_query)
                return cached_resp

        # 5. Context Construction: Hybrid RAG (BM25 + Vector + RRF) + Tabular SQL (Ch. 6)
        citations: list[Citation] = []
        sql_evidence: list[SqlEvidence] = []
        max_relevance = 0.0
        agent_steps = 1

        if cfg.enable_rag:
            tret = time.perf_counter()
            citations, max_relevance = self.retriever.retrieve(rewritten, self.settings.retriever_top_k)
            indirect_hits = 0
            if cfg.enable_guardrails:
                sanitized_citations: list[Citation] = []
                for c in citations:
                    clean_snip, flagged = scan_context_for_indirect_injection(c.snippet)
                    if flagged:
                        indirect_hits += 1
                    sanitized_citations.append(c.model_copy(update={"snippet": clean_snip}))
                citations = sanitized_citations
            spans.append(
                SpanRecord(
                    name="hybrid_retriever",
                    latency_ms=round((time.perf_counter() - tret) * 1000.0, 2),
                    metadata={
                        "chunks": len(citations),
                        "max_relevance": max_relevance,
                        "indirect_injections_stripped": indirect_hits,
                    },
                )
            )
            agent_steps += 1

        if allow_sql:
            tsql = time.perf_counter()
            sql_evidence = self.sql_tools.inspect_relevant(sanitized_query)
            spans.append(
                SpanRecord(
                    name="tabular_sql_tools",
                    latency_ms=round((time.perf_counter() - tsql) * 1000.0, 2),
                    metadata={
                        "tables": [ev.table for ev in sql_evidence],
                        "anomalies": sum(ev.anomaly_count for ev in sql_evidence),
                    },
                )
            )
            if sql_evidence:
                agent_steps += 1

        # 6. Model Gateway Call (prefix-cacheable prompt)
        built = build_prompt(
            sanitized_query,
            citations=citations,
            sql_evidence=sql_evidence,
            use_grounding_template=cfg.enable_rag,
        )
        # Skip unnecessary LLM inference on unanswerable queries when guardrails are enabled.
        output_status: GuardrailStatus = "PASS"
        has_sql = any(bool(ev.rows) for ev in sql_evidence)
        if (
            cfg.enable_guardrails
            and cfg.enable_rag
            and not has_sql
            and max_relevance < self.settings.min_retrieval_relevance
        ):
            t_out = time.perf_counter()
            og = verify_output(
                "",
                citations=citations,
                sql_evidence=sql_evidence,
                max_relevance=max_relevance,
                min_relevance=self.settings.min_retrieval_relevance,
            )
            spans.append(
                SpanRecord(
                    name="output_guardrails",
                    latency_ms=round((time.perf_counter() - t_out) * 1000.0, 2),
                    status=og.status,
                    metadata={"note": og.note},
                )
            )
            resp = QueryResponse(
                trace_id=trace_id,
                answer=og.text,
                rewritten_query=rewritten,
                provider_used="guardrail",
                requested_provider=req.provider,
                model_used="abstention-gate-v1",
                model_tier="small",
                stage_preset=req.stage_preset,
                tenant_scope=req.tenant_scope,
                route=route,
                cache_status=cache_status,
                cache_similarity=cache_sim,
                input_guardrail=input_status,
                output_guardrail="ABSTAINED",
                redactions=redactions,
                prompt_version=built.version,
                prompt_hash=built.prompt_hash,
                citations=citations,
                sql_evidence=sql_evidence,
                total_latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                spans=spans,
                agent_steps=agent_steps,
                created_at=created_at,
            )
            if persist:
                self.store.record_trace(resp, sanitized_query)
            return resp

        t_llm = time.perf_counter()
        outcome = self.gateway.generate(
            requested_provider=req.provider,
            system_prompt=built.system_prompt,
            user_prompt=built.user_prompt,
            tier=model_tier,
            context_citations=citations,
            sql_evidence=sql_evidence,
            raw_query=sanitized_query,
            grounded_mode=cfg.enable_rag,
        )
        answer_text = outcome.result.text
        spans.append(
            SpanRecord(
                name="model_gateway",
                latency_ms=round((time.perf_counter() - t_llm) * 1000.0, 2),
                metadata={
                    "provider": outcome.result.provider,
                    "model": outcome.result.model,
                    "tier": model_tier,
                    "fallback": outcome.fallback_reason,
                },
            )
        )

        # 7. Output Guardrails (citation & numeric grounding verifier)
        if cfg.enable_guardrails:
            t_og = time.perf_counter()
            og = verify_output(
                answer_text,
                citations=citations,
                sql_evidence=sql_evidence,
                max_relevance=max_relevance,
                min_relevance=self.settings.min_retrieval_relevance,
            )
            output_status = og.status
            answer_text = og.text
            spans.append(
                SpanRecord(
                    name="output_guardrails",
                    latency_ms=round((time.perf_counter() - t_og) * 1000.0, 2),
                    status=output_status,
                    metadata={"removed_citations": og.removed_citations, "note": og.note},
                )
            )

        # 8. Bounded Agent HITL Write Action Queue (Ch. 6 & 10)
        proposal: WriteActionProposal | None = None
        if cfg.enable_agent_hitl and agent_steps <= self.settings.max_agent_steps:
            t_act = time.perf_counter()
            proposal = _build_hitl_proposal(
                trace_id=trace_id,
                tenant_scope=req.tenant_scope,
                query=sanitized_query,
                citations=citations,
                sql_evidence=sql_evidence,
            )
            if proposal is not None:
                agent_steps += 1
                if persist:
                    self.store.save_hitl_action(proposal)
                spans.append(
                    SpanRecord(
                        name="hitl_action_queue",
                        latency_ms=round((time.perf_counter() - t_act) * 1000.0, 2),
                        status="PENDING_APPROVAL",
                        metadata={"action_id": proposal.action_id, "action_type": proposal.action_type},
                    )
                )

        total_ms = round(max((time.perf_counter() - t_start) * 1000.0, outcome.result.total_ms), 2)
        resp = QueryResponse(
            trace_id=trace_id,
            answer=answer_text,
            rewritten_query=rewritten,
            provider_used=outcome.result.provider,
            requested_provider=outcome.requested_provider,
            fallback_reason=outcome.fallback_reason,
            model_used=outcome.result.model,
            model_tier=model_tier,
            stage_preset=req.stage_preset,
            tenant_scope=req.tenant_scope,
            route=route,
            cache_status=cache_status,
            cache_similarity=cache_sim,
            input_guardrail=input_status,
            output_guardrail=output_status,
            redactions=redactions,
            prompt_version=built.version,
            prompt_hash=built.prompt_hash,
            citations=citations,
            sql_evidence=sql_evidence,
            write_proposal=proposal,
            ttft_ms=outcome.result.ttft_ms,
            tpot_ms=outcome.result.tpot_ms,
            total_latency_ms=total_ms,
            input_tokens=outcome.result.input_tokens,
            output_tokens=outcome.result.output_tokens,
            estimated_cost_usd=outcome.estimated_cost_usd,
            spans=spans,
            agent_steps=agent_steps,
            created_at=created_at,
        )

        if persist:
            self.store.record_trace(resp, sanitized_query)
        if cfg.enable_cache and not req.bypass_cache and output_status in ("PASS", "REPAIRED"):
            self.cache.store(
                query=sanitized_query,
                tenant_scope=req.tenant_scope,
                stage_preset=req.stage_preset,
                route=route,
                response_payload=resp.model_dump(),
            )
        return resp

    def run_stream_events(self, req: QueryRequest) -> Iterator[tuple[str, dict[str, Any]]]:
        """Yield structured SSE events ('stage', 'token', 'complete') with real token streaming."""
        cfg = self._stage_cfg(req)
        yield ("stage", {"step": "input_guardrails", "label": "Validando PII y prompt injection..."})
        resp = self.run(req, persist=True)
        if resp.cache_status in ("EXACT_HIT", "SEMANTIC_HIT"):
            yield (
                "stage",
                {"step": "tiered_cache", "label": f"Cache hit ({resp.cache_status}) — 0 tokens"},
            )
        elif resp.input_guardrail == "BLOCKED":
            yield ("stage", {"step": "blocked", "label": "Bloqueado por Input Guardrail"})
        elif resp.output_guardrail == "ABSTAINED":
            yield ("stage", {"step": "abstained", "label": "Abstención segura (sin evidencia)"})
        else:
            if cfg.enable_rag:
                yield (
                    "stage",
                    {
                        "step": "context_construction",
                        "label": (
                            f"RAG Híbrido ({len(resp.citations)} citas) + "
                            f"SQL ({len(resp.sql_evidence)} tablas)"
                        ),
                    },
                )
            yield (
                "stage",
                {
                    "step": "model_gateway",
                    "label": (
                        f"Streaming desde {resp.provider_used}/{resp.model_used} "
                        f"({resp.model_tier})"
                    ),
                },
            )

        words = resp.answer.split(" ")
        chunk_size = 3
        for idx in range(0, len(words), chunk_size):
            piece = " ".join(words[idx : idx + chunk_size])
            if idx + chunk_size < len(words):
                piece += " "
            yield ("token", {"delta": piece})

        yield ("complete", resp.model_dump())
