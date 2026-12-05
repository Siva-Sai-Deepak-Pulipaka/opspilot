import math
from collections.abc import Sequence


def compute_reciprocal_rank(retrieved_sources: Sequence[str], expected_source: str) -> float:
    """Returns 1/rank (1-indexed) of the first matching runbook source file, or 0.0 if missed."""
    for idx, source in enumerate(retrieved_sources, start=1):
        if source == expected_source:
            return round(1.0 / idx, 4)
    return 0.0


def compute_hit_at_k(
    retrieved_sources: Sequence[str],
    expected_source: str,
    k: int = 3,
) -> float:
    """Returns 1.0 if expected_source appears in the top-k results, else 0.0."""
    return 1.0 if expected_source in retrieved_sources[:k] else 0.0


def compute_keyword_coverage(combined_context: str, expected_keywords: Sequence[str]) -> float:
    """Fraction of expected technical terms found (case-insensitive) in retrieved runbook context."""
    if not expected_keywords:
        return 1.0
    lower_context = combined_context.lower()
    hits = sum(1 for kw in expected_keywords if kw.lower() in lower_context)
    return round(hits / len(expected_keywords), 4)


def compute_percentile(values: Sequence[float], pct: float) -> float:
    """Computes nearest-rank percentile (e.g., pct=50 for p50, pct=95 for p95)."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil((pct / 100.0) * len(ordered)))
    return round(float(ordered[min(rank - 1, len(ordered) - 1)]), 2)