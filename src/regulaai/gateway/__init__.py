"""Unified Model Gateway contracts and providers."""

from regulaai.gateway.base import GenerationResult, LLMProvider, ProviderError
from regulaai.gateway.gateway import ModelGateway
from regulaai.gateway.providers import (
    ClaudeProvider,
    GeminiProvider,
    OfflineDeterministicProvider,
    OllamaProvider,
    cosine_similarity,
    deterministic_embed,
)

__all__ = [
    "ClaudeProvider",
    "GeminiProvider",
    "GenerationResult",
    "LLMProvider",
    "ModelGateway",
    "OfflineDeterministicProvider",
    "OllamaProvider",
    "ProviderError",
    "cosine_similarity",
    "deterministic_embed",
]
