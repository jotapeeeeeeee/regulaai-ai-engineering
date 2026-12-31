"""Abstract interface and result dataclasses for the unified Model Gateway."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass

from regulaai.schemas import Citation, ModelTier, SqlEvidence


class ProviderError(RuntimeError):
    """Raised when an upstream LLM provider is misconfigured, unreachable, or fails."""


@dataclass
class GenerationResult:
    text: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    ttft_ms: float
    tpot_ms: float
    total_ms: float


class LLMProvider(ABC):
    """Common contract implemented by Claude, Ollama, Gemini, and OfflineDeterministic."""

    name: str

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if credentials or local endpoint appear configured."""

    @abstractmethod
    def model_for_tier(self, tier: ModelTier) -> str:
        """Return pinned model ID for the requested tier ('small' or 'frontier')."""

    @abstractmethod
    def generate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: ModelTier,
        temperature: float = 0.0,
        max_tokens: int = 700,
        context_citations: list[Citation] | None = None,
        sql_evidence: list[SqlEvidence] | None = None,
        raw_query: str = "",
        grounded_mode: bool = True,
    ) -> GenerationResult:
        """Generate a complete response with latency/token telemetry."""

    def stream(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: ModelTier,
        temperature: float = 0.0,
        max_tokens: int = 700,
        context_citations: list[Citation] | None = None,
        sql_evidence: list[SqlEvidence] | None = None,
        raw_query: str = "",
        grounded_mode: bool = True,
    ) -> Iterator[str]:
        """Yield text deltas; providers may override with native SSE/NDJSON streaming."""
        result = self.generate(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            tier=tier,
            temperature=temperature,
            max_tokens=max_tokens,
            context_citations=context_citations,
            sql_evidence=sql_evidence,
            raw_query=raw_query,
            grounded_mode=grounded_mode,
        )
        words = result.text.split(" ")
        for idx, word in enumerate(words):
            yield word + ("" if idx == len(words) - 1 else " ")

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return L2-normalized dense embeddings."""
