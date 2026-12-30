import math
from collections.abc import Iterable
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from ..schemas.retrieval import DocumentChunk, SearchResult


def format_pgvector(vec: list[float]) -> str:
    if any(not math.isfinite(value) for value in vec):
        raise ValueError("pgvector values must be finite")
    return "[" + ",".join(f"{value:.8g}" for value in vec) + "]"


def fuse_rrf(
    vector_hits: Iterable[tuple[str, float | None, int]],
    lexical_hits: Iterable[tuple[str, int]],
    *,
    rrf_k: int = 60,
) -> list[SearchResult]:
    fused: dict[str, dict[str, Any]] = {}

    for chunk_id, cosine_distance, vector_rank in vector_hits:
        fused.setdefault(chunk_id, {})["vector"] = {
            "cosine_distance": cosine_distance,
            "rank": vector_rank,
        }
    for chunk_id, lexical_rank in lexical_hits:
        fused.setdefault(chunk_id, {})["lexical"] = {"rank": lexical_rank}

    results: list[SearchResult] = []
    for chunk_id, hits in fused.items():
        vector = hits.get("vector")
        lexical = hits.get("lexical")
        rrf_score = 0.0
        if vector:
            rrf_score += 1.0 / (rrf_k + vector["rank"])
        if lexical:
            rrf_score += 1.0 / (rrf_k + lexical["rank"])

        match_source = (
            "both"
            if vector is not None and lexical is not None
            else "vector"
            if vector is not None
            else "lexical"
        )
        results.append(
            SearchResult(
                chunk_id=chunk_id,
                doc_id="",
                tenant_id="",
                source_path="",
                section_heading="",
                content="",
                cosine_distance=vector["cosine_distance"] if vector else None,
                vector_rank=vector["rank"] if vector else None,
                lexical_rank=lexical["rank"] if lexical else None,
                rrf_score=rrf_score,
                match_source=match_source,
            )
        )
    return sorted(results, key=lambda result: result.rrf_score, reverse=True)


class SearchRepository:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def insert_chunks(
        self,
        chunks: list[DocumentChunk],
        embeddings: list[list[float]],
    ) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings must have the same length")

        query = """
            INSERT INTO doc_chunks (
                chunk_id, doc_id, tenant_id, source_path, section_heading,
                content, content_hash, metadata, embedding
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (chunk_id) DO UPDATE SET
                doc_id = EXCLUDED.doc_id,
                tenant_id = EXCLUDED.tenant_id,
                source_path = EXCLUDED.source_path,
                section_heading = EXCLUDED.section_heading,
                content = EXCLUDED.content,
                content_hash = EXCLUDED.content_hash,
                metadata = EXCLUDED.metadata,
                embedding = EXCLUDED.embedding,
                updated_at = now()
        """
        params = [
            (
                chunk.chunk_id,
                chunk.doc_id,
                chunk.tenant_id,
                chunk.source_path,
                chunk.section_heading,
                chunk.content,
                chunk.content_hash,
                Jsonb(chunk.metadata),
                format_pgvector(embedding),
            )
            for chunk, embedding in zip(chunks, embeddings, strict=True)
        ]

        async with self._pool.connection() as connection, connection.cursor() as cursor:
            await cursor.executemany(query, params)

    async def search_vector(
        self,
        tenant_id: str,
        query_embedding: list[float],
        limit: int = 20,
    ) -> list[SearchResult]:
        query = """
            SELECT chunk_id, doc_id, tenant_id, source_path, section_heading,
                   content, embedding <=> %s::vector AS cosine_distance
            FROM doc_chunks
            WHERE tenant_id = %s
            ORDER BY embedding <=> %s::vector
            LIMIT %s
        """
        vector = format_pgvector(query_embedding)

        async with self._pool.connection() as connection, connection.transaction():
            await connection.execute(
                "SET LOCAL hnsw.iterative_scan = relaxed_order;"
            )
            async with connection.cursor(row_factory=dict_row) as cursor:
                await cursor.execute(
                    query,
                    (vector, tenant_id, vector, limit),
                )
                rows = await cursor.fetchall()

        return [
            SearchResult(
                **row,
                vector_rank=index,
                lexical_rank=None,
                rrf_score=0.0,
                match_source="vector",
            )
            for index, row in enumerate(rows, start=1)
        ]

    async def search_lexical(
        self,
        tenant_id: str,
        query_text: str,
        identifiers: list[str],
        limit: int = 20,
    ) -> list[SearchResult]:
        identifier_query = " | ".join(
            "plainto_tsquery('simple', %s)" for _ in identifiers
        )
        query_parts = [
            "plainto_tsquery('english', %s)",
            identifier_query,
        ]
        tsquery = " | ".join(part for part in query_parts if part)
        query = f"""
            SELECT chunk_id, doc_id, tenant_id, source_path, section_heading,
                   content, ts_rank_cd(tsv, {tsquery}) AS lexical_score
            FROM doc_chunks
            WHERE tenant_id = %s
              AND tsv @@ ({tsquery})
            ORDER BY lexical_score DESC
            LIMIT %s
        """
        params: list[Any] = [
            query_text,
            *identifiers,
            tenant_id,
            query_text,
            *identifiers,
            limit,
        ]

        async with self._pool.connection() as connection, connection.cursor(
            row_factory=dict_row
        ) as cursor:
            await cursor.execute(query, params)
            rows = await cursor.fetchall()

        return [
            SearchResult(
                **row,
                cosine_distance=None,
                vector_rank=None,
                lexical_rank=index,
                rrf_score=0.0,
                match_source="lexical",
            )
            for index, row in enumerate(rows, start=1)
        ]

    async def search_hybrid_rrf(
        self,
        tenant_id: str,
        query_text: str,
        query_embedding: list[float],
        identifiers: list[str],
        limit: int = 10,
        candidate_limit: int = 25,
        rrf_k: int = 60,
    ) -> list[SearchResult]:
        vector = format_pgvector(query_embedding)
        identifier_query = " | ".join(
            "plainto_tsquery('simple', %s)" for _ in identifiers
        )
        tsquery = " | ".join(
            part
            for part in ["plainto_tsquery('english', %s)", identifier_query]
            if part
        )
        query = f"""
            WITH vector_hits AS (
                SELECT chunk_id, embedding <=> %s::vector AS cosine_distance,
                       ROW_NUMBER() OVER (
                           ORDER BY embedding <=> %s::vector
                       )::int AS vec_rank
                FROM doc_chunks
                WHERE tenant_id = %s
                ORDER BY embedding <=> %s::vector
                LIMIT %s
            ),
            lexical_hits AS (
                SELECT chunk_id,
                       ROW_NUMBER() OVER (
                           ORDER BY ts_rank_cd(tsv, {tsquery}) DESC
                       )::int AS lex_rank
                FROM doc_chunks
                WHERE tenant_id = %s
                  AND tsv @@ ({tsquery})
                ORDER BY ts_rank_cd(tsv, {tsquery}) DESC
                LIMIT %s
            )
            SELECT d.chunk_id, d.doc_id, d.tenant_id, d.source_path,
                   d.section_heading, d.content,
                   v.cosine_distance, v.vec_rank AS vector_rank,
                   l.lex_rank AS lexical_rank,
                   COALESCE(1.0 / (%s + v.vec_rank), 0.0)
                   + COALESCE(1.0 / (%s + l.lex_rank), 0.0) AS rrf_score,
                   CASE
                       WHEN v.chunk_id IS NOT NULL AND l.chunk_id IS NOT NULL THEN 'both'
                       WHEN v.chunk_id IS NOT NULL THEN 'vector'
                       ELSE 'lexical'
                   END AS match_source
            FROM vector_hits v
            FULL OUTER JOIN lexical_hits l ON v.chunk_id = l.chunk_id
            JOIN doc_chunks d
              ON d.chunk_id = COALESCE(v.chunk_id, l.chunk_id)
            WHERE d.tenant_id = %s
            ORDER BY rrf_score DESC
            LIMIT %s
        """
        params: list[Any] = [
            vector,
            vector,
            tenant_id,
            vector,
            candidate_limit,
            query_text,
            *identifiers,
            tenant_id,
            query_text,
            *identifiers,
            query_text,
            *identifiers,
            candidate_limit,
            rrf_k,
            rrf_k,
            tenant_id,
            limit,
        ]

        async with self._pool.connection() as connection, connection.transaction():
            await connection.execute(
                "SET LOCAL hnsw.iterative_scan = relaxed_order;"
            )
            async with connection.cursor(row_factory=dict_row) as cursor:
                await cursor.execute(query, params)
                rows = await cursor.fetchall()

        return [SearchResult(**row) for row in rows]
