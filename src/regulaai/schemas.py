"""Pydantic v2 contracts shared across Gateway, RAG, Guardrails, Agent, Evals, and API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from regulaai.config import ProviderName, StagePreset

RouteType = Literal["OUT_OF_SCOPE", "SIMPLE_FAQ", "HYBRID_ANALYTICAL", "AGENTIC_WRITE"]
ModelTier = Literal["small", "frontier"]
GuardrailStatus = Literal["PASS", "REDACTED", "BLOCKED", "REPAIRED", "ABSTAINED"]
CacheStatus = Literal["MISS", "EXACT_HIT", "SEMANTIC_HIT", "BYPASSED"]
ActionDecision = Literal["APPROVED", "REJECTED"]


class Citation(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    regulation: str
    section: str
    snippet: str
    score: float
    bm25_rank: int | None = None
    vector_rank: int | None = None


class SqlEvidence(BaseModel):
    tool_name: str
    table: str
    sql: str
    params: list[Any] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    anomaly_count: int = 0


class SpanRecord(BaseModel):
    name: str
    latency_ms: float
    status: str = "OK"
    metadata: dict[str, Any] = Field(default_factory=dict)


class WriteActionProposal(BaseModel):
    action_id: str
    trace_id: str
    tenant_scope: str
    action_type: str
    severity: Literal["HIGH", "MEDIUM", "LOW"] = "HIGH"
    title: str
    regulation_refs: list[str] = Field(default_factory=list)
    rationale: str
    payload: dict[str, Any] = Field(default_factory=dict)
    status: Literal["PENDING_APPROVAL", "APPROVED", "REJECTED"] = "PENDING_APPROVAL"
    reviewer_note: str = ""
    created_at: str = ""
    decided_at: str | None = None


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    provider: ProviderName = "offline"
    stage_preset: StagePreset = "stage_5_full"
    tenant_scope: str = Field(default="risk-ar-retail", min_length=1, max_length=64)
    conversation_history: list[dict[str, str]] = Field(default_factory=list)
    force_model_tier: ModelTier | None = None
    bypass_cache: bool = False


class QueryResponse(BaseModel):
    trace_id: str
    answer: str
    rewritten_query: str
    provider_used: str
    requested_provider: str
    fallback_reason: str | None = None
    model_used: str
    model_tier: ModelTier
    stage_preset: StagePreset
    tenant_scope: str
    route: RouteType
    cache_status: CacheStatus = "BYPASSED"
    cache_similarity: float | None = None
    input_guardrail: GuardrailStatus = "PASS"
    output_guardrail: GuardrailStatus = "PASS"
    redactions: list[str] = Field(default_factory=list)
    prompt_version: str
    prompt_hash: str
    citations: list[Citation] = Field(default_factory=list)
    sql_evidence: list[SqlEvidence] = Field(default_factory=list)
    write_proposal: WriteActionProposal | None = None
    ttft_ms: float = 0.0
    tpot_ms: float = 0.0
    total_latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    spans: list[SpanRecord] = Field(default_factory=list)
    agent_steps: int = 1
    created_at: str = ""


class ActionDecisionRequest(BaseModel):
    decision: ActionDecision
    reviewer_note: str = Field(default="", max_length=1000)


class FeedbackRequest(BaseModel):
    trace_id: str = Field(..., min_length=4)
    rating: Literal["up", "down"]
    reason_tag: str = Field(default="general", max_length=64)
    user_edit: str | None = Field(default=None, max_length=4000)
    implicit_signal: str | None = Field(default=None, max_length=64)


class ArenaCompareRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    stage_a: StagePreset = "stage_1_rag"
    stage_b: StagePreset = "stage_5_full"
    tenant_scope: str = "arena-eval"
    provider: ProviderName = "offline"


class ArenaVoteRequest(BaseModel):
    comparison_id: str
    winner: Literal["A", "B", "tie"]
    note: str = Field(default="", max_length=500)


class EvalRunRequest(BaseModel):
    provider: ProviderName = "offline"
    stages: list[StagePreset] | None = None
