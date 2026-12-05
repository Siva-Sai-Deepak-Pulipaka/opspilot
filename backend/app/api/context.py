from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.rag.context_trimmer import TrimResult, trim_logs

router = APIRouter(prefix="/api/context", tags=["Context Engineering & Semantic Cache"])


class LogTrimRequest(BaseModel):
    raw_logs: str = Field(..., description="Unfiltered multi-line container or service logs")
    max_tokens: int = Field(default=300, ge=50, le=4000)


class CacheStoreRequest(BaseModel):
    query_text: str = Field(..., examples=["payment-worker crashed with ExitCode 137 OOMKilled"])
    rca_summary: str = Field(..., examples=["Container hit 64Mi memory limit during retry storm."])
    proposed_action: str = Field(
        ...,
        examples=["kubectl rollout restart deployment/payment-worker -n default"],
    )


class CacheLookupRequest(BaseModel):
    query_text: str = Field(
        ...,
        examples=["payment worker pod ran out of memory and terminated with code 137"],
    )


@router.post("/trim", response_model=TrimResult)
async def trim_container_logs(payload: LogTrimRequest) -> TrimResult:
    """Strips noise, deduplicates repeating lines, and trims raw logs to a token budget."""
    return trim_logs(payload.raw_logs, max_tokens=payload.max_tokens)


@router.post("/cache/store")
async def store_cached_diagnosis(payload: CacheStoreRequest, request: Request) -> dict[str, Any]:
    """Stores an incident diagnosis in the Redis semantic cache."""
    cache = request.app.state.semantic_cache
    return await cache.store(
        query_text=payload.query_text,
        diagnosis_payload={
            "rca_summary": payload.rca_summary,
            "proposed_action": payload.proposed_action,
        },
    )


@router.post("/cache/lookup")
async def lookup_cached_diagnosis(payload: CacheLookupRequest, request: Request) -> dict[str, Any]:
    """Checks Redis for a semantically similar past diagnosis."""
    cache = request.app.state.semantic_cache
    return await cache.lookup(payload.query_text)


@router.delete("/cache")
async def clear_semantic_cache(request: Request) -> dict[str, int]:
    """Clears all cached semantic entries from Redis."""
    cache = request.app.state.semantic_cache
    deleted = await cache.clear()
    return {"deleted_keys": deleted}