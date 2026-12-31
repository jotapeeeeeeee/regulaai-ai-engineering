"""Unit tests for Claude, Ollama, Gemini, OfflineDeterministic providers and ModelGateway."""

from __future__ import annotations

import json
from unittest.mock import patch

from regulaai.config import Settings
from regulaai.gateway import (
    ClaudeProvider,
    GeminiProvider,
    ModelGateway,
    OllamaProvider,
    ProviderError,
    cosine_similarity,
    deterministic_embed,
)


def test_claude_provider_serialization_and_usage(isolated_settings: Settings) -> None:
    isolated_settings.anthropic_api_key = "sk-ant-test-key"
    provider = ClaudeProvider(isolated_settings)
    assert provider.is_available()

    mock_resp = {
        "content": [{"type": "text", "text": "CET1 minimum is 7.0% [BCRA-CAP-A7724#c1]."}],
        "usage": {"input_tokens": 120, "output_tokens": 18},
    }
    with patch("regulaai.gateway.providers._http_json_post", return_value=mock_resp) as post_mock:
        res = provider.generate(
            system_prompt="sys",
            user_prompt="usr",
            tier="small",
        )
    assert res.provider == "claude"
    assert res.model == isolated_settings.anthropic_small_model
    assert res.input_tokens == 120
    assert res.output_tokens == 18
    called_url, called_payload, called_headers, _ = post_mock.call_args.args
    assert called_url == "https://api.anthropic.com/v1/messages"
    assert called_headers["x-api-key"] == "sk-ant-test-key"
    assert called_payload["system"] == "sys"


def test_ollama_provider_chat_and_embed_fallback(isolated_settings: Settings) -> None:
    provider = OllamaProvider(isolated_settings)
    mock_chat = {
        "message": {"content": "Respuesta local Ollama."},
        "prompt_eval_count": 80,
        "eval_count": 12,
    }
    with patch("regulaai.gateway.providers._http_json_post", return_value=mock_chat) as post_mock:
        res = provider.generate(system_prompt="s", user_prompt="u", tier="frontier")
    assert res.provider == "ollama"
    assert res.model == isolated_settings.ollama_frontier_model
    assert "Ollama" in res.text
    assert post_mock.call_args.args[0].endswith("/api/chat")

    with patch(
        "regulaai.gateway.providers._http_json_post", side_effect=ProviderError("no embed model")
    ):
        vecs = provider.embed(["capital minimo CET1"])
    assert len(vecs) == 1 and len(vecs[0]) == 128


def test_gemini_provider_serialization(isolated_settings: Settings) -> None:
    isolated_settings.gemini_api_key = "AIzaTestFakeKeyForUnitTest12345"
    provider = GeminiProvider(isolated_settings)
    assert provider.is_available()

    mock_gemini = {
        "candidates": [{"content": {"parts": [{"text": "LCR >= 100% [BASEL-LIQ-LCR#c1]."}]}}],
        "usageMetadata": {"promptTokenCount": 95, "candidatesTokenCount": 14},
    }
    with patch("regulaai.gateway.providers._http_json_post", return_value=mock_gemini) as post_mock:
        res = provider.generate(system_prompt="sys", user_prompt="usr", tier="frontier")
    assert res.provider == "gemini"
    assert res.model == isolated_settings.gemini_frontier_model
    assert "LCR" in res.text
    assert "x-goog-api-key" in post_mock.call_args.args[2]


def test_gateway_fallback_when_cloud_unconfigured(isolated_settings: Settings) -> None:
    gw = ModelGateway(isolated_settings)
    outcome = gw.generate(
        requested_provider="claude",
        system_prompt="sys",
        user_prompt="CET1",
        tier="small",
        raw_query="CET1 minimo",
        grounded_mode=False,
    )
    assert outcome.requested_provider == "claude"
    assert outcome.result.provider == "offline"
    assert outcome.fallback_reason is not None
    assert outcome.estimated_cost_usd > 0


def test_gateway_stream_records_ttft_tpot_and_cost(isolated_settings: Settings) -> None:
    gw = ModelGateway(isolated_settings)
    gen, meta = gw.stream(
        requested_provider="offline",
        system_prompt="sys",
        user_prompt="usr",
        tier="small",
        raw_query="CET1",
        grounded_mode=False,
    )
    text = "".join(list(gen))
    assert len(text) > 10
    assert float(meta["ttft_ms"]) > 0
    assert float(meta["estimated_cost_usd"]) >= 0
    assert meta["provider_used"] == "offline"


def test_deterministic_embedder_paraphrase_similarity() -> None:
    v1 = deterministic_embed(
        "¿Cuál es el mínimo regulatorio de CET1 y el colchón de conservación según BCRA?"
    )
    v2 = deterministic_embed("¿Qué mínimo de CET1 exige la normativa de capital BCRA A 7724?")
    v_other = deterministic_embed("Dame una receta de pasta carbonara italiana con huevo")
    assert cosine_similarity(v1, v2) >= 0.90
    assert cosine_similarity(v1, v_other) < 0.45
    assert json.dumps(v1)
