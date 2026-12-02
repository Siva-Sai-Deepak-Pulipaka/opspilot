from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
import redis.asyncio as redis

from app.api.alerts import router as alerts_router
from app.api.context import router as context_router
from app.api.rag import router as rag_router
from app.config import settings
from app.graph.workflow import build_graph
from app.observability.cache import SemanticCache


@asynccontextmanager
async def lifespan(app: FastAPI):
    connection_kwargs = {
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": dict_row,
    }

    async with AsyncConnectionPool(
        conninfo=settings.database_url,
        min_size=2,
        max_size=10,
        open=False,
        kwargs=connection_kwargs,
    ) as pool:
        checkpointer = AsyncPostgresSaver(pool)
        await checkpointer.setup()

        redis_client = redis.from_url(settings.redis_url, decode_responses=True)
        semantic_cache = SemanticCache(redis_client)


        app.state.db_pool = pool
        app.state.checkpointer = checkpointer
        app.state.redis = redis_client
        app.state.semantic_cache = semantic_cache
        app.state.graph = build_graph(checkpointer, db_pool=pool, semantic_cache=semantic_cache)

        try:
            yield
        finally:
            await redis_client.aclose()


app = FastAPI(
    title="OpsPilot API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(alerts_router)
app.include_router(rag_router)
app.include_router(context_router)


@app.get("/health")
async def health_check(request: Request) -> dict[str, Any]:
    pool: AsyncConnectionPool = request.app.state.db_pool
    redis_client: redis.Redis = request.app.state.redis

    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SELECT extname FROM pg_extension WHERE extname = 'vector';")
            vector_row = await cur.fetchone()

            await cur.execute("SELECT to_regclass('public.checkpoints') AS tbl;")
            ckpt_row = await cur.fetchone()

            await cur.execute("SELECT to_regclass('public.incidents') AS tbl;")
            inc_row = await cur.fetchone()

    redis_ok = await redis_client.ping()

    return {
        "status": "ok",
        "postgres_pgvector": bool(vector_row),
        "langgraph_checkpoints_ready": bool(ckpt_row and ckpt_row["tbl"]),
        "incidents_table_ready": bool(inc_row and inc_row["tbl"]),
        "redis_connected": bool(redis_ok),
    }