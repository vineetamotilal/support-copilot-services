import math

import pytest

from support_copilot_service.repositories.search_repo import (
    format_pgvector,
    fuse_rrf,
)


def test_rrf_shared_first_rank_beats_single_list_first_rank() -> None:
    results = fuse_rrf(
        [("shared", 0.1, 1), ("vector-only", 0.2, 2)],
        [("shared", 1), ("lexical-only", 2)],
    )

    assert [result.chunk_id for result in results] == [
        "shared",
        "vector-only",
        "lexical-only",
    ]
    assert results[0].rrf_score == pytest.approx(2.0 / 61.0)


def test_rrf_keeps_vector_only_and_lexical_only_chunks() -> None:
    results = fuse_rrf(
        [("vector-only", 0.2, 1)],
        [("lexical-only", 1)],
    )

    assert {result.chunk_id for result in results} == {
        "vector-only",
        "lexical-only",
    }
    assert next(
        result for result in results if result.chunk_id == "vector-only"
    ).match_source == "vector"
    assert next(
        result for result in results if result.chunk_id == "lexical-only"
    ).match_source == "lexical"


def test_rrf_k60_uses_exact_expected_float() -> None:
    results = fuse_rrf([("chunk", 0.1, 1)], [], rrf_k=60)

    assert results[0].rrf_score == 1.0 / 61.0


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_format_pgvector_rejects_non_finite_values(value: float) -> None:
    with pytest.raises(ValueError, match="finite"):
        format_pgvector([value])
