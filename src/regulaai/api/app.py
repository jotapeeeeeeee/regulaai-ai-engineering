"""FastAPI server exposing RegulaAI REST/SSE APIs and the Vengeance UI web workbench."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from regulaai.agents import RegulaAIOrchestrator
from regulaai.cache import TieredCache
from regulaai.config import STAGE_PRESETS, Settings
from regulaai.context import HybridRetriever, TabularSQLTools
from regulaai.data_seed import seed_database
from regulaai.datasets import export_curated_dataset
from regulaai.evals.run_ablation import DEFAULT_GOLDEN_PATH, run_ablation
from regulaai.gateway import ModelGateway
from regulaai.observability import ObservabilityStore, compute_metrics
from regulaai.schemas import (
    ActionDecisionRequest,
    ArenaCompareRequest,
    ArenaVoteRequest,
    EvalRunRequest,
    FeedbackRequest,
    QueryRequest,
)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings()
    seed_stats = seed_database(cfg.db_path, cfg.corpus_dir)

    gateway = ModelGateway(cfg)
    retriever = HybridRetriever(cfg.db_path, rrf_k=cfg.rrf_k)
    sql_tools = TabularSQLTools(cfg.db_path)
    cache = TieredCache(
        cfg.db_path,
        semantic_threshold=cfg.semantic_cache_threshold,
        ttl_seconds=cfg.cache_ttl_seconds,
    )
    store = ObservabilityStore(cfg.db_path)
    orchestrator = RegulaAIOrchestrator(cfg, gateway, retriever, sql_tools, cache, store)

    application = FastAPI(
        title="RegulaAI — AI Engineering Workbench",
        version="0.1.0",
        description="Financial & Regulatory Risk platform modeled on Chip Huyen's AI Engineering.",
    )
    application.state.settings = cfg
    application.state.orchestrator = orchestrator
    application.state.store = store
    application.state.cache = cache
    application.state.gateway = gateway
    application.state.retriever = retriever
    application.state.seed_stats = seed_stats

    @application.middleware("http")
    async def security_headers(request: Any, call_next: Any) -> Any:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    application.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    @application.get("/")
    async def serve_index() -> FileResponse:
        return FileResponse(str(WEB_DIR / "index.html"))

    @application.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "default_provider": cfg.default_provider,
            "providers": gateway.provider_status(),
            "stages": [
                {
                    "name": p.name,
                    "label": p.label,
                    "chapter_ref": p.chapter_ref,
                    "flags": {
                        "rag": p.enable_rag,
                        "sql": p.enable_sql,
                        "guardrails": p.enable_guardrails,
                        "router": p.enable_router,
                        "cache": p.enable_cache,
                        "hitl": p.enable_agent_hitl,
                    },
                }
                for p in STAGE_PRESETS.values()
            ],
            "seed_stats": seed_stats,
        }

    @application.post("/api/query")
    async def query_sync(req: QueryRequest) -> dict[str, Any]:
        return orchestrator.run(req, persist=True).model_dump()

    @application.post("/api/query/stream")
    async def query_stream(req: QueryRequest) -> StreamingResponse:
        def event_generator() -> Any:
            for event_name, payload in orchestrator.run_stream_events(req):
                data = json.dumps(payload, ensure_ascii=False)
                yield f"event: {event_name}\ndata: {data}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @application.get("/api/sources/{doc_id}")
    async def get_source(doc_id: str) -> dict[str, Any]:
        doc = retriever.get_document_chunks(doc_id)
        if doc is None:
            raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
        return doc

    @application.get("/api/traces")
    async def get_traces(limit: int = Query(default=40, ge=1, le=200)) -> dict[str, Any]:
        return {"traces": store.list_traces(limit=limit)}

    @application.get("/api/metrics")
    async def get_metrics() -> dict[str, Any]:
        return compute_metrics(cfg.db_path)

    @application.get("/api/actions")
    async def list_actions(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        return {"actions": store.list_hitl_actions(limit=limit)}

    @application.post("/api/actions/{action_id}/decide")
    async def decide_action(action_id: str, body: ActionDecisionRequest) -> dict[str, Any]:
        updated = store.decide_hitl_action(action_id, body.decision, body.reviewer_note)
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Action '{action_id}' not found")
        return {"action": updated}

    @application.post("/api/feedback")
    async def submit_feedback(body: FeedbackRequest) -> dict[str, Any]:
        try:
            saved = store.record_feedback(
                trace_id=body.trace_id,
                rating=body.rating,
                reason_tag=body.reason_tag,
                user_edit=body.user_edit,
                implicit_signal=body.implicit_signal,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"feedback": saved}

    @application.get("/api/feedback")
    async def list_feedback(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        return {"feedback": store.list_feedback(limit=limit)}

    @application.post("/api/arena/compare")
    async def arena_compare(body: ArenaCompareRequest) -> dict[str, Any]:
        resp_a = orchestrator.run(
            QueryRequest(
                query=body.query,
                provider=body.provider,
                stage_preset=body.stage_a,
                tenant_scope=body.tenant_scope,
                bypass_cache=True,
            ),
            persist=True,
        )
        resp_b = orchestrator.run(
            QueryRequest(
                query=body.query,
                provider=body.provider,
                stage_preset=body.stage_b,
                tenant_scope=body.tenant_scope,
                bypass_cache=True,
            ),
            persist=True,
        )
        comp_id = f"cmp-{uuid.uuid4().hex[:10]}"
        store.record_arena_comparison(
            comp_id, body.query, body.stage_a, body.stage_b, resp_a.trace_id, resp_b.trace_id
        )
        return {
            "comparison_id": comp_id,
            "query": body.query,
            "option_a": {
                "trace_id": resp_a.trace_id,
                "answer": resp_a.answer,
                "citations_count": len(resp_a.citations),
                "latency_ms": resp_a.total_latency_ms,
                "cost_usd": resp_a.estimated_cost_usd,
                "stage_label": STAGE_PRESETS[body.stage_a].label,
            },
            "option_b": {
                "trace_id": resp_b.trace_id,
                "answer": resp_b.answer,
                "citations_count": len(resp_b.citations),
                "latency_ms": resp_b.total_latency_ms,
                "cost_usd": resp_b.estimated_cost_usd,
                "stage_label": STAGE_PRESETS[body.stage_b].label,
            },
        }

    @application.post("/api/arena/vote")
    async def arena_vote(body: ArenaVoteRequest) -> dict[str, Any]:
        updated = store.vote_arena(body.comparison_id, body.winner, body.note)
        if updated is None:
            raise HTTPException(status_code=404, detail=f"Comparison '{body.comparison_id}' not found")
        return {"comparison": updated}

    @application.get("/api/datasets/export")
    async def export_dataset(
        format: str = Query(default="regression", pattern="^(regression|dpo)$"),
        as_jsonl: bool = Query(default=False),
    ) -> Any:
        records, stats = export_curated_dataset(
            cfg.db_path,
            fmt=format,  # type: ignore[arg-type]
            golden_path=DEFAULT_GOLDEN_PATH,
        )
        if as_jsonl:
            body = "\n".join(json.dumps(r, ensure_ascii=False) for r in records)
            return PlainTextResponse(
                body,
                media_type="application/x-ndjson",
                headers={"Content-Disposition": f'attachment; filename="regulaai_{format}.jsonl"'},
            )
        return JSONResponse({"format": format, "stats": stats, "records": records})

    @application.get("/api/evals/latest")
    async def latest_evals() -> dict[str, Any]:
        if not cfg.eval_report_path.exists():
            return run_ablation(settings=cfg, provider="offline", save_report=True)
        return json.loads(cfg.eval_report_path.read_text(encoding="utf-8"))

    @application.post("/api/evals/run")
    async def trigger_evals(body: EvalRunRequest) -> dict[str, Any]:
        return run_ablation(
            settings=cfg,
            provider=body.provider,
            stages=body.stages,
            save_report=True,
        )

    @application.post("/api/cache/clear")
    async def clear_cache() -> dict[str, str]:
        cache.clear()
        return {"status": "cleared"}

    return application


app = create_app()
