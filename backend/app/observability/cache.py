import json
import math
import time
import uuid
from typing import Any

import redis.asyncio as redis
from langchain_ollama import OllamaEmbeddings

from app.config import settings


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Computes cosine similarity (0.0 to 1.0) between two equal-length vectors."""
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class SemanticCache:
    """Redis-backed semantic cache that matches paraphrased incident alerts by embedding similarity."""

    def __init__(
        self,
        redis_client: redis.Redis,
        threshold: float = 0.82,
        ttl_seconds: int = 3600,
        prefix: str = "opspilot:semcache:",
    ) -> None:
        self.redis = redis_client
        self.threshold = threshold
        self.ttl_seconds = ttl_seconds
        self.prefix = prefix
        self.embedder = OllamaEmbeddings(
            model=settings.ollama_embed_model,
            base_url=settings.ollama_base_url,
        )

    async def store(self, query_text: str, diagnosis_payload: dict[str, Any]) -> dict[str, Any]:
        """Embeds an incident signature and stores its diagnosis in Redis with a TTL."""
        start = time.perf_counter()
        embedding = await self.embedder.aembed_query(query_text)
        key = f"{self.prefix}{uuid.uuid4().hex[:10]}"

        record = {
            "query_text": query_text,
            "embedding": embedding,
            "diagnosis": diagnosis_payload,
            "stored_at": time.time(),
        }
        await self.redis.set(key, json.dumps(record), ex=self.ttl_seconds)

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "cache_key": key,
            "ttl_seconds": self.ttl_seconds,
            "latency_ms": elapsed_ms,
        }

    async def lookup(self, query_text: str) -> dict[str, Any]:
        """Searches Redis entries by cosine similarity and returns a hit if >= threshold."""
        start = time.perf_counter()
        query_vec = await self.embedder.aembed_query(query_text)

        keys = [k async for k in self.redis.scan_iter(match=f"{self.prefix}*")]
        if not keys:
            return {
                "hit": False,
                "similarity_score": 0.0,
                "threshold": self.threshold,
                "latency_ms": round((time.perf_counter() - start) * 1000, 2),
                "matched_query": None,
                "diagnosis": None,
            }

        raw_entries = await self.redis.mget(keys)
        best_score = -1.0
        best_record: dict[str, Any] | None = None

        for raw in raw_entries:
            if not raw:
                continue
            record = json.loads(raw)
            score = cosine_similarity(query_vec, record["embedding"])
            if score > best_score:
                best_score = score
                best_record = record

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        is_hit = best_record is not None and best_score >= self.threshold

        return {
            "hit": is_hit,
            "similarity_score": round(max(0.0, best_score), 4),
            "threshold": self.threshold,
            "latency_ms": elapsed_ms,
            "matched_query": best_record["query_text"] if is_hit and best_record else None,
            "diagnosis": best_record["diagnosis"] if is_hit and best_record else None,
        }

    async def clear(self) -> int:
        """Deletes all semantic cache keys from Redis."""
        keys = [k async for k in self.redis.scan_iter(match=f"{self.prefix}*")]
        if not keys:
            return 0
        return int(await self.redis.delete(*keys))