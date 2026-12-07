"""Structure-aware chunking preserving markdown headings, tables, and YAML rule boundaries."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from ai.rag.ingestion import RagDocument, SourceClassification, authority_metadata
from ai.reproducibility import sha256_bytes

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.*)$")


class RagChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk_id: str
    doc_id: str
    title: str
    section_path: str
    chunk_index: int = Field(ge=0)
    content: str
    source_classification: SourceClassification
    institution: str
    document_status: str
    is_draft: bool
    is_binding: bool
    authority_warning: str
    approved_for_rag: bool
    tenant_scope: str
    token_estimate: int = Field(ge=1)
    sha256: str


def _estimate_tokens(text: str) -> int:
    return max(1, len(text.split()))


def chunk_document(
    doc: RagDocument,
    *,
    max_chars: int = 900,
    min_chars: int = 120,
) -> list[RagChunk]:
    """Split markdown/YAML text cleanly along heading and paragraph/table boundaries."""
    is_draft, is_binding, warning = authority_metadata(doc.source_classification)
    lines = doc.raw_text.splitlines()

    sections: list[tuple[str, list[str]]] = []
    heading_stack: list[str] = [doc.title]
    cur_lines: list[str] = []

    for line in lines:
        m = _HEADING_RE.match(line.strip())
        if m:
            if cur_lines and any(ln.strip() for ln in cur_lines):
                sections.append((" > ".join(heading_stack), cur_lines))
                cur_lines = []
            level = len(m.group(1))
            heading_txt = m.group(2).strip()
            heading_stack = [doc.title, *heading_stack[1:level], heading_txt]
        else:
            cur_lines.append(line)

    if cur_lines and any(ln.strip() for ln in cur_lines):
        sections.append((" > ".join(heading_stack), cur_lines))

    if not sections:
        sections = [(doc.title, [doc.raw_text])]

    chunks: list[RagChunk] = []
    idx = 0
    for sec_path, sec_lines in sections:
        buffer: list[str] = []
        buf_len = 0
        for line in sec_lines:
            line_len = len(line) + 1
            is_table_row = line.lstrip().startswith("|")
            # Avoid splitting small paragraphs or inside contiguous short blocks
            if buffer and buf_len + line_len > max_chars and (not is_table_row or buf_len > max_chars):
                body = "\n".join(buffer).strip()
                if body:
                    chunks.append(
                        _make_chunk(
                            doc=doc,
                            section_path=sec_path,
                            chunk_index=idx,
                            content=f"{warning}\nSection: {sec_path}\n\n{body}",
                            is_draft=is_draft,
                            is_binding=is_binding,
                            warning=warning,
                        )
                    )
                    idx += 1
                    buffer = []
                    buf_len = 0
            buffer.append(line)
            buf_len += line_len

        tail = "\n".join(buffer).strip()
        if tail:
            if chunks and len(tail) < min_chars and chunks[-1].section_path == sec_path:
                prev = chunks[-1]
                merged = f"{prev.content}\n{tail}"
                chunks[-1] = prev.model_copy(
                    update={
                        "content": merged,
                        "token_estimate": _estimate_tokens(merged),
                        "sha256": sha256_bytes(merged.encode("utf-8")),
                    }
                )
            else:
                chunks.append(
                    _make_chunk(
                        doc=doc,
                        section_path=sec_path,
                        chunk_index=idx,
                        content=f"{warning}\nSection: {sec_path}\n\n{tail}",
                        is_draft=is_draft,
                        is_binding=is_binding,
                        warning=warning,
                    )
                )
                idx += 1

    return chunks


def _make_chunk(
    *,
    doc: RagDocument,
    section_path: str,
    chunk_index: int,
    content: str,
    is_draft: bool,
    is_binding: bool,
    warning: str,
) -> RagChunk:
    return RagChunk(
        chunk_id=f"{doc.doc_id}#c{chunk_index:03d}",
        doc_id=doc.doc_id,
        title=doc.title,
        section_path=section_path,
        chunk_index=chunk_index,
        content=content,
        source_classification=doc.source_classification,
        institution=doc.institution,
        document_status=doc.document_status,
        is_draft=is_draft,
        is_binding=is_binding,
        authority_warning=warning,
        approved_for_rag=doc.approved_for_rag,
        tenant_scope=doc.tenant_scope,
        token_estimate=_estimate_tokens(content),
        sha256=sha256_bytes(content.encode("utf-8")),
    )
