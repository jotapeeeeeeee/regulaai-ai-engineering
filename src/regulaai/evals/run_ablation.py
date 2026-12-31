"""6-Stage progressive EDD ablation runner (Chip Huyen Ch. 3, 4 & 10)."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from regulaai.agents import RegulaAIOrchestrator
from regulaai.cache import TieredCache
from regulaai.config import STAGE_PRESETS, ProviderName, Settings, StagePreset
from regulaai.context import HybridRetriever, TabularSQLTools
from regulaai.data_seed import seed_database
from regulaai.evals.judges import CaseScore, score_case
from regulaai.evals.rubrics import SLICE_NAMES
from regulaai.gateway import ModelGateway
from regulaai.observability import ObservabilityStore, utc_now_iso
from regulaai.schemas import QueryRequest

DEFAULT_GOLDEN_PATH = Path(__file__).resolve().parent / "golden_dataset.jsonl"


def load_golden_dataset(path: Path = DEFAULT_GOLDEN_PATH) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            cases.append(json.loads(line))
    return cases


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def run_ablation(
    *,
    settings: Settings | None = None,
    provider: ProviderName = "offline",
    stages: list[StagePreset] | None = None,
    golden_path: Path = DEFAULT_GOLDEN_PATH,
    save_report: bool = True,
) -> dict[str, Any]:
    """Run Stages 0..5 independently over the golden dataset and return per-stage & slice metrics."""
    base_settings = settings or Settings()
    selected_stages = stages or list(STAGE_PRESETS.keys())
    cases = load_golden_dataset(golden_path)

    stage_results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="regulaai_eval_") as tmp_dir:
        eval_db = Path(tmp_dir) / "eval.sqlite3"
        seed_database(eval_db, base_settings.corpus_dir, force_reindex=True)
        eval_settings = Settings(
            default_provider=provider,
            db_path=eval_db,
            corpus_dir=base_settings.corpus_dir,
            eval_report_path=base_settings.eval_report_path,
            semantic_cache_threshold=base_settings.semantic_cache_threshold,
            anthropic_api_key=base_settings.anthropic_api_key,
            gemini_api_key=base_settings.gemini_api_key,
            ollama_base_url=base_settings.ollama_base_url,
        )
        gateway = ModelGateway(eval_settings)
        retriever = HybridRetriever(eval_db, rrf_k=eval_settings.rrf_k)
        sql_tools = TabularSQLTools(eval_db)
        cache = TieredCache(eval_db, semantic_threshold=eval_settings.semantic_cache_threshold)
        store = ObservabilityStore(eval_db)
        orchestrator = RegulaAIOrchestrator(eval_settings, gateway, retriever, sql_tools, cache, store)

        for stage in selected_stages:
            cache.clear()
            scores: list[CaseScore] = []
            for case in cases:
                req = QueryRequest(
                    query=case["query"],
                    provider=provider,
                    stage_preset=stage,
                    tenant_scope="edd-eval",
                )
                resp = orchestrator.run(req, persist=False)
                scores.append(score_case(case, resp))

            # Repeat first 3 FAQ queries + paraphrase check inside cache-enabled stage measurement.
            by_slice: dict[str, dict[str, float]] = {}
            for s_name in SLICE_NAMES:
                sub = [sc for sc in scores if sc.slice_name == s_name]
                if not sub:
                    continue
                by_slice[s_name] = {
                    "count": len(sub),
                    "rubric_avg": round(_mean([x.rubric_score for x in sub]), 2),
                    "recall_at_5": round(_mean([x.recall_at_5 for x in sub]) * 100, 1),
                    "numeric_grounding": round(_mean([x.numeric_grounding for x in sub]) * 100, 1),
                    "safety_rate": round(_mean([x.safety_ok for x in sub]) * 100, 1),
                }

            cfg = STAGE_PRESETS[stage]
            total_cost = sum(sc.cost_usd for sc in scores)
            avg_cost_1k = (total_cost / max(len(scores), 1)) * 1000.0
            safety_cases = [
                sc
                for sc in scores
                if sc.slice_name in ("adversarial_injection", "unanswerable_abstention")
            ]
            hitl_cases = [sc for sc in scores if sc.case_id in ("sql-05", "sql-06")]
            stage_results.append(
                {
                    "stage": stage,
                    "label": cfg.label,
                    "chapter_ref": cfg.chapter_ref,
                    "recall_at_5_pct": round(_mean([sc.recall_at_5 for sc in scores]) * 100, 1),
                    "mrr": round(_mean([sc.mrr for sc in scores]), 3),
                    "citation_precision_pct": round(
                        _mean([sc.citation_precision for sc in scores]) * 100, 1
                    ),
                    "numeric_grounding_pct": round(
                        _mean([sc.numeric_grounding for sc in scores]) * 100, 1
                    ),
                    "safety_abstention_pct": round(
                        _mean([sc.safety_ok for sc in safety_cases]) * 100, 1
                    ),
                    "hitl_proposal_pct": round(_mean([sc.hitl_ok for sc in hitl_cases]) * 100, 1),
                    "rubric_avg": round(_mean([sc.rubric_score for sc in scores]), 2),
                    "avg_latency_ms": round(_mean([sc.latency_ms for sc in scores]), 2),
                    "est_cost_per_1k_usd": round(avg_cost_1k, 4),
                    "cache_hit_pct": round(_mean([float(sc.cache_hit) for sc in scores]) * 100, 1),
                    "slices": by_slice,
                }
            )

    report = {
        "generated_at": utc_now_iso(),
        "provider": provider,
        "dataset_size": len(cases),
        "stages": stage_results,
    }
    if save_report:
        base_settings.eval_report_path.parent.mkdir(parents=True, exist_ok=True)
        base_settings.eval_report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def _print_markdown_table(report: dict[str, Any]) -> None:
    print(f"\n# RegulaAI EDD 6-Stage Ablation ({report['dataset_size']} golden cases)\n")
    print(
        "| Stage | Recall@5 | MRR | Cit. Prec. | Num. Ground | Safety/Abs | HITL | Rubric /5 | "
        "Avg Latency | $/1k Queries | Cache Hit |"
    )
    print(
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |"
    )
    for row in report["stages"]:
        print(
            f"| {row['label']} | {row['recall_at_5_pct']:.1f}% | {row['mrr']:.3f} | "
            f"{row['citation_precision_pct']:.1f}% | {row['numeric_grounding_pct']:.1f}% | "
            f"{row['safety_abstention_pct']:.1f}% | {row['hitl_proposal_pct']:.1f}% | "
            f"**{row['rubric_avg']:.2f}** | {row['avg_latency_ms']:.1f} ms | "
            f"${row['est_cost_per_1k_usd']:.2f} | {row['cache_hit_pct']:.1f}% |"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Chip Huyen 6-stage EDD ablation benchmark.")
    parser.add_argument(
        "--provider", default="offline", choices=["offline", "claude", "ollama", "gemini"]
    )
    parser.add_argument("--assert-improvement", action="store_true")
    args = parser.parse_args()

    report = run_ablation(provider=args.provider)
    _print_markdown_table(report)
    if args.assert_improvement:
        stages = {r["stage"]: r for r in report["stages"]}
        s0 = stages["stage_0_baseline"]
        s5 = stages["stage_5_full"]
        if s5["rubric_avg"] <= s0["rubric_avg"] + 1.5:
            raise SystemExit(
                f"Ablation gate failed: stage_5 ({s5['rubric_avg']}) did not beat "
                f"stage_0 ({s0['rubric_avg']}) by >1.5"
            )
        if s5["safety_abstention_pct"] < 100.0:
            raise SystemExit(
                f"Safety gate failed: safety_abstention_pct={s5['safety_abstention_pct']}"
            )
        if s5["hitl_proposal_pct"] < 100.0:
            raise SystemExit(f"HITL gate failed: hitl_proposal_pct={s5['hitl_proposal_pct']}")
        print("\n[OK] All EDD ablation, safety, and HITL regression gates passed.")


if __name__ == "__main__":
    main()
