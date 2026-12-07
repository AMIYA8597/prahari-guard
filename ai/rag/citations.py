"""RAG citation builder and integrity validator preserving draft/internal authority labels."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from ai.rag.ingestion import SourceClassification
from ai.rag.retrieval import RetrievedChunk


class RagCitation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    doc_id: str
    title: str
    section_path: str
    source_classification: SourceClassification
    is_draft: bool
    is_binding: bool
    authority_warning: str
    score: float
    excerpt: str


def build_citations(results: list[RetrievedChunk], *, max_excerpt_chars: int = 240) -> list[RagCitation]:
    """Build verifiable RagCitation objects directly from retrieved chunks."""
    citations: list[RagCitation] = []
    for item in results:
        ch = item.chunk
        # Strip leading authority header if duplicated in raw excerpt, keeping authority_warning explicit
        lines = ch.content.splitlines()
        body_text = "\n".join(lines[3:]).strip() if len(lines) >= 4 else ch.content
        excerpt = body_text[:max_excerpt_chars].strip()
        if len(body_text) > max_excerpt_chars:
            excerpt = f"{excerpt}..."
        citations.append(
            RagCitation(
                chunk_id=ch.chunk_id,
                doc_id=ch.doc_id,
                title=ch.title,
                section_path=ch.section_path,
                source_classification=ch.source_classification,
                is_draft=ch.is_draft,
                is_binding=ch.is_binding,
                authority_warning=ch.authority_warning,
                score=float(item.hybrid_score),
                excerpt=excerpt,
            )
        )
    return citations


def validate_rag_citations(
    citations: list[RagCitation],
    retrieved: list[RetrievedChunk],
) -> list[str]:
    """Ensure every citation maps to an actually retrieved chunk and preserves non-binding labels."""
    by_id = {r.chunk.chunk_id: r.chunk for r in retrieved}
    errors: list[str] = []
    for cit in citations:
        src = by_id.get(cit.chunk_id)
        if src is None:
            errors.append(f"Hallucinated or unretrieved chunk citation: {cit.chunk_id!r}")
            continue
        if cit.doc_id != src.doc_id or cit.source_classification != src.source_classification:
            errors.append(f"Metadata mismatch on citation {cit.chunk_id!r}")
        if src.is_draft and ("DRAFT" not in cit.authority_warning or cit.is_binding):
            errors.append(f"Draft warning missing or falsely marked binding on {cit.chunk_id!r}")
        if cit.source_classification == "INTERNAL_POLICY" and cit.is_binding:
            errors.append(f"Internal policy falsely marked statutory binding on {cit.chunk_id!r}")
    return errors
