import asyncio
from pathlib import Path

import httpx
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from support_copilot_service.clients.embedding_client import (
    OpenAICompatibleEmbeddingClient,
)
from support_copilot_service.config import get_settings
from support_copilot_service.rag.chunker import (
    chunk_markdown,
    embedding_text,
    extract_identifiers,
)
from support_copilot_service.repositories.search_repo import SearchRepository
from support_copilot_service.schemas.retrieval import SearchResult

TEST_QUERIES = [
    "customer received a shattered parcel, how long do they have to claim?",
    "what is the refund process for a damaged item?",
    "how quickly should a premium customer receive a response?",
    "when should a delayed tracked package be escalated?",
    "what does ERR-REFUND-409 mean?",
    "what does ERR-LEDGER-503 mean?",
    "eligibility for SKU-PRO-900",
    "what is the return window in POL-NONREFUND-09?",
    "can a TIER-2-VIP customer bypass the POL-DAMAGED-14 wait window?",
    "what is the SLA for TIER-2-VIP and ERR-REFUND-409?",
]


def _result_line(result: SearchResult) -> str:
    return (
        f"{result.chunk_id:<28} "
        f"vec={result.vector_rank!s:<4} "
        f"lex={result.lexical_rank!s:<4} "
        f"rrf={result.rrf_score:.6f} "
        f"source={result.match_source}"
    )


def _print_top(label: str, results: list[SearchResult]) -> None:
    print(f"\n{label}")
    if not results:
        print("  (no hits)")
        return
    for result in results[:3]:
        print(f"  {_result_line(result)}")


async def seed_policies(
    repo: SearchRepository,
    embedding_client: OpenAICompatibleEmbeddingClient,
) -> int:
    policies_dir = (
        Path(__file__).resolve().parents[1] / "data" / "policies"
    )
    chunks = []

    for policy_path in sorted(policies_dir.glob("*/*.md")):
        tenant_id = policy_path.parent.name
        relative_path = policy_path.relative_to(policies_dir).as_posix()
        doc_id = relative_path.removesuffix(".md")
        chunks.extend(
            chunk_markdown(
                policy_path.read_text(encoding="utf-8"),
                doc_id=doc_id,
                tenant_id=tenant_id,
                source_path=relative_path,
            )
        )

    embeddings = await embedding_client.embed_texts(
        [embedding_text(chunk) for chunk in chunks]
    )
    await repo.insert_chunks(chunks, embeddings)
    return len(chunks)


async def compare_queries(
    repo: SearchRepository,
    embedding_client: OpenAICompatibleEmbeddingClient,
) -> None:
    for query_number, query_text in enumerate(TEST_QUERIES, start=1):
        query_embedding = await embedding_client.embed_query(query_text)
        identifiers = extract_identifiers(query_text)

        vector_hits = await repo.search_vector("acme", query_embedding, limit=3)
        lexical_hits = await repo.search_lexical(
            "acme", query_text, identifiers, limit=3
        )
        hybrid_hits = await repo.search_hybrid_rrf(
            "acme",
            query_text,
            query_embedding,
            identifiers,
            limit=3,
        )

        print(f"\nQuery {query_number}: {query_text}")
        print(f"Identifiers: {identifiers or '(none)'}")
        _print_top("Vector-Only Top 3", vector_hits)
        _print_top("Lexical-Only Top 3", lexical_hits)
        _print_top("Hybrid RRF Top 3", hybrid_hits)


async def verify_cross_tenant(
    repo: SearchRepository,
    embedding_client: OpenAICompatibleEmbeddingClient,
) -> None:
    cross_tenant_code = "GLOBEX-CARRIER-5D"
    query_embedding = await embedding_client.embed_query(cross_tenant_code)
    hits = await repo.search_hybrid_rrf(
        "acme",
        cross_tenant_code,
        query_embedding,
        [cross_tenant_code],
        limit=3,
    )
    globex_hits = [hit for hit in hits if hit.tenant_id == "globex"]
    print(
        f"\nCross-tenant check ({cross_tenant_code}): "
        f"{len(globex_hits)} globex hits in ACME search"
    )
    if globex_hits:
        raise RuntimeError("Cross-tenant leakage detected")


async def main() -> None:
    settings = get_settings()
    pool = AsyncConnectionPool(
        conninfo=settings.database_url,
        open=False,
        kwargs={"row_factory": dict_row},
    )
    await pool.open()

    try:
        async with httpx.AsyncClient(
            timeout=settings.llm_timeout_seconds
        ) as http_client:
            embedding_client = OpenAICompatibleEmbeddingClient(
                http_client, settings
            )
            repo = SearchRepository(pool)
            chunk_count = await seed_policies(repo, embedding_client)
            print(f"Seeded {chunk_count} policy chunks")
            await compare_queries(repo, embedding_client)
            await verify_cross_tenant(repo, embedding_client)
    finally:
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
