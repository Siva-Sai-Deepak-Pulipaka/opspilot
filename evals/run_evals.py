import argparse
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from typing import Any

# Ensure backend/app is importable regardless of working directory
ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from langchain_ollama import ChatOllama  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402
from psycopg_pool import AsyncConnectionPool  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
import redis.asyncio as redis  # noqa: E402

from app.config import settings  # noqa: E402
from app.observability.cache import SemanticCache  # noqa: E402
from app.observability.eval_metrics import (  # noqa: E402
    compute_hit_at_k,
    compute_keyword_coverage,
    compute_percentile,
    compute_reciprocal_rank,
)
from app.rag.context_trimmer import trim_logs  # noqa: E402
from app.rag.retriever import hybrid_search  # noqa: E402

DATASET_PATH = Path(__file__).resolve().parent / "golden_incidents.json"
REPORT_PATH = Path(__file__).resolve().parent / "latest_report.json"


class JudgeVerdict(BaseModel):
    relevance_score: float = Field(..., ge=0.0, le=10.0)
    rationale: str


async def llm_judge_context(query: str, retrieved_chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """Optional zero-cost local Llama 3.1 judge scoring retrieved context usefulness (0-10)."""
    context_blob = "\n\n".join(c["content"] for c in retrieved_chunks)
    prompt = (
        "You are an impartial SRE evaluation judge. Score from 0 to 10 how accurately the "
        "retrieved runbook excerpts diagnose and remediate the incident query.\n\n"
        f"Incident Query: {query}\n\n"
        f"Retrieved Context:\n{context_blob}"
    )
    try:
        llm = ChatOllama(
            model=settings.ollama_chat_model,
            base_url=settings.ollama_base_url,
            temperature=0,
        ).with_structured_output(JudgeVerdict)
        verdict: JudgeVerdict = await llm.ainvoke(prompt)
        return {
            "judge_score": round(verdict.relevance_score, 2),
            "judge_rationale": verdict.rationale,
        }
    except Exception as exc:
        return {"judge_score": None, "judge_rationale": f"Judge skipped ({exc.__class__.__name__})"}


def benchmark_log_trimmer() -> dict[str, Any]:
    """Benchmarks Day 4 Context Engineering log compression on a 151-line noisy pod dump."""
    lines = [f"2026-12-05T10:00:{i % 60:02d}Z INFO GET /health 200 OK req_id=h{i}" for i in range(100)]
    lines += [
        f"2026-12-05T10:01:{i % 60:02d}Z ERROR ConnectionRefusedError: settlement-db:5432 req_id=e{i}"
        for i in range(50)
    ]
    lines.append("2026-12-05T10:02:00Z FATAL ExitCode 137 / OOMKilled: exceeded 64Mi memory limit")

    res = trim_logs("\n".join(lines), max_tokens=200)
    return {
        "original_lines": res.original_line_count,
        "kept_lines": res.kept_line_count,
        "original_tokens_est": res.original_tokens_est,
        "trimmed_tokens_est": res.trimmed_tokens_est,
        "compression_pct": res.compression_pct,
    }


async def benchmark_semantic_cache() -> dict[str, Any]:
    """Measures Redis Semantic Cache hit accuracy and latency on a paraphrased alert."""
    redis_client = redis.from_url(settings.redis_url, decode_responses=True)
    cache = SemanticCache(redis_client, prefix="opspilot:evalcache:")
    try:
        await cache.clear()
        await cache.store(
            query_text="payment-worker crashed with ExitCode 137 OOMKilled during retry storm",
            diagnosis_payload={"rca_summary": "OOMKilled due to 64Mi limit.", "action_type": "restart_deployment"},
        )
        hit_res = await cache.lookup(
            "payment worker container ran out of memory and terminated with exit code 137"
        )
        miss_res = await cache.lookup(
            "EC2 instance failed StatusCheckFailed_System hardware alarm"
        )
        return {
            "paraphrase_hit": hit_res["hit"],
            "paraphrase_similarity": hit_res["similarity_score"],
            "paraphrase_latency_ms": hit_res["latency_ms"],
            "unrelated_hit": miss_res["hit"],
            "unrelated_similarity": miss_res["similarity_score"],
        }
    finally:
        await cache.clear()
        await redis_client.aclose()


async def run_evaluation(use_reranker: bool, with_judge: bool) -> dict[str, Any]:
    cases = json.loads(DATASET_PATH.read_text(encoding="utf-8"))

    conn_kwargs = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
    case_reports: list[dict[str, Any]] = []
    latencies_ms: list[float] = []

    async with AsyncConnectionPool(
        conninfo=settings.database_url,
        min_size=1,
        max_size=4,
        open=False,
        kwargs=conn_kwargs,
    ) as pool:
        for case in cases:
            start = time.perf_counter()
            matches = await hybrid_search(
                pool=pool,
                query=case["query"],
                top_k=3,
                use_reranker=use_reranker,
            )
            elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
            latencies_ms.append(elapsed_ms)

            sources = [m["source_file"] for m in matches]
            combined_text = "\n".join(m["content"] for m in matches)

            hit_at_1 = compute_hit_at_k(sources, case["expected_source_file"], k=1)
            hit_at_3 = compute_hit_at_k(sources, case["expected_source_file"], k=3)
            rr = compute_reciprocal_rank(sources, case["expected_source_file"])
            kw_cov = compute_keyword_coverage(combined_text, case["expected_keywords"])

            entry: dict[str, Any] = {
                "id": case["id"],
                "expected_source_file": case["expected_source_file"],
                "top_retrieved_source": sources[0] if sources else None,
                "hit_at_1": hit_at_1,
                "hit_at_3": hit_at_3,
                "reciprocal_rank": rr,
                "keyword_coverage": kw_cov,
                "latency_ms": elapsed_ms,
            }

            if with_judge and matches:
                entry.update(await llm_judge_context(case["query"], matches))

            case_reports.append(entry)
            status_tag = "PASS" if hit_at_3 == 1.0 else "MISS"
            print(
                f"[{status_tag}] {case['id']:<26} | top={str(entry['top_retrieved_source']):<36} "
                f"| MRR={rr:.2f} | KW={kw_cov * 100:5.1f}% | {elapsed_ms:7.1f}ms"
            )

    n = len(case_reports)
    summary = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "use_reranker": use_reranker,
        "with_judge": with_judge,
        "total_cases": n,
        "rag_metrics": {
            "hit_at_1_pct": round((sum(c["hit_at_1"] for c in case_reports) / n) * 100, 1),
            "hit_at_3_pct": round((sum(c["hit_at_3"] for c in case_reports) / n) * 100, 1),
            "mrr": round(sum(c["reciprocal_rank"] for c in case_reports) / n, 4),
            "avg_keyword_coverage_pct": round(
                (sum(c["keyword_coverage"] for c in case_reports) / n) * 100, 1
            ),
            "p50_latency_ms": compute_percentile(latencies_ms, 50),
            "p95_latency_ms": compute_percentile(latencies_ms, 95),
        },
        "log_trimmer_benchmark": benchmark_log_trimmer(),
        "semantic_cache_benchmark": await benchmark_semantic_cache(),
        "cases": case_reports,
    }

    if with_judge:
        scores = [c["judge_score"] for c in case_reports if c.get("judge_score") is not None]
        summary["rag_metrics"]["avg_llm_judge_score"] = (
            round(sum(scores) / len(scores), 2) if scores else None
        )

    REPORT_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run OpsPilot Hybrid RAG & Context Evals.")
    parser.add_argument(
        "--no-reranker",
        action="store_true",
        help="Benchmark pure pgvector + tsvector RRF without Llama 3.1 reranking.",
    )
    parser.add_argument(
        "--with-judge",
        action="store_true",
        help="Also grade retrieved context using local Llama 3.1 LLM-as-a-Judge.",
    )
    args = parser.parse_args()

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    report = asyncio.run(
        run_evaluation(use_reranker=not args.no_reranker, with_judge=args.with_judge)
    )

    rag = report["rag_metrics"]
    trim = report["log_trimmer_benchmark"]
    cache = report["semantic_cache_benchmark"]

    print("\n================ OPSPILOT EVAL SUMMARY ================")
    print(f"Hybrid RAG Hit@1          : {rag['hit_at_1_pct']}%")
    print(f"Hybrid RAG Hit@3          : {rag['hit_at_3_pct']}%")
    print(f"Hybrid RAG MRR            : {rag['mrr']}")
    print(f"Avg Keyword Grounding     : {rag['avg_keyword_coverage_pct']}%")
    print(f"Retrieval Latency p50/p95 : {rag['p50_latency_ms']}ms / {rag['p95_latency_ms']}ms")
    if "avg_llm_judge_score" in rag:
        print(f"Local LLM Judge (0-10)    : {rag['avg_llm_judge_score']}")
    print(
        f"Log Trimmer Compression   : {trim['original_lines']} -> {trim['kept_lines']} lines "
        f"({trim['compression_pct']}% tokens saved)"
    )
    print(
        f"Redis Semantic Cache      : paraphrase_hit={cache['paraphrase_hit']} "
        f"(sim={cache['paraphrase_similarity']}, {cache['paraphrase_latency_ms']}ms) | "
        f"unrelated_hit={cache['unrelated_hit']}"
    )
    print(f"Saved full JSON report to : {REPORT_PATH}")


if __name__ == "__main__":
    main()