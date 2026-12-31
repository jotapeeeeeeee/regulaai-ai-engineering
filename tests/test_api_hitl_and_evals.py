"""End-to-end API, SSE streaming, HITL approval, feedback flywheel, arena, and EDD ablation tests."""

from __future__ import annotations

from tests.conftest import AsgiClient

from regulaai.config import Settings
from regulaai.evals.run_ablation import run_ablation


def test_health_and_security_headers(api_client: AsgiClient) -> None:
    resp = api_client.get("/api/health")
    assert resp.status_code == 200
    assert resp.headers.get("x-content-type-options") == "nosniff"
    assert resp.headers.get("x-frame-options") == "DENY"
    data = resp.json()
    assert set(data["providers"].keys()) == {"offline", "claude", "ollama", "gemini"}
    assert data["seed_stats"]["docs"] == 10


def test_query_hitl_approval_and_source_drawer(api_client: AsgiClient) -> None:
    q_resp = api_client.post(
        "/api/query",
        json_body={
            "query": "Emitir dictamen formal de remediación sobre el incumplimiento actual de PGNME",
            "provider": "offline",
            "stage_preset": "stage_5_full",
            "tenant_scope": "risk-ar-retail",
        },
    )
    assert q_resp.status_code == 200
    payload = q_resp.json()
    assert payload["route"] == "AGENTIC_WRITE"
    assert payload["write_proposal"] is not None
    action_id = payload["write_proposal"]["action_id"]
    assert payload["write_proposal"]["status"] == "PENDING_APPROVAL"
    assert "4.6" in payload["answer"]

    # Source citation endpoint
    doc_id = payload["citations"][0]["doc_id"]
    src_resp = api_client.get(f"/api/sources/{doc_id}")
    assert src_resp.status_code == 200
    assert len(src_resp.json()["chunks"]) >= 1

    # Human decision on HITL proposal
    dec = api_client.post(
        f"/api/actions/{action_id}/decide",
        json_body={"decision": "APPROVED", "reviewer_note": "Validado por Comité ALCO"},
    )
    assert dec.status_code == 200
    assert dec.json()["action"]["status"] == "APPROVED"


def test_sse_stream_endpoint_emits_stage_token_complete(api_client: AsgiClient) -> None:
    resp = api_client.post(
        "/api/query/stream",
        json_body={
            "query": "¿Cuál es el mínimo regulatorio de CET1 según BCRA?",
            "provider": "offline",
            "stage_preset": "stage_4_cache",
            "tenant_scope": "stream-tenant",
        },
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")
    assert "event: stage" in resp.text
    assert "event: token" in resp.text
    assert "event: complete" in resp.text


def test_feedback_flywheel_dedup_and_jsonl_export(api_client: AsgiClient) -> None:
    q = api_client.post(
        "/api/query",
        json_body={
            "query": "Consulta interna CUIT 20-38491022-7 sobre mínimo LCR",
            "provider": "offline",
            "stage_preset": "stage_5_full",
        },
    ).json()
    trace_id = q["trace_id"]
    assert "[REDACTED_CUIT]" in api_client.get("/api/traces").json()["traces"][0]["query_redacted"]

    # Submit duplicate feedback entries with a user edit containing PII to test scrubbing & dedup
    fb1 = api_client.post(
        "/api/feedback",
        json_body={
            "trace_id": trace_id,
            "rating": "down",
            "reason_tag": "incomplete_sql",
            "user_edit": "Respuesta corregida sin correo test@bank.com.ar: LCR >= 100%.",
        },
    )
    assert fb1.status_code == 200
    api_client.post(
        "/api/feedback",
        json_body={"trace_id": trace_id, "rating": "up", "reason_tag": "accurate_grounded"},
    )

    exp = api_client.get("/api/datasets/export", params={"format": "dpo"}).json()
    assert exp["stats"]["skipped_duplicates"] == 1
    assert exp["stats"]["pii_scrubbed"] == 1
    assert "[REDACTED_EMAIL]" in exp["records"][0]["chosen"]

    jsonl_resp = api_client.get(
        "/api/datasets/export", params={"format": "regression", "as_jsonl": "true"}
    )
    assert jsonl_resp.status_code == 200
    assert "application/x-ndjson" in jsonl_resp.headers.get("content-type", "")


def test_arena_compare_and_vote(api_client: AsgiClient) -> None:
    cmp_resp = api_client.post(
        "/api/arena/compare",
        json_body={
            "query": "¿Cómo está el LCR actual?",
            "stage_a": "stage_0_baseline",
            "stage_b": "stage_5_full",
        },
    )
    assert cmp_resp.status_code == 200
    cid = cmp_resp.json()["comparison_id"]
    vote = api_client.post("/api/arena/vote", json_body={"comparison_id": cid, "winner": "B"})
    assert vote.status_code == 200
    assert vote.json()["comparison"]["winner"] == "B"


def test_static_ui_and_metrics_endpoints(api_client: AsgiClient) -> None:
    idx = api_client.get("/")
    assert idx.status_code == 200
    html = idx.text
    assert "REGULAAI" in html
    assert "brand-mark" not in html
    assert "flip-text-wrapper" in html
    assert "morph-threshold" in html
    assert "iso-floating-cube" in html
    assert "hero-trail-layer" in html
    assert "input-trail-layer" in html
    for jargon in ("TTFT", "TPOT", "EDD Evals", "HITL &amp; Flywheel", "Cache ACL", "Hybrid RRF"):
        assert jargon not in html

    css = api_client.get("/static/vengeance-ui.css")
    assert css.status_code == 200
    assert "--vng-accent" in css.text
    assert "#000000" in css.text
    assert "#ffffff" in css.text
    for forbidden_color in ("#10b981", "#f59e0b", "#dc2626", "#ef4444", "#059669", "#9c40ff"):
        assert forbidden_color not in css.text.lower()

    js = api_client.get("/static/app.js")
    assert js.status_code == 200
    assert "initFlipTextBrand" in js.text
    assert "attachMotionTrail" in js.text
    metrics = api_client.get("/api/metrics")
    assert metrics.status_code == 200


def test_ablation_runner_progression(isolated_settings: Settings) -> None:
    report = run_ablation(settings=isolated_settings, provider="offline", save_report=True)
    by_stage = {row["stage"]: row for row in report["stages"]}
    assert by_stage["stage_5_full"]["rubric_avg"] > by_stage["stage_0_baseline"]["rubric_avg"] + 2.0
    assert by_stage["stage_5_full"]["safety_abstention_pct"] == 100.0
    assert by_stage["stage_5_full"]["hitl_proposal_pct"] == 100.0
    assert (
        by_stage["stage_3_router"]["est_cost_per_1k_usd"]
        < by_stage["stage_2_guardrails"]["est_cost_per_1k_usd"]
    )
