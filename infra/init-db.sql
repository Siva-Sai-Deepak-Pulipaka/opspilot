CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS incidents (
    thread_id     TEXT PRIMARY KEY,
    alert_name    TEXT NOT NULL,
    severity      TEXT NOT NULL DEFAULT 'warning',
    service_name  TEXT,
    namespace     TEXT DEFAULT 'default',
    status        TEXT NOT NULL DEFAULT 'INGESTED',
    payload       JSONB NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS runbook_chunks (
    id             SERIAL PRIMARY KEY,
    source_file    TEXT NOT NULL,
    section_title  TEXT,
    content        TEXT NOT NULL,
    embedding      vector(768),
    tsv            tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_runbook_chunks_tsv
    ON runbook_chunks USING GIN (tsv);

CREATE INDEX IF NOT EXISTS idx_runbook_chunks_embedding
    ON runbook_chunks USING hnsw (embedding vector_cosine_ops);