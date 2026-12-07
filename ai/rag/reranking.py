"""Authority-aware Reciprocal Rank Fusion & heading/phrase reranker for scoped RAG."""

from __future__ import annotations

import re

from ai.rag.ingestion import SourceClassification
from ai.rag.retrieval import RetrievedChunk

_AUTHORITY_PRIOR: dict[SourceClassification, float] = {
    "FINAL_OFFICIAL_REGULATION": 0.08,
    "OFFICIAL_GUIDANCE": 0.06,
    "INTERNAL_POLICY": 0.04,
    "DRAFT_REGULATION": 0.02,
    "CONSULTATION_DOCUMENT": 0.01,
    "RESEARCH_PUBLICATION": 0.0,
    "OTHER_REFERENCE": 0.0,
}


def rerank_retrieved_chunks(
    query_text: str,
    candidates: list[RetrievedChunk],
    *,
    top_k: int = 5,
    quarantine_suspicious: bool = True,
) -> list[RetrievedChunk]:
    """Rerank retrieved chunks combining RRF, section/title match, and authority preference."""
    if not candidates:
        return []

    filtered = (
        [c for c in candidates if not c.suspicious_instruction_detected]
        if quarantine_suspicious
        else list(candidates)
    )
    if not filtered:
        return []

    dense_rank = {
        c.chunk.chunk_id: rank + 1
        for rank, c in enumerate(sorted(filtered, key=lambda x: x.dense_score, reverse=True))
    }
    lex_rank = {
        c.chunk.chunk_id: rank + 1
        for rank, c in enumerate(sorted(filtered, key=lambda x: x.lexical_score, reverse=True))
    }

    q_terms = {t for t in re.findall(r"[a-z0-9_]+", query_text.lower()) if len(t) >= 3}

    scored: list[tuple[float, RetrievedChunk]] = []
    for cand in filtered:
        cid = cand.chunk.chunk_id
        rrf = 1.0 / (20.0 + dense_rank[cid]) + 1.0 / (20.0 + lex_rank[cid])
        sec_text = f"{cand.chunk.title} {cand.chunk.section_path}".lower()
        sec_hits = sum(1 for t in q_terms if t in sec_text)
        sec_bonus = 0.02 * min(sec_hits, 4)
        auth_bonus = _AUTHORITY_PRIOR.get(cand.chunk.source_classification, 0.0)
        final = round(cand.hybrid_score + rrf + sec_bonus + auth_bonus, 6)
        scored.append((final, cand.model_copy(update={"hybrid_score": min(1.0, final)})))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [pair[1] for pair in scored[:top_k]]
