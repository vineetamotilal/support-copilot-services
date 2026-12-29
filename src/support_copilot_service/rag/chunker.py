import hashlib
import re

from ..schemas.retrieval import DocumentChunk

_HEADING_PATTERN = re.compile(r"^\s*(#{1,3})\s+(.+?)\s*$")
_IDENTIFIER_PATTERN = re.compile(
    r"\b(?=[A-Za-z0-9]*[A-Z])(?=[A-Za-z0-9.-]*[0-9])"
    r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+(?:\.[A-Z0-9]+)*\b"
)


def chunk_markdown(
    text: str,
    *,
    doc_id: str,
    tenant_id: str,
    source_path: str,
    max_chars: int = 800,
    overlap_chars: int = 120,
) -> list[DocumentChunk]:
    if max_chars <= 0:
        raise ValueError("max_chars must be greater than zero")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be non-negative and smaller than max_chars")

    sections = _split_sections(text)
    chunks: list[DocumentChunk] = []
    chunk_index = 0

    for heading, section_text in sections:
        pieces = _split_text(section_text, max_chars=max_chars, overlap_chars=overlap_chars)
        for content in pieces:
            content = content.strip()
            if not content:
                continue
            content_hash = hashlib.sha256(
                f"{heading}\n{content}".encode()
            ).hexdigest()
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{tenant_id}:{doc_id}:{chunk_index}",
                    doc_id=doc_id,
                    tenant_id=tenant_id,
                    source_path=source_path,
                    section_heading=heading,
                    content=content,
                    content_hash=content_hash,
                    metadata={},
                )
            )
            chunk_index += 1

    return chunks


def embedding_text(chunk: DocumentChunk) -> str:
    if chunk.section_heading:
        return f"{chunk.section_heading}\n\n{chunk.content}"
    return chunk.content


def extract_identifiers(query: str) -> list[str]:
    matches = _IDENTIFIER_PATTERN.findall(query)
    return list(dict.fromkeys(matches))


def _split_sections(text: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    heading = ""
    section_lines: list[str] = []

    for line in text.splitlines():
        match = _HEADING_PATTERN.match(line)
        if match:
            if section_lines:
                sections.append((heading, "\n".join(section_lines)))
            heading = match.group(2).strip()
            section_lines = []
        else:
            section_lines.append(line)

    if section_lines or not sections:
        sections.append((heading, "\n".join(section_lines)))
    return sections


def _split_text(
    text: str, *, max_chars: int, overlap_chars: int
) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    for separator in ("\n\n", "\n", " "):
        pieces = text.split(separator)
        if len(pieces) > 1:
            return _merge_pieces(
                pieces,
                separator=separator,
                max_chars=max_chars,
                overlap_chars=overlap_chars,
            )

    return _split_with_overlap(text, max_chars=max_chars, overlap_chars=overlap_chars)


def _merge_pieces(
    pieces: list[str],
    *,
    separator: str,
    max_chars: int,
    overlap_chars: int,
) -> list[str]:
    merged: list[str] = []
    current = ""

    for piece in pieces:
        candidate = f"{current}{separator}{piece}" if current else piece
        if len(candidate) <= max_chars:
            current = candidate
            continue

        if current:
            merged.extend(
                _split_text(
                    current,
                    max_chars=max_chars,
                    overlap_chars=overlap_chars,
                )
            )
            current = ""

        if len(piece) > max_chars:
            merged.extend(
                _split_text(
                    piece,
                    max_chars=max_chars,
                    overlap_chars=overlap_chars,
                )
            )
        else:
            current = piece

    if current:
        merged.extend(
            _split_text(
                current,
                max_chars=max_chars,
                overlap_chars=overlap_chars,
            )
        )

    return _apply_overlap(merged, overlap_chars=overlap_chars, max_chars=max_chars)


def _apply_overlap(
    chunks: list[str], *, overlap_chars: int, max_chars: int
) -> list[str]:
    if overlap_chars == 0 or len(chunks) < 2:
        return chunks

    overlapped: list[str] = []
    for index, chunk in enumerate(chunks):
        if index == 0:
            overlapped.append(chunk)
            continue
        overlap = overlapped[-1][-overlap_chars:]
        prefix = f"{overlap} "
        available = max(0, max_chars - len(prefix))
        overlapped.append(f"{prefix}{chunk[:available]}".strip())
    return overlapped


def _split_with_overlap(
    text: str, *, max_chars: int, overlap_chars: int
) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = end - overlap_chars
    return chunks
