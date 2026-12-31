"""Unified ModelGateway handling provider selection, fallback chains, and USD cost accounting."""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass

from regulaai.config import MODEL_PRICING_PER_1M, ProviderName, Settings
from regulaai.gateway.base import GenerationResult, LLMProvider, ProviderError
from regulaai.gateway.providers import (
    ClaudeProvider,
    GeminiProvider,
    OfflineDeterministicProvider,
    OllamaProvider,
)
from regulaai.prompts.registry import estimate_tokens
from regulaai.schemas import Citation, ModelTier, SqlEvidence


@dataclass
class GatewayCallOutcome:
    result: GenerationResult
    requested_provider: str
    fallback_reason: str | None
    estimated_cost_usd: float


def compute_cost_usd(provider: str, tier: ModelTier, input_tokens: int, output_tokens: int) -> float:
    rates = MODEL_PRICING_PER_1M.get(provider, MODEL_PRICING_PER_1M["offline"])[tier]
    in_cost = (input_tokens / 1_000_000.0) * rates[0]
    out_cost = (output_tokens / 1_000_000.0) * rates[1]
    return round(in_cost + out_cost, 6)


class ModelGateway:
    """Routes calls across Claude, Ollama, Gemini, and OfflineDeterministic with failover."""

    def __init__(self, settings: Settings, providers: dict[str, LLMProvider] | None = None) -> None:
        self.settings = settings
        self.providers: dict[str, LLMProvider] = providers or {
            "offline": OfflineDeterministicProvider(),
            "claude": ClaudeProvider(settings),
            "ollama": OllamaProvider(settings),
            "gemini": GeminiProvider(settings),
        }

    def provider_status(self) -> dict[str, dict[str, object]]:
        status: dict[str, dict[str, object]] = {}
        for name, prov in self.providers.items():
            status[name] = {
                "available": prov.is_available(),
                "small_model": prov.model_for_tier("small"),
                "frontier_model": prov.model_for_tier("frontier"),
            }
        return status

    def _fallback_order(self, requested: ProviderName) -> list[str]:
        candidates = [requested, "ollama", "claude", "gemini", "offline"]
        ordered: list[str] = []
        for name in candidates:
            if name in self.providers and name not in ordered:
                ordered.append(name)
        return ordered

    def generate(
        self,
        *,
        requested_provider: ProviderName,
        system_prompt: str,
        user_prompt: str,
        tier: ModelTier,
        context_citations: list[Citation] | None = None,
        sql_evidence: list[SqlEvidence] | None = None,
        raw_query: str = "",
        grounded_mode: bool = True,
    ) -> GatewayCallOutcome:
        errors: list[str] = []
        for candidate in self._fallback_order(requested_provider):
            provider = self.providers[candidate]
            if candidate != requested_provider and not provider.is_available():
                continue
            try:
                res = provider.generate(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    tier=tier,
                    context_citations=context_citations,
                    sql_evidence=sql_evidence,
                    raw_query=raw_query,
                    grounded_mode=grounded_mode,
                )
                fallback_reason = None
                if candidate != requested_provider:
                    fallback_reason = (
                        "; ".join(errors) if errors else f"{requested_provider} unavailable"
                    )
                cost = compute_cost_usd(res.provider, tier, res.input_tokens, res.output_tokens)
                return GatewayCallOutcome(
                    result=res,
                    requested_provider=requested_provider,
                    fallback_reason=fallback_reason,
                    estimated_cost_usd=cost,
                )
            except ProviderError as exc:
                errors.append(f"{candidate}: {exc}")

        # Guaranteed offline fallback
        fallback = OfflineDeterministicProvider()
        res = fallback.generate(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            tier=tier,
            context_citations=context_citations,
            sql_evidence=sql_evidence,
            raw_query=raw_query,
            grounded_mode=grounded_mode,
        )
        return GatewayCallOutcome(
            result=res,
            requested_provider=requested_provider,
            fallback_reason="; ".join(errors) or "fallback to offline",
            estimated_cost_usd=compute_cost_usd("offline", tier, res.input_tokens, res.output_tokens),
        )

    def stream(
        self,
        *,
        requested_provider: ProviderName,
        system_prompt: str,
        user_prompt: str,
        tier: ModelTier,
        context_citations: list[Citation] | None = None,
        sql_evidence: list[SqlEvidence] | None = None,
        raw_query: str = "",
        grounded_mode: bool = True,
    ) -> tuple[Iterator[str], dict[str, object]]:
        """Return (delta_iterator, telemetry_holder) filled once the stream completes."""
        meta: dict[str, object] = {
            "requested_provider": requested_provider,
            "provider_used": requested_provider,
            "model_used": "",
            "fallback_reason": None,
            "ttft_ms": 0.0,
            "tpot_ms": 0.0,
            "input_tokens": estimate_tokens(system_prompt) + estimate_tokens(user_prompt),
            "output_tokens": 0,
            "estimated_cost_usd": 0.0,
            "full_text": "",
        }
        chosen_name = requested_provider
        chosen = self.providers.get(requested_provider)
        errors: list[str] = []
        if chosen is None or (requested_provider != "offline" and not chosen.is_available()):
            errors.append(f"{requested_provider} not configured/reachable")
            for candidate in self._fallback_order(requested_provider):
                if candidate == requested_provider:
                    continue
                if self.providers[candidate].is_available():
                    chosen_name = candidate  # type: ignore[assignment]
                    chosen = self.providers[candidate]
                    break
        if chosen is None:
            chosen_name = "offline"
            chosen = self.providers["offline"]

        meta["provider_used"] = chosen_name
        meta["model_used"] = chosen.model_for_tier(tier)
        if errors:
            meta["fallback_reason"] = "; ".join(errors)

        def _gen() -> Iterator[str]:
            nonlocal chosen_name, chosen
            t0 = time.perf_counter()
            first_token_at: float | None = None
            chunks: list[str] = []
            try:
                if chosen is None:
                    raise ProviderError("no provider selected")
                for piece in chosen.stream(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    tier=tier,
                    context_citations=context_citations,
                    sql_evidence=sql_evidence,
                    raw_query=raw_query,
                    grounded_mode=grounded_mode,
                ):
                    if first_token_at is None:
                        first_token_at = time.perf_counter()
                    chunks.append(piece)
                    yield piece
            except ProviderError as exc:
                if chosen_name == "offline":
                    raise
                meta["fallback_reason"] = f"{chosen_name}: {exc}"
                chosen_name = "offline"
                chosen = self.providers["offline"]
                meta["provider_used"] = "offline"
                meta["model_used"] = chosen.model_for_tier(tier)
                chunks.clear()
                first_token_at = None
                t0 = time.perf_counter()
                for piece in chosen.stream(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    tier=tier,
                    context_citations=context_citations,
                    sql_evidence=sql_evidence,
                    raw_query=raw_query,
                    grounded_mode=grounded_mode,
                ):
                    if first_token_at is None:
                        first_token_at = time.perf_counter()
                    chunks.append(piece)
                    yield piece

            t_end = time.perf_counter()
            full_text = "".join(chunks).strip()
            out_tok = estimate_tokens(full_text)
            ttft = ((first_token_at or t_end) - t0) * 1000.0
            total = (t_end - t0) * 1000.0
            tpot = (total - ttft) / max(out_tok - 1, 1)
            meta["full_text"] = full_text
            meta["output_tokens"] = out_tok
            meta["ttft_ms"] = round(max(ttft, 1.0), 2)
            meta["tpot_ms"] = round(max(tpot, 0.05), 2)
            meta["estimated_cost_usd"] = compute_cost_usd(
                str(meta["provider_used"]),
                tier,
                int(meta["input_tokens"]),  # type: ignore[arg-type]
                out_tok,
            )

        return _gen(), meta

    def embed(self, texts: list[str], provider_name: ProviderName = "offline") -> list[list[float]]:
        provider = self.providers.get(provider_name)
        if provider is None or (provider_name != "offline" and not provider.is_available()):
            provider = self.providers["offline"]
        return provider.embed(texts)
