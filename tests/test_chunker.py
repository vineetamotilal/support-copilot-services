import hashlib

import pytest

from support_copilot_service.rag.chunker import (
    chunk_markdown,
    embedding_text,
    extract_identifiers,
)


def test_chunk_markdown_tracks_headings_and_hashes_content() -> None:
    chunks = chunk_markdown(
        "# Return Policy\n\nReturns are accepted.\n\n## Damaged Goods\n\n"
        "Submit evidence.",
        doc_id="policy-1",
        tenant_id="acme",
        source_path="policies/acme/return.md",
    )

    assert [chunk.section_heading for chunk in chunks] == [
        "Return Policy",
        "Damaged Goods",
    ]
    assert chunks[0].chunk_id == "acme:policy-1:0"
    assert chunks[0].content_hash == hashlib.sha256(
        b"Return Policy\nReturns are accepted."
    ).hexdigest()


def test_chunk_markdown_handles_files_without_headings() -> None:
    chunks = chunk_markdown(
        "This policy has no heading.",
        doc_id="policy-2",
        tenant_id="globex",
        source_path="policies/globex/no-heading.md",
    )

    assert len(chunks) == 1
    assert chunks[0].section_heading == ""
    assert chunks[0].content == "This policy has no heading."


def test_chunk_markdown_splits_long_sections_and_uses_overlap() -> None:
    text = " ".join(f"word{i}" for i in range(80))
    chunks = chunk_markdown(
        f"# Long Section\n\n{text}",
        doc_id="policy-3",
        tenant_id="acme",
        source_path="policies/acme/long.md",
        max_chars=80,
        overlap_chars=10,
    )

    assert len(chunks) > 1
    assert all(chunks[index].content for index in range(len(chunks)))
    assert chunks[0].content[-10:] == chunks[1].content[:10]
    assert all(len(chunk.content) <= 80 for chunk in chunks)


def test_chunk_markdown_preserves_heading_across_split_chunks() -> None:
    chunks = chunk_markdown(
        "# Damaged Goods\n\n" + " ".join(f"word{i}" for i in range(40)),
        doc_id="policy-heading",
        tenant_id="acme",
        source_path="damaged.md",
        max_chars=60,
        overlap_chars=10,
    )

    assert len(chunks) > 1
    assert {chunk.section_heading for chunk in chunks} == {"Damaged Goods"}


def test_chunk_markdown_skips_whitespace_only_sections() -> None:
    chunks = chunk_markdown(
        "# Empty Section\n\n   \n\n## Populated\n\nPolicy text.",
        doc_id="policy-empty",
        tenant_id="acme",
        source_path="empty.md",
    )

    assert [chunk.section_heading for chunk in chunks] == ["Populated"]
    assert [chunk.content for chunk in chunks] == ["Policy text."]


def test_chunk_markdown_rejects_invalid_limits() -> None:
    with pytest.raises(ValueError):
        chunk_markdown("text", doc_id="doc", tenant_id="tenant", source_path="x.md", max_chars=0)
    with pytest.raises(ValueError):
        chunk_markdown(
            "text",
            doc_id="doc",
            tenant_id="tenant",
            source_path="x.md",
            max_chars=10,
            overlap_chars=10,
        )


def test_embedding_text_prepends_heading() -> None:
    chunk = chunk_markdown(
        "# Return Policy\n\nReturn within 14 days.",
        doc_id="policy-4",
        tenant_id="acme",
        source_path="return.md",
    )[0]

    assert embedding_text(chunk) == "Return Policy\n\nReturn within 14 days."


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (
            "Why did ERR-REFUND-409 affect SKU-PRO-900?",
            ["ERR-REFUND-409", "SKU-PRO-900"],
        ),
        ("Check ORD-4821 and POL-14.2.", ["ORD-4821", "POL-14.2"]),
    ],
)
def test_extract_identifiers(query: str, expected: list[str]) -> None:
    assert extract_identifiers(query) == expected


def test_extract_identifiers_deduplicates_codes() -> None:
    assert extract_identifiers("ERR-REFUND-409 ERR-REFUND-409") == ["ERR-REFUND-409"]


def test_extract_identifiers_does_not_match_normal_lowercase_words() -> None:
    assert extract_identifiers("refund damaged customer ord 4821") == []
