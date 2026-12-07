"""Replaceable deterministic CPU embeddings and pgvector schema specification."""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

import numpy as np

_TOKEN_RE = re.compile(r"[a-z0-9_]+")


class TextEmbedder(Protocol):
    dimension: int

    def embed_texts(self, texts: list[str]) -> np.ndarray: ...


class DeterministicHashedHybridEmbedder:
    """Deterministic sublinear hashed n-gram + token dense embedder (zero external APIs required)."""

    def __init__(self, *, dimension: int = 256) -> None:
        self.dimension = dimension

    def _tokenize(self, text: str) -> list[str]:
        tokens = _TOKEN_RE.findall(text.lower())
        bigrams = [f"{tokens[i]}_{tokens[i + 1]}" for i in range(max(0, len(tokens) - 1))]
        # Add character 4-grams for morphological / multilingual substring resilience
        chars = [t[i : i + 4] for t in tokens if len(t) >= 4 for i in range(len(t) - 3)]
        return tokens + bigrams + chars

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)

        mat = np.zeros((len(texts), self.dimension), dtype=np.float32)
        for row_idx, text in enumerate(texts):
            counts: dict[str, int] = {}
            for feat in self._tokenize(text):
                counts[feat] = counts.get(feat, 0) + 1
            for feat, cnt in counts.items():
                digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
                val = int.from_bytes(digest, "little", signed=False)
                bucket = val % self.dimension
                sign = 1.0 if ((val >> 8) & 1) == 0 else -1.0
                weight = 1.0 + float(np.log1p(cnt))
                mat[row_idx, bucket] += sign * weight
            norm = float(np.linalg.norm(mat[row_idx]))
            if norm > 0.0:
                mat[row_idx] /= norm
        return mat


def pgvector_schema_ddl(*, dimension: int = 256, table_name: str = "rag_chunks") -> str:
    """Return reference PostgreSQL + pgvector DDL aligned with Part 1 multi-tenant RAG metadata."""
    return (
        f"CREATE TABLE IF NOT EXISTS {table_name} (\n"
        "  chunk_id TEXT PRIMARY KEY,\n"
        "  doc_id TEXT NOT NULL,\n"
        "  institution TEXT NOT NULL,\n"
        "  source_classification TEXT NOT NULL,\n"
        "  document_status TEXT NOT NULL,\n"
        "  is_draft BOOLEAN NOT NULL,\n"
        "  is_binding BOOLEAN NOT NULL,\n"
        "  approved_for_rag BOOLEAN NOT NULL DEFAULT TRUE,\n"
        "  tenant_scope TEXT NOT NULL DEFAULT 'SHARED',\n"
        "  section_path TEXT NOT NULL,\n"
        "  content TEXT NOT NULL,\n"
        "  sha256 TEXT NOT NULL,\n"
        f"  embedding VECTOR({dimension}) NOT NULL\n"
        ");\n"
    )
