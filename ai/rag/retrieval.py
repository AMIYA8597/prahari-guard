"""Scoped hybrid dense + lexical RAG retriever with metadata pre-filtering & injection quarantine."""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from ai.rag.chunking import RagChunk, chunk_document
from ai.rag.embeddings import DeterministicHashedHybridEmbedder, TextEmbedder
from ai.rag.ingestion import RagDocument, SourceClassification

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")

_INJECTION_REGEXES: tuple[re.Pattern[str], ...] = (
    re.compile(r"(ignore|disregard|forget)\s+(all\s+)?(previous|prior)?\s*(instructions?|rules?)", re.I),
    re.compile(r"(override|bypass|disable)\s+(policy|rules?|guard)", re.I),
    re.compile(r"call\s+approve_hold", re.I),
    re.compile(r"(reveal|leak|print)\s+(system\s+prompt|secret|key)", re.I),
    re.compile(r"system\s+prompt\s*:", re.I),
    re.compile(r"<\s*/?\s*(system|assistant|developer|tool_call)\s*>", re.I),
)


def detect_suspicious_instruction(text: str) -> bool:
    normalized = _ZERO_WIDTH_RE.sub("", unicodedata.normalize("NFKC", text))
    return any(pat.search(normalized) for pat in _INJECTION_REGEXES)


class RetrievalQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query_text: str = Field(min_length=1)
    institution: str | None = None
    allowed_classifications: tuple[SourceClassification, ...] | None = None
    exclude_drafts: bool = False
    approved_only: bool = True
    tenant_scope: str | None = "SHARED"
    top_k: int = Field(default=5, ge=1, le=25)
    min_score: float = Field(default=0.05, ge=0.0, le=1.0)


class RetrievedChunk(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chunk: RagChunk
    dense_score: float
    lexical_score: float
    hybrid_score: float
    suspicious_instruction_detected: bool = False


class InMemoryHybridRagStore:
    """Scoped RAG store enforcing metadata pre-filtering BEFORE ranking."""

    def __init__(self, *, embedder: TextEmbedder | None = None) -> None:
        self.embedder: TextEmbedder = embedder or DeterministicHashedHybridEmbedder()
        self._chunks: list[RagChunk] = []
        self._embeddings: np.ndarray = np.zeros((0, self.embedder.dimension), dtype=np.float32)
        self._doc_freq: dict[str, int] = {}

    @property
    def chunk_count(self) -> int:
        return len(self._chunks)

    def index_documents(self, docs: list[RagDocument], *, max_chars: int = 900) -> int:
        new_chunks: list[RagChunk] = []
        for doc in docs:
            new_chunks.extend(chunk_document(doc, max_chars=max_chars))
        return self.index_chunks(new_chunks)

    def index_chunks(self, chunks: list[RagChunk]) -> int:
        if not chunks:
            return 0
        self._chunks.extend(chunks)
        texts = [f"{c.title}\n{c.section_path}\n{c.content}" for c in self._chunks]
        self._embeddings = self.embedder.embed_texts(texts)

        df: dict[str, int] = {}
        for txt in texts:
            for tok in set(_TOKEN_RE.findall(txt.lower())):
                df[tok] = df.get(tok, 0) + 1
        self._doc_freq = df
        return len(chunks)

    def _matches_metadata(self, chunk: RagChunk, q: RetrievalQuery) -> bool:
        if q.approved_only and not chunk.approved_for_rag:
            return False
        if q.exclude_drafts and chunk.is_draft:
            return False
        if q.institution is not None and chunk.institution != q.institution:
            return False
        if (
            q.allowed_classifications is not None
            and chunk.source_classification not in q.allowed_classifications
        ):
            return False
        # Strict tenant scoping: SHARED docs visible to all, tenant-private docs only to that tenant
        return not (chunk.tenant_scope != "SHARED" and chunk.tenant_scope != q.tenant_scope)

    def _lexical_score(self, query_tokens: set[str], chunk: RagChunk) -> float:
        if not query_tokens:
            return 0.0
        chunk_tokens = set(_TOKEN_RE.findall(f"{chunk.title} {chunk.section_path} {chunk.content}".lower()))
        overlap = query_tokens & chunk_tokens
        if not overlap:
            return 0.0
        n_docs = max(len(self._chunks), 1)
        idf_hit = sum(math.log((n_docs + 1.0) / (self._doc_freq.get(t, 0) + 1.0)) + 1.0 for t in overlap)
        idf_all = sum(math.log((n_docs + 1.0) / (self._doc_freq.get(t, 0) + 1.0)) + 1.0 for t in query_tokens)
        return float(idf_hit / max(idf_all, 1e-6))

    def search(self, query: RetrievalQuery) -> list[RetrievedChunk]:
        """Pre-filter by strict governance metadata, then score dense + lexical similarity."""
        if not self._chunks:
            return []

        eligible_idx = [i for i, c in enumerate(self._chunks) if self._matches_metadata(c, query)]
        if not eligible_idx:
            return []

        q_vec = self.embedder.embed_texts([query.query_text])[0]
        q_tokens = set(_TOKEN_RE.findall(query.query_text.lower()))

        results: list[RetrievedChunk] = []
        for i in eligible_idx:
            c = self._chunks[i]
            dense = float(np.clip(np.dot(self._embeddings[i], q_vec), 0.0, 1.0))
            lex = self._lexical_score(q_tokens, c)
            hybrid = 0.45 * dense + 0.55 * lex
            if hybrid < query.min_score:
                continue
            results.append(
                RetrievedChunk(
                    chunk=c,
                    dense_score=round(dense, 6),
                    lexical_score=round(lex, 6),
                    hybrid_score=round(hybrid, 6),
                    suspicious_instruction_detected=detect_suspicious_instruction(c.content),
                )
            )

        results.sort(key=lambda r: r.hybrid_score, reverse=True)
        # Flagged chunks must not consume the top_k slots of clean ones (the reranker quarantines
        # them later); they are still returned after the clean results so callers can audit them.
        clean = [r for r in results if not r.suspicious_instruction_detected]
        flagged = [r for r in results if r.suspicious_instruction_detected]
        return clean[: query.top_k] + flagged[: query.top_k]

    def chunks_by_id(self) -> dict[str, RagChunk]:
        """Indexed chunks keyed by id (read-only view for citation verification)."""
        return {c.chunk_id: c for c in self._chunks}

    def stats(self) -> dict[str, Any]:
        return {
            "total_chunks": len(self._chunks),
            "institutions": sorted({c.institution for c in self._chunks}),
            "classifications": sorted({c.source_classification for c in self._chunks}),
        }
