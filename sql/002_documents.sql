CREATE TABLE IF NOT EXISTS doc_chunks (
    chunk_id        TEXT PRIMARY KEY,
    doc_id          TEXT NOT NULL,
    tenant_id       TEXT NOT NULL,
    source_path     TEXT NOT NULL,
    section_heading TEXT NOT NULL DEFAULT '',
    content         TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    metadata        JSONB NOT NULL DEFAULT '{}'::jsonb,
    tsv             TSVECTOR GENERATED ALWAYS AS (
                        setweight(to_tsvector('simple', coalesce(section_heading, '') || ' ' || content), 'A')
                        || setweight(to_tsvector('english', coalesce(section_heading, '') || ' ' || content), 'B')
                    ) STORED,
    embedding       vector(1536),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_doc_chunks_tenant_doc
    ON doc_chunks (tenant_id, doc_id);

CREATE INDEX IF NOT EXISTS idx_doc_chunks_tsv
    ON doc_chunks USING GIN (tsv);

CREATE INDEX IF NOT EXISTS idx_doc_chunks_embedding_hnsw
    ON doc_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
