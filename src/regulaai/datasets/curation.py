"""Dataset Engineering flywheel: PII scrub, dedup, decontamination & JSONL export (Ch. 7 & 8)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Literal

from regulaai.guardrails.input_guards import redact_pii_and_secrets

ExportFormat = Literal["regression", "dpo"]


def _norm_key(text: str) -> str:
    cleaned = " ".join(text.lower().strip().split())
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def export_curated_dataset(
    db_path: Path,
    *,
    fmt: ExportFormat = "regression",
    golden_path: Path | None = None,
) -> tuple[list[dict[str, object]], dict[str, int]]:
    """Export deduplicated, PII-clean feedback records decontaminated against golden test set."""
    golden_hashes: set[str] = set()
    if golden_path and golden_path.exists():
        for line in golden_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            golden_hashes.add(_norm_key(item.get("query", "")))

    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT f.feedback_id, f.rating, f.reason_tag, f.user_edit, f.created_at,
                   t.trace_id, t.query_redacted, t.answer, t.route, t.stage_preset,
                   t.citations_json
            FROM feedback_events f
            JOIN traces t ON t.trace_id = f.trace_id
            ORDER BY f.created_at DESC
            """
        ).fetchall()
    finally:
        conn.close()

    seen: set[str] = set()
    records: list[dict[str, object]] = []
    skipped_dup = 0
    skipped_decontam = 0
    pii_scrubbed = 0

    for r in rows:
        prompt_clean, p_red = redact_pii_and_secrets(r["query_redacted"] or "")
        ans_clean, a_red = redact_pii_and_secrets(r["answer"] or "")
        edit_clean = None
        e_red: list[str] = []
        if r["user_edit"]:
            edit_clean, e_red = redact_pii_and_secrets(r["user_edit"])
        if p_red or a_red or e_red:
            pii_scrubbed += 1

        dedup_key = _norm_key(prompt_clean)
        if dedup_key in seen:
            skipped_dup += 1
            continue
        if fmt == "dpo" and dedup_key in golden_hashes:
            # Never leak held-out eval prompts into preference-tuning data (Ch. 8 decontamination).
            skipped_decontam += 1
            continue
        seen.add(dedup_key)

        if fmt == "dpo":
            if not edit_clean and r["rating"] != "down":
                continue
            records.append(
                {
                    "id": r["feedback_id"],
                    "trace_id": r["trace_id"],
                    "prompt": prompt_clean,
                    "chosen": edit_clean or "[NEEDS_HUMAN_GOLD_RESPONSE]",
                    "rejected": ans_clean,
                    "reason_tag": r["reason_tag"],
                    "route": r["route"],
                }
            )
        else:
            citations = json.loads(r["citations_json"] or "[]")
            records.append(
                {
                    "id": r["feedback_id"],
                    "trace_id": r["trace_id"],
                    "query": prompt_clean,
                    "rating": r["rating"],
                    "reason_tag": r["reason_tag"],
                    "reference_answer": (
                        edit_clean if edit_clean else (ans_clean if r["rating"] == "up" else None)
                    ),
                    "expected_docs": sorted({c.get("doc_id", "") for c in citations if c.get("doc_id")}),
                    "route": r["route"],
                    "stage_preset": r["stage_preset"],
                }
            )

    stats = {
        "total_feedback": len(rows),
        "exported": len(records),
        "skipped_duplicates": skipped_dup,
        "skipped_decontaminated": skipped_decontam,
        "pii_scrubbed": pii_scrubbed,
    }
    return records, stats
