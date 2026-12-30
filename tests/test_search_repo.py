import math

import pytest
from psycopg.types.json import Jsonb

from support_copilot_service.repositories.search_repo import (
    SearchRepository,
    format_pgvector,
    fuse_rrf,
)
from support_copilot_service.schemas.retrieval import DocumentChunk


def test_format_pgvector_formats_finite_values() -> None:
    assert format_pgvector([1.25, 2.0, -3.123456789]) == "[1.25,2,-3.1234568]"


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_format_pgvector_rejects_non_finite_values(value: float) -> None:
    with pytest.raises(ValueError, match="finite"):
        format_pgvector([value])


def test_fuse_rrf_uses_float_score_and_identifies_sources() -> None:
    results = fuse_rrf(
        [("both", 0.1, 1), ("vector", 0.2, 2)],
        [("both", 1), ("lexical", 3)],
        rrf_k=60,
    )

    assert results[0].chunk_id == "both"
    assert results[0].match_source == "both"
    assert results[0].rrf_score == pytest.approx(2.0 / 61.0)
    assert results[1].chunk_id == "vector"
    assert results[1].match_source == "vector"
    assert results[2].chunk_id == "lexical"
    assert results[2].match_source == "lexical"


@pytest.mark.asyncio
async def test_insert_chunks_uses_batch_params_and_jsonb() -> None:
    cursor = _MockCursor()
    pool = _MockPool(cursor)
    repository = SearchRepository(pool)
    chunk = DocumentChunk(
        chunk_id="tenant:doc:0",
        doc_id="doc",
        tenant_id="tenant",
        source_path="doc.md",
        section_heading="Policy",
        content="Return within 14 days.",
        content_hash="hash",
        metadata={"source": "test"},
    )

    await repository.insert_chunks([chunk], [[0.1, 0.2]])

    assert "ON CONFLICT (chunk_id) DO UPDATE" in cursor.query
    assert cursor.params[0][0] == "tenant:doc:0"
    assert isinstance(cursor.params[0][7], Jsonb)


class _MockCursor:
    def __init__(self) -> None:
        self.query = ""
        self.params: list[tuple[object, ...]] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return None

    async def executemany(self, query: str, params: list[tuple[object, ...]]) -> None:
        self.query = query
        self.params = params


class _MockPool:
    def __init__(self, cursor: _MockCursor) -> None:
        self._cursor = cursor

    def connection(self):
        return _MockConnection(self._cursor)


class _MockConnection:
    def __init__(self, cursor: _MockCursor) -> None:
        self._cursor = cursor

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return None

    def cursor(self):
        return self._cursor
