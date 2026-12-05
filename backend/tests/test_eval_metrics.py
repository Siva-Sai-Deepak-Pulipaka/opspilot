from app.observability.eval_metrics import (
    compute_hit_at_k,
    compute_keyword_coverage,
    compute_percentile,
    compute_reciprocal_rank,
)


def test_reciprocal_rank_and_hit_at_k():
    sources = ["02-postgres.md", "01-oom.md", "03-redis.md"]
    assert compute_reciprocal_rank(sources, "02-postgres.md") == 1.0
    assert compute_reciprocal_rank(sources, "01-oom.md") == 0.5
    assert compute_reciprocal_rank(sources, "99-missing.md") == 0.0

    assert compute_hit_at_k(sources, "01-oom.md", k=1) == 0.0
    assert compute_hit_at_k(sources, "01-oom.md", k=3) == 1.0


def test_keyword_coverage_is_case_insensitive():
    context = "Container terminated with EXITCODE 137 due to oomkilled limit."
    score = compute_keyword_coverage(context, ["ExitCode 137", "OOMKilled", "rollout restart"])
    assert score == round(2 / 3, 4)


def test_compute_percentile():
    latencies = [100.0, 200.0, 300.0, 400.0, 1000.0]
    assert compute_percentile(latencies, 50) == 300.0
    assert compute_percentile(latencies, 95) == 1000.0