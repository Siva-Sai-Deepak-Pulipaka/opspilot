import re
from collections import OrderedDict
from typing import Any

from pydantic import BaseModel

# Patterns for high-churn fields that waste tokens and block deduplication
ISO_TIMESTAMP_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"
)
UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
REQ_ID_RE = re.compile(r"\b(?:req_id|trace_id|correlation_id)=[A-Za-z0-9_-]+\b", re.IGNORECASE)

NOISE_PATTERNS = (
    "/health",
    "/metrics",
    "liveness probe",
    "readiness probe",
    "200 ok",
    "heartbeat",
)

HIGH_SIGNAL_KEYWORDS = (
    "fatal",
    "critical",
    "panic",
    "oom",
    "exitcode",
    "exit code",
    "traceback",
    "exception",
    "error",
    "crashloop",
    "refused",
)

WARN_KEYWORDS = ("warn", "warning", "timeout", "retry", "spike", "degraded", "throttle")


class TrimResult(BaseModel):
    cleaned_logs: str
    original_line_count: int
    kept_line_count: int
    dropped_noise_lines: int
    original_tokens_est: int
    trimmed_tokens_est: int
    compression_pct: float


def estimate_tokens(text: str) -> int:
    """Fast token estimate (roughly 1 LLM token per 4 characters of log text)."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def normalize_line(line: str) -> str:
    """Strips timestamps and ephemeral IDs while preserving hosts, ports, and error codes."""
    cleaned = ISO_TIMESTAMP_RE.sub("", line)
    cleaned = UUID_RE.sub("<uuid>", cleaned)
    cleaned = REQ_ID_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def score_line_priority(normalized_line: str) -> int:
    """Priority tiers: 3 = FATAL/ERROR, 2 = WARN/RETRY, 1 = normal INFO, 0 = healthcheck noise."""
    lower = normalized_line.lower()
    if any(k in lower for k in HIGH_SIGNAL_KEYWORDS):
        return 3
    if any(k in lower for k in WARN_KEYWORDS):
        return 2
    if any(p in lower for p in NOISE_PATTERNS) or lower.startswith("debug"):
        return 0
    return 1


def trim_logs(raw_logs: str, max_tokens: int = 400) -> TrimResult:
    """Compresses raw container logs by dropping noise, deduplicating repeats, and capping tokens."""
    raw_lines = [line for line in raw_logs.splitlines() if line.strip()]
    original_line_count = len(raw_lines)
    original_tokens = estimate_tokens(raw_logs)

    if not raw_lines:
        return TrimResult(
            cleaned_logs="",
            original_line_count=0,
            kept_line_count=0,
            dropped_noise_lines=0,
            original_tokens_est=0,
            trimmed_tokens_est=0,
            compression_pct=0.0,
        )

    # 1. Normalize, drop noisy probes/debug lines, and deduplicate while preserving order
    deduped: OrderedDict[str, dict[str, Any]] = OrderedDict()
    dropped_noise = 0

    for raw in raw_lines:
        norm = normalize_line(raw)
        if not norm:
            dropped_noise += 1
            continue

        priority = score_line_priority(norm)
        if priority == 0:
            dropped_noise += 1
            continue

        if norm in deduped:
            deduped[norm]["count"] += 1
        else:
            deduped[norm] = {"line": norm, "priority": priority, "count": 1}

    # 2. Annotate repeated lines with occurrence count
    candidates: list[dict[str, Any]] = []
    for idx, entry in enumerate(deduped.values()):
        text = entry["line"]
        if entry["count"] > 1:
            text = f"{text} [repeated {entry['count']}x]"
        candidates.append(
            {
                "order": idx,
                "priority": entry["priority"],
                "text": text,
                "tokens": estimate_tokens(text),
            }
        )

    # 3. Pick highest-priority signals first (tie-breaker: later lines closer to the crash)
    ranked = sorted(candidates, key=lambda c: (c["priority"], c["order"]), reverse=True)

    max_chars = max_tokens * 4
    selected: list[dict[str, Any]] = []
    used_chars = 0

    for item in ranked:
        newline_cost = 1 if selected else 0
        line_chars = len(item["text"]) + newline_cost

        if used_chars + line_chars <= max_chars:
            selected.append(item)
            used_chars += line_chars
        elif not selected:
            # Always preserve at least the top critical line, truncated to exact budget
            item_copy = dict(item)
            item_copy["text"] = item["text"][:max_chars]
            selected.append(item_copy)
            break

    # 4. Restore chronological order so the LLM reads the incident sequence accurately
    selected.sort(key=lambda c: c["order"])
    cleaned_text = "\n".join(item["text"] for item in selected)

    trimmed_tokens = estimate_tokens(cleaned_text)
    compression_pct = (
        round((1.0 - (trimmed_tokens / original_tokens)) * 100.0, 1)
        if original_tokens > 0
        else 0.0
    )

    return TrimResult(
        cleaned_logs=cleaned_text,
        original_line_count=original_line_count,
        kept_line_count=len(selected),
        dropped_noise_lines=dropped_noise,
        original_tokens_est=original_tokens,
        trimmed_tokens_est=trimmed_tokens,
        compression_pct=max(0.0, compression_pct),
    )