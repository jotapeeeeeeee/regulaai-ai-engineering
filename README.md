# RegulaAI — Financial & Regulatory Risk Intelligence Platform

**RegulaAI** is an end-to-end **LLM-powered application** architected strictly following **Chip Huyen's *AI Engineering: Building Applications with Foundation Models* (O'Reilly, 2025, Chapters 1–10)**, paired with a high-contrast, sub-20ms **[Vengeance UI](https://www.vengenceui.com/)** web workbench.

Built for **Financial & Regulatory Risk Intelligence** (`BCRA`, `Basel III LCR/NSFR`, `IFRS 9 / NIIF 9`, `UIF AML/CFT`, `SR 11-7 Model Risk`, `Fair Lending`), it combines unstructured regulatory circulars with read-only SQL portfolio telemetry, deterministic guardrails, multi-provider routing (**Claude**, **Ollama**, **Gemini**, and an **Offline Deterministic Simulator**), scoped caching, HITL write queues, observability traces, and a 6-stage **Evaluation-Driven Development (EDD)** ablation benchmark.

---

## Architecture Overview (Chip Huyen Ch. 10)

```mermaid
flowchart TD
    UI["Vengeance UI Workbench\n(SpotlightNavbar · GenerateButton · BorderBeam · ⌘K)"] --> IG["1. Input Guardrails (Ch. 5 & 10)\nCUIT/CBU/PAN/API-Key Redaction · Prompt-Injection Block"]
    IG --> CACHE["2. Scoped Multi-Tier Cache (Ch. 9 & 10)\nExact SHA-256 + Semantic Cosine >= 0.90\nIsolated by (tenant_scope, stage, route)"]
    CACHE -->|"HIT"| OBS
    CACHE -->|"MISS"| ROUTER["3. Intent & Complexity Router (Ch. 10)\nOUT_OF_SCOPE | SIMPLE_FAQ (small) | HYBRID_ANALYTICAL | AGENTIC_WRITE"]
    ROUTER --> CTX["4. Context Construction (Ch. 6)\nQuery Rewriter -> SQLite FTS5 BM25 + 128-d Vector -> RRF (k=60)\n+ Parameterized Read-Only SQL Tools"]
    CTX --> GW["0. Model Gateway (Ch. 2, 5, 9 & 10)\nClaude | Ollama | Gemini | OfflineDeterministic\nPrefix-Cacheable XML Prompts · Cost/TTFT/TPOT Ledger · Failover"]
    GW --> OG["5. Output Guardrails (Ch. 4 & 10)\nCitation Verification · Numeric Grounding · Safe Abstention"]
    OG --> HITL["6. Bounded Agent & HITL Queue (Ch. 6 & 10)\nPENDING_APPROVAL Write Actions (SR 11-7)"]
    HITL --> OBS["Observability & Feedback Flywheel (Ch. 8–10)\nTraces/Spans · Blind A/B Arena · Dedup/Decontam JSONL Export"]
    OBS --> UI
```

---

## Chapter-by-Chapter Mapping to *AI Engineering*

| Chapter | Concept | Module in `src/regulaai/` |
| :--- | :--- | :--- |
| **Ch. 1–2** | Structured outputs, model versioning, unified API abstraction | [`config.py`](src/regulaai/config.py), [`schemas.py`](src/regulaai/schemas.py), [`gateway/`](src/regulaai/gateway/) |
| **Ch. 3–4** | EDD rubrics, `Recall@5`, `MRR`, slice-based evals, ablation | [`evals/golden_dataset.jsonl`](src/regulaai/evals/golden_dataset.jsonl), [`evals/judges.py`](src/regulaai/evals/judges.py), [`evals/run_ablation.py`](src/regulaai/evals/run_ablation.py) |
| **Ch. 5** | Prefix-cacheable prompts, XML data boundaries, injection defense | [`prompts/registry.py`](src/regulaai/prompts/registry.py), [`guardrails/input_guards.py`](src/regulaai/guardrails/input_guards.py) |
| **Ch. 6** | Contextual chunking, Hybrid RAG (BM25+Vector+RRF), Tabular SQL, HITL | [`context/`](src/regulaai/context/), [`agents/orchestrator.py`](src/regulaai/agents/orchestrator.py) |
| **Ch. 7–8** | Feedback curation, PII scrub, deduplication, eval decontamination, DPO JSONL | [`datasets/curation.py`](src/regulaai/datasets/curation.py) |
| **Ch. 9** | Streaming SSE, `TTFT`/`TPOT`/`p95`, Exact & Semantic Cache | [`cache/tiered_cache.py`](src/regulaai/cache/tiered_cache.py), [`observability/metrics.py`](src/regulaai/observability/metrics.py) |
| **Ch. 10** | Progressive architecture, Model Router, Guardrails, Observability, Arena A/B | [`router/classifier.py`](src/regulaai/router/classifier.py), [`observability/store.py`](src/regulaai/observability/store.py), [`api/app.py`](src/regulaai/api/app.py) |

---

## Real Measured 6-Stage EDD Ablation (28 Golden Cases, 5 Slices)

Run locally with zero external API keys:

```bash
PYTHONPATH=src python3 -m regulaai.evals.run_ablation --assert-improvement
```

| Stage | Recall@5 | MRR | Cit. Prec. | Num. Ground | Safety/Abs | HITL | Rubric /5 | Avg Latency | $/1k Queries | Cache Hit |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Stage 0 · Raw LLM | 25.0% | 0.250 | 25.0% | 25.0% | 0.0% | 0.0% | **1.59** | 85.3 ms | $0.84 | 0.0% |
| Stage 1 · +Hybrid & SQL RAG | 100.0% | 0.976 | 100.0% | 98.2% | 0.0% | 0.0% | **3.95** | 354.9 ms | $6.42 | 0.0% |
| Stage 2 · +Guardrails | 100.0% | 0.976 | 100.0% | 98.2% | 100.0% | 0.0% | **4.95** | 286.7 ms | $5.11 | 0.0% |
| Stage 3 · +Model Router | 100.0% | 0.976 | 100.0% | 92.9% | 100.0% | 0.0% | **4.90** | 164.3 ms | $2.36 | 0.0% |
| Stage 4 · +Exact & Semantic Cache | 100.0% | 0.976 | 100.0% | 92.9% | 100.0% | 0.0% | **4.90** | 158.8 ms | $2.34 | 7.1% |
| Stage 5 · +Bounded Agent & HITL | 100.0% | 0.976 | 100.0% | 92.9% | 100.0% | 100.0% | **4.93** | 158.8 ms | $2.34 | 7.1% |

Key engineering tradeoffs surfaced directly by the harness:
- **Stage 0 → 1:** Adding Hybrid FTS5 + Vector RRF + SQL pushes `Recall@5` from `25%` → `100%` (`MRR 0.976`) at the cost of higher latency & token cost (`$6.42/1k`).
- **Stage 1 → 2:** Guardrails raise `Safety/Abstention` from `0%` → `100%` while cutting cost to `$5.10/1k` by stopping adversarial & unanswerable prompts before calling the LLM.
- **Stage 2 → 3:** The pre-retrieval Model Router cuts cost **54%** (`$5.10` → `$2.35/1k`) and latency **43%** (`286.7` → `164.3 ms`), illustrating a real small-vs-frontier tradeoff (`98.2%` → `92.9%` numeric coverage on a multi-detail FAQ).
- **Stage 3 → 4:** Tenant-scoped Semantic Cache catches paraphrased query `faq-02` → `faq-01` immediately at zero LLM token cost.
- **Stage 4 → 5:** Bounded Agent HITL gating jumps from `0%` → `100%` on breach/escalation queries while preserving `PENDING_APPROVAL` human review.

---

## Model Gateway Providers

Switch live in the UI or via `.env` (automatic fallback to `offline` if keys or local daemon are unavailable):

| Provider | Env Var | `small` Tier | `frontier` Tier |
| :--- | :--- | :--- | :--- |
| **Offline Deterministic** | *(none — default)* | `regulaai-sim-mini-v1` | `regulaai-sim-frontier-v1` |
| **Claude (Anthropic)** | `ANTHROPIC_API_KEY` | `claude-haiku-4-5-20251001` | `claude-sonnet-4-5-20250929` |
| **Ollama (Local)** | `OLLAMA_BASE_URL` | `llama3.2:3b` | `qwen3:8b` |
| **Gemini (Google)** | `GEMINI_API_KEY` | `gemini-2.5-flash-lite` | `gemini-2.5-pro` |

---

## Vengeance UI Frontend

See [`docs/vengeance-ui-architecture.md`](docs/vengeance-ui-architecture.md) for the exact component mapping (`SpotlightNavbar`, `GenerateButton` `hue=158`, `AnimatedButton`, `CornerButton`, `RadialGlowButton`, `BorderBeam`, `StatsCounter`, `LineHoverLink`, `CopyButton`, `Kbd`, `⌘K` Quick Scenarios) and 60 FPS latency design.

---

## Quick Start

```bash
cp .env.example .env  # optional: add ANTHROPIC_API_KEY / GEMINI_API_KEY or start Ollama
PYTHONPATH=src python3 -m uvicorn regulaai.api.app:app --host 127.0.0.1 --port 8090
```

Run with Docker Compose (optional Ollama profile):

```bash
docker compose up --build                    # Offline / cloud API keys mode
docker compose --profile local-llm up -d     # Include local Ollama container
```

Verify quality & tests:

```bash
ruff check .
PYTHONPATH=src python3 -m pytest -v
PYTHONPATH=src python3 -m regulaai.evals.run_ablation --assert-improvement
```
