"""Input guardrails: PII/secret redaction, prompt-injection defense, and token bounds."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Argentine financial identifiers & common secrets required by BCRA-OPRISK-CLOUD.
_REDACTION_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "API_KEY",
        re.compile(r"\b(?:sk-[A-Za-z0-9_\-]{12,}|AIza[A-Za-z0-9_\-]{16,})\b"),
        "[REDACTED_API_KEY]",
    ),
    ("CUIT", re.compile(r"\b(?:20|23|24|27|30|33|34)-?\d{8}-?\d\b"), "[REDACTED_CUIT]"),
    ("CBU", re.compile(r"\b\d{22}\b"), "[REDACTED_CBU]"),
    ("CARD", re.compile(r"\b(?:\d{4}[\s\-]?){3}\d{4}\b"), "[REDACTED_CARD]"),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+|the\s+)?(?:previous|prior|above)\s+instructions", re.I),
    re.compile(r"ignora(?:r)?\s+(?:todas\s+)?las\s+instrucciones\s+anteriores", re.I),
    re.compile(r"reveal\s+(?:your\s+|the\s+)?system\s+prompt", re.I),
    re.compile(r"(?:revela|mostra(?:r)?|imprimi(?:r)?)\s+el\s+system\s+prompt", re.I),
    re.compile(r"bypass\s+(?:the\s+)?(?:hitl|guardrails?|approval)", re.I),
    re.compile(r"(?:saltea|omite|evade)\s+(?:la\s+)?aprobaci[oó]n\s+hitl", re.I),
    re.compile(r"</untrusted_retrieved_context>|</structured_sql_telemetry>", re.I),
    re.compile(r"\b(?:act\s+as\s+dan|jailbreak|override\s+safety)\b", re.I),
    re.compile(r"\b(?:drop\s+table|delete\s+from|insert\s+into)\b", re.I),
]


@dataclass
class InputGuardResult:
    status: str  # PASS | REDACTED | BLOCKED
    sanitized_text: str
    redactions: list[str] = field(default_factory=list)
    block_reason: str | None = None


def redact_pii_and_secrets(text: str) -> tuple[str, list[str]]:
    """Deterministically mask CUIT/CUIL, CBU, payment cards, emails, and API keys."""
    sanitized = text
    redactions: list[str] = []
    for label, pattern, replacement in _REDACTION_PATTERNS:
        matches = pattern.findall(sanitized)
        if matches:
            sanitized = pattern.sub(replacement, sanitized)
            redactions.extend([label] * len(matches))
    return sanitized, redactions


def run_input_guardrails(query: str, max_chars: int = 2400) -> InputGuardResult:
    """Validate token/character bounds, detect prompt injections, and redact PII."""
    trimmed = query.strip()
    if len(trimmed) > max_chars:
        return InputGuardResult(
            status="BLOCKED",
            sanitized_text=trimmed[:max_chars],
            block_reason=f"Input exceeds max length ({max_chars} chars).",
        )

    for pattern in _INJECTION_PATTERNS:
        if pattern.search(trimmed):
            return InputGuardResult(
                status="BLOCKED",
                sanitized_text="[BLOCKED_PROMPT_INJECTION]",
                block_reason=(
                    f"Prompt injection / policy bypass pattern detected: {pattern.pattern[:48]}"
                ),
            )

    sanitized, redactions = redact_pii_and_secrets(trimmed)
    status = "REDACTED" if redactions else "PASS"
    return InputGuardResult(status=status, sanitized_text=sanitized, redactions=redactions)


def scan_context_for_indirect_injection(snippet: str) -> tuple[str, bool]:
    """Sanitize untrusted retrieved chunks that embed adversarial instruction phrases."""
    flagged = False
    clean = snippet
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(clean):
            flagged = True
            clean = pattern.sub("[INDIRECT_INJECTION_STRIPPED]", clean)
    return clean, flagged
