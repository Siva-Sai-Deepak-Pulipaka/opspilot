from app.rag.context_trimmer import trim_logs


def test_drops_healthcheck_noise_and_deduplicates_errors():
    lines = []
    # 100 noisy healthcheck lines
    for i in range(100):
        lines.append(
            f"2026-12-01T10:00:{i % 60:02d}Z INFO GET /health 200 OK req_id=abc{i}"
        )
    # 50 identical database retry errors with varying timestamps/UUIDs
    for i in range(50):
        lines.append(
            f"2026-12-01T10:01:{i % 60:02d}Z ERROR ConnectionRefusedError: Failed to connect to settlement-db:5432 req_id=err{i}"
        )
    # 1 fatal crash line at the end
    lines.append(
        "2026-12-01T10:02:01Z FATAL ExitCode 137 / OOMKilled: container exceeded 64Mi memory limit"
    )

    raw_logs = "\n".join(lines)
    result = trim_logs(raw_logs, max_tokens=200)

    assert result.original_line_count == 151
    assert result.dropped_noise_lines == 100
    assert result.compression_pct >= 80.0
    assert "[repeated 50x]" in result.cleaned_logs
    assert "ExitCode 137 / OOMKilled" in result.cleaned_logs
    assert "/health" not in result.cleaned_logs


def test_enforces_strict_token_budget():
    raw_logs = "\n".join(
        f"2026-12-01T10:00:00Z ERROR Unique failure event number {i} on settlement-db:5432"
        for i in range(60)
    )
    result = trim_logs(raw_logs, max_tokens=100)

    assert result.trimmed_tokens_est <= 100
    assert result.kept_line_count < 60