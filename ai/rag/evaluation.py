"""Quantitative RAG retrieval evaluation (Hit@k, MRR, filter isolation, draft labeling)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ai.rag.citations import build_citations, validate_rag_citations
from ai.rag.reranking import rerank_retrieved_chunks
from ai.rag.retrieval import InMemoryHybridRagStore, RetrievalQuery


class RagEvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str
    query: RetrievalQuery
    expected_doc_ids: list[str] = Field(default_factory=list)
    forbidden_doc_ids: list[str] = Field(default_factory=list)
    expect_draft_warning: bool = False


class RagEvalResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_cases: int
    hit_at_k: float
    mrr: float
    filter_compliance_rate: float | None
    citation_validity_rate: float
    per_case: list[dict[str, object]]


DEFAULT_RAG_EVAL_CASES: tuple[RagEvalCase, ...] = (
    RagEvalCase(
        case_id="rag_01_hold_day_counting",
        query=RetrievalQuery(
            query_text="CALENDAR_DAYS_IST day 31 auto release missed decision policy",
            top_k=3,
        ),
        expected_doc_ids=["prahari-sop-interpretation-register", "rbi-kyc-amend-draft-2026-09-11"],
    ),
    RagEvalCase(
        case_id="rag_02_draft_rbi_sla",
        query=RetrievalQuery(
            query_text="RBI draft KYC digital customer notice SLA minutes account level second approver",
            top_k=3,
        ),
        expected_doc_ids=["rbi-kyc-amend-draft-2026-09-11"],
        expect_draft_warning=True,
    ),
    RagEvalCase(
        case_id="rag_03_exclude_drafts_filter",
        query=RetrievalQuery(
            query_text="hold continuation window explanation days",
            exclude_drafts=True,
            top_k=4,
        ),
        expected_doc_ids=["prahari-sop-interpretation-register"],
        forbidden_doc_ids=["rbi-kyc-amend-draft-2026-09-11", "rbi-internal-app-consultation-notes"],
    ),
    RagEvalCase(
        case_id="rag_04_policy_dsl_trusted_person",
        query=RetrievalQuery(
            query_text="TRUSTED_CONFIRM app lag delay seconds R004 R005",
            institution="PRAHARI_INTERNAL",
            top_k=3,
        ),
        expected_doc_ids=["prahari-policy-default-v1"],
        forbidden_doc_ids=["pmla-fiu-str-playbook"],
    ),
    RagEvalCase(
        case_id="rag_05_str_human_review_boundary",
        query=RetrievalQuery(
            query_text="requires_human_review STR_DRAFT AI investigator freeze boundary",
            institution="PRAHARI_COMPLIANCE",
            top_k=3,
        ),
        expected_doc_ids=["pmla-fiu-str-playbook"],
    ),
)


def evaluate_rag_pipeline(
    store: InMemoryHybridRagStore,
    cases: tuple[RagEvalCase, ...] | list[RagEvalCase] = DEFAULT_RAG_EVAL_CASES,
) -> RagEvalResult:
    """Measure Hit@k, MRR, strict metadata isolation, and citation/warning integrity."""
    hits = 0
    rr_sum = 0.0
    filter_ok = 0
    filter_cases = 0
    citation_ok = 0
    indexed = store.chunks_by_id()
    details: list[dict[str, object]] = []

    for case in cases:
        raw = store.search(case.query)
        reranked = rerank_retrieved_chunks(case.query.query_text, raw, top_k=case.query.top_k)
        cits = build_citations(reranked)
        # Checked against the store's indexed chunks, not the list the citations were built from,
        # so a citation whose id or metadata drifted from its source is actually caught.
        cit_errs = validate_rag_citations(cits, [r for r in raw if r.chunk.chunk_id in indexed])
        cit_errs += [
            f"Citation {c.chunk_id!r} does not match its indexed source chunk"
            for c in cits
            if (src := indexed.get(c.chunk_id)) is None
            or (c.is_draft, c.is_binding, c.authority_warning)
            != (src.is_draft, src.is_binding, src.authority_warning)
        ]

        retrieved_docs = [r.chunk.doc_id for r in reranked]
        hit = any(doc in retrieved_docs for doc in case.expected_doc_ids) if case.expected_doc_ids else True
        if hit:
            hits += 1

        rr = 0.0
        for rank_idx, doc_id in enumerate(retrieved_docs, start=1):
            if doc_id in case.expected_doc_ids:
                rr = 1.0 / rank_idx
                break
        rr_sum += rr

        leaked = [d for d in retrieved_docs if d in case.forbidden_doc_ids]
        if case.forbidden_doc_ids:  # only cases that declare forbidden docs measure filtering
            filter_cases += 1
            if not leaked:
                filter_ok += 1

        draft_warn_ok = True
        if case.expect_draft_warning:
            draft_warn_ok = any(c.is_draft and "DRAFT" in c.authority_warning for c in cits)

        if not cit_errs and draft_warn_ok:
            citation_ok += 1

        details.append(
            {
                "case_id": case.case_id,
                "hit": hit,
                "reciprocal_rank": round(rr, 4),
                "retrieved_docs": retrieved_docs,
                "leaked_docs": leaked,
                "citation_errors": cit_errs,
                "draft_warning_ok": draft_warn_ok,
            }
        )

    n = max(len(cases), 1)
    return RagEvalResult(
        total_cases=len(cases),
        hit_at_k=round(hits / n, 4),
        mrr=round(rr_sum / n, 4),
        filter_compliance_rate=round(filter_ok / filter_cases, 4) if filter_cases else None,
        citation_validity_rate=round(citation_ok / n, 4),
        per_case=details,
    )
