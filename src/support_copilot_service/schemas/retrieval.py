from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class DocumentChunk(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_id: str
    doc_id: str
    tenant_id: str
    source_path: str
    section_heading: str
    content: str
    content_hash: str
    metadata: dict[str, Any]


class SearchResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    chunk_id: str
    doc_id: str
    tenant_id: str
    source_path: str
    section_heading: str
    content: str
    cosine_distance: float | None
    vector_rank: int | None
    lexical_rank: int | None
    rrf_score: float
    match_source: Literal["vector", "lexical", "both"]
