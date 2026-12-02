from typing import Any
from langchain_ollama import ChatOllama, OllamaEmbeddings
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from app.config import settings
from app.rag.ingest import format_pgvector


class ScoredCandidate(BaseModel):
    chunk_id: int = Field(..., description="The exact ID of the candidate chunk")
    relevance_score: float = Field(..., ge=0.0, le=10.0, description="Relevance from 0 to 10")
    reason: str = Field(..., description="One-sentence explanation of why this runbook applies")


class RerankBatchOutput(BaseModel):
    ranked_items: list[ScoredCandidate]


async def rerank_candidates(query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Uses local Llama 3.1 with structured Pydantic output to score and rerank RRF candidates."""
    if not candidates:
        return []

    formatted_blocks = "\n\n".join(
        f"[ID: {c['id']}] ({c['section_title']})\n{c['content']}"
        for c in candidates
    )

    prompt = (
        "You are an SRE retrieval reranker. Score each runbook chunk from 0 to 10 based on how "
        "directly it diagnoses or remediates the incident query below.\n\n"
        f"Incident Query: {query}\n\n"
        f"Candidate Runbook Chunks:\n{formatted_blocks}"
    )

    try:
        llm = ChatOllama(
            model=settings.ollama_chat_model,
            base_url=settings.ollama_base_url,
            temperature=0,
        ).with_structured_output(RerankBatchOutput)

        response: RerankBatchOutput = await llm.ainvoke(prompt)
        score_map = {item.chunk_id: item for item in response.ranked_items}

        for cand in candidates:
            scored = score_map.get(cand["id"])
            if scored:
                cand["rerank_score"] = round(scored.relevance_score, 2)
                cand["rerank_reason"] = scored.reason
            else:
                cand["rerank_score"] = 0.0
                cand["rerank_reason"] = "Not scored by reranker"

        candidates.sort(key=lambda x: (x["rerank_score"], x["rrf_score"]), reverse=True)
    except Exception as exc:
        # Graceful degradation: fall back to RRF ranking if local LLM output fails validation
        for cand in candidates:
            cand["rerank_score"] = None
            cand["rerank_reason"] = f"Fallback to RRF ({exc.__class__.__name__})"

    return candidates


async def hybrid_search(
    pool: AsyncConnectionPool,
    query: str,
    top_k: int = 3,
    use_reranker: bool = True,
) -> list[dict[str, Any]]:
    """Runs pgvector + PostgreSQL full-text hybrid search with Reciprocal Rank Fusion (RRF)."""
    embedder = OllamaEmbeddings(
        model=settings.ollama_embed_model,
        base_url=settings.ollama_base_url,
    )
    query_vec = await embedder.aembed_query(query)
    vec_literal = format_pgvector(query_vec)

    # Fetch slightly more candidates before reranking down to top_k
    candidate_limit = max(top_k * 2, 6)

    sql = """
    WITH query_tsq AS (
        SELECT NULLIF(
            replace(plainto_tsquery('english', %s)::text, ' & ', ' | '),
            ''
        )::tsquery AS q
    ),
    vector_search AS (
        SELECT
            id,
            ROW_NUMBER() OVER (ORDER BY embedding <=> %s::vector) AS v_rank
        FROM runbook_chunks
        ORDER BY embedding <=> %s::vector
        LIMIT 15
    ),
    keyword_search AS (
        SELECT
            r.id,
            ROW_NUMBER() OVER (ORDER BY ts_rank(r.tsv, qt.q) DESC) AS k_rank
        FROM runbook_chunks r
        CROSS JOIN query_tsq qt
        WHERE qt.q IS NOT NULL AND r.tsv @@ qt.q
        ORDER BY ts_rank(r.tsv, qt.q) DESC
        LIMIT 15
    ),
    rrf_scores AS (
        SELECT
            COALESCE(v.id, k.id) AS id,
            v.v_rank AS vector_rank,
            k.k_rank AS keyword_rank,
            (
                COALESCE(1.0 / (60.0 + v.v_rank), 0.0) +
                COALESCE(1.0 / (60.0 + k.k_rank), 0.0)
            ) AS rrf_score
        FROM vector_search v
        FULL OUTER JOIN keyword_search k ON v.id = k.id
    )
    SELECT
        r.id,
        r.source_file,
        r.section_title,
        r.content,
        s.vector_rank,
        s.keyword_rank,
        ROUND(s.rrf_score::numeric, 5) AS rrf_score
    FROM rrf_scores s
    JOIN runbook_chunks r ON r.id = s.id
    ORDER BY s.rrf_score DESC
    LIMIT %s;
    """

    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                sql,
                (query, vec_literal, vec_literal, candidate_limit),
            )
            rows = await cur.fetchall()

    results = [dict(row) for row in rows]
    for r in results:
        r["rrf_score"] = float(r["rrf_score"])

    if use_reranker and results:
        results = await rerank_candidates(query, results)

    return results[:top_k]