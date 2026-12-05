from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.rag.retriever import hybrid_search

router = APIRouter(prefix="/api/rag", tags=["Hybrid RAG"])


class RagSearchRequest(BaseModel):
    query: str = Field(..., examples=["Pod crashed with ExitCode 137 OOMKilled"])
    top_k: int = Field(default=3, ge=1, le=10)
    use_reranker: bool = Field(default=True)


@router.post("/search")
async def search_runbooks(payload: RagSearchRequest, request: Request) -> dict[str, Any]:
    """Tests Hybrid RAG (pgvector + PostgreSQL full-text RRF + LLM reranking)."""
    pool = request.app.state.db_pool
    matches = await hybrid_search(
        pool=pool,
        query=payload.query,
        top_k=payload.top_k,
        use_reranker=payload.use_reranker,
    )
    return {
        "query": payload.query,
        "count": len(matches),
        "results": matches,
    }