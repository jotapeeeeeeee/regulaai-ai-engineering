"""Typed runtime settings and progressive architecture stage presets (Chip Huyen Ch. 10)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

ProviderName = Literal["offline", "claude", "ollama", "gemini"]
StagePreset = Literal[
    "stage_0_baseline",
    "stage_1_rag",
    "stage_2_guardrails",
    "stage_3_router",
    "stage_4_cache",
    "stage_5_full",
]


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class PipelineStageConfig:
    """Feature flags enabling incremental ablation from raw LLM (Stage 0) to full stack (Stage 5)."""

    name: StagePreset
    label: str
    chapter_ref: str
    enable_rag: bool = False
    enable_sql: bool = False
    enable_query_rewrite: bool = False
    enable_guardrails: bool = False
    enable_router: bool = False
    enable_cache: bool = False
    enable_agent_hitl: bool = False


STAGE_PRESETS: dict[StagePreset, PipelineStageConfig] = {
    "stage_0_baseline": PipelineStageConfig(
        name="stage_0_baseline",
        label="Stage 0 · Raw LLM",
        chapter_ref="Ch. 2",
    ),
    "stage_1_rag": PipelineStageConfig(
        name="stage_1_rag",
        label="Stage 1 · +Hybrid & SQL RAG",
        chapter_ref="Ch. 6",
        enable_rag=True,
        enable_sql=True,
        enable_query_rewrite=True,
    ),
    "stage_2_guardrails": PipelineStageConfig(
        name="stage_2_guardrails",
        label="Stage 2 · +Guardrails",
        chapter_ref="Ch. 5 & 10",
        enable_rag=True,
        enable_sql=True,
        enable_query_rewrite=True,
        enable_guardrails=True,
    ),
    "stage_3_router": PipelineStageConfig(
        name="stage_3_router",
        label="Stage 3 · +Model Router",
        chapter_ref="Ch. 10",
        enable_rag=True,
        enable_sql=True,
        enable_query_rewrite=True,
        enable_guardrails=True,
        enable_router=True,
    ),
    "stage_4_cache": PipelineStageConfig(
        name="stage_4_cache",
        label="Stage 4 · +Exact & Semantic Cache",
        chapter_ref="Ch. 9 & 10",
        enable_rag=True,
        enable_sql=True,
        enable_query_rewrite=True,
        enable_guardrails=True,
        enable_router=True,
        enable_cache=True,
    ),
    "stage_5_full": PipelineStageConfig(
        name="stage_5_full",
        label="Stage 5 · +Bounded Agent & HITL",
        chapter_ref="Ch. 6 & 10",
        enable_rag=True,
        enable_sql=True,
        enable_query_rewrite=True,
        enable_guardrails=True,
        enable_router=True,
        enable_cache=True,
        enable_agent_hitl=True,
    ),
}

# Realistic USD per 1M tokens pricing ledger used by ModelGateway cost accounting.
MODEL_PRICING_PER_1M: dict[str, dict[str, tuple[float, float]]] = {
    "claude": {
        "small": (0.80, 4.00),      # Haiku 4.5
        "frontier": (3.00, 15.00),  # Sonnet 4.5
    },
    "gemini": {
        "small": (0.10, 0.40),      # Gemini 2.5 Flash-Lite
        "frontier": (1.25, 10.00),  # Gemini 2.5 Pro
    },
    "ollama": {
        "small": (0.05, 0.05),      # Amortized local compute estimate
        "frontier": (0.18, 0.25),
    },
    "offline": {
        "small": (0.15, 0.60),      # Simulated Haiku/Flash-class cost for realistic ablation
        "frontier": (2.50, 10.00),  # Simulated Sonnet/Pro-class cost for realistic ablation
    },
}


@dataclass
class Settings:
    """Environment-backed runtime settings for RegulaAI."""

    default_provider: ProviderName = field(
        default_factory=lambda: _normalize_provider(os.getenv("REGULAAI_DEFAULT_PROVIDER", "offline"))
    )
    db_path: Path = field(
        default_factory=lambda: Path(
            os.getenv("REGULAAI_DB_PATH", str(_project_root() / "data" / "regulaai.sqlite3"))
        )
    )
    corpus_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv("REGULAAI_CORPUS_DIR", str(_project_root() / "data" / "corpus"))
        )
    )
    eval_report_path: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "REGULAAI_EVAL_REPORT",
                str(_project_root() / "data" / "latest_ablation.json"),
            )
        )
    )
    semantic_cache_threshold: float = field(
        default_factory=lambda: float(os.getenv("REGULAAI_SEMANTIC_CACHE_THRESHOLD", "0.90"))
    )
    cache_ttl_seconds: int = field(
        default_factory=lambda: int(os.getenv("REGULAAI_CACHE_TTL_SECONDS", "3600"))
    )
    max_input_chars: int = 2400
    max_agent_steps: int = 4
    retriever_top_k: int = 5
    rrf_k: int = 60
    min_retrieval_relevance: float = 0.26

    # Provider credentials & endpoints
    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    anthropic_small_model: str = field(
        default_factory=lambda: os.getenv("ANTHROPIC_SMALL_MODEL", "claude-haiku-4-5-20251001")
    )
    anthropic_frontier_model: str = field(
        default_factory=lambda: os.getenv("ANTHROPIC_FRONTIER_MODEL", "claude-sonnet-4-5-20250929")
    )

    ollama_base_url: str = field(
        default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    )
    ollama_small_model: str = field(
        default_factory=lambda: os.getenv("OLLAMA_SMALL_MODEL", "llama3.2:3b")
    )
    ollama_frontier_model: str = field(
        default_factory=lambda: os.getenv("OLLAMA_FRONTIER_MODEL", "qwen3:8b")
    )
    ollama_embed_model: str = field(
        default_factory=lambda: os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
    )

    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_small_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_SMALL_MODEL", "gemini-2.5-flash-lite")
    )
    gemini_frontier_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_FRONTIER_MODEL", "gemini-2.5-pro")
    )

    provider_timeout_s: float = 25.0


def _normalize_provider(raw: str) -> ProviderName:
    val = raw.strip().lower()
    if val in ("offline", "claude", "ollama", "gemini"):
        return val  # type: ignore[return-value]
    return "offline"
