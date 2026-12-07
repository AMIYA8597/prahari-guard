"""Scoped regulatory & policy RAG package for PRAHARI."""

from ai.rag.chunking import RagChunk, chunk_document
from ai.rag.citations import RagCitation, build_citations, validate_rag_citations
from ai.rag.embeddings import (
    DeterministicHashedHybridEmbedder,
    TextEmbedder,
    pgvector_schema_ddl,
)
from ai.rag.evaluation import (
    DEFAULT_RAG_EVAL_CASES,
    RagEvalCase,
    RagEvalResult,
    evaluate_rag_pipeline,
)
from ai.rag.ingestion import (
    RagDocument,
    SourceClassification,
    authority_metadata,
    build_rag_document,
    load_prahari_policy_corpus,
)
from ai.rag.reranking import rerank_retrieved_chunks
from ai.rag.retrieval import InMemoryHybridRagStore, RetrievalQuery, RetrievedChunk

__all__ = [
    "DEFAULT_RAG_EVAL_CASES",
    "DeterministicHashedHybridEmbedder",
    "InMemoryHybridRagStore",
    "RagChunk",
    "RagCitation",
    "RagDocument",
    "RagEvalCase",
    "RagEvalResult",
    "RetrievalQuery",
    "RetrievedChunk",
    "SourceClassification",
    "TextEmbedder",
    "authority_metadata",
    "build_citations",
    "build_rag_document",
    "chunk_document",
    "evaluate_rag_pipeline",
    "load_prahari_policy_corpus",
    "pgvector_schema_ddl",
    "rerank_retrieved_chunks",
    "validate_rag_citations",
]
