"""Strictly read-only, tenant-scoped, bounded investigator tools."""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from typing import Any
from uuid import UUID

from ai.investigator.safety import scan_for_injection
from ai.investigator.schemas import CaseInvestigationRecord
from ai.rag.citations import RagCitation, build_citations
from ai.rag.ingestion import load_prahari_policy_corpus
from ai.rag.reranking import rerank_retrieved_chunks
from ai.rag.retrieval import InMemoryHybridRagStore, RetrievalQuery, RetrievedChunk
from prahari.domain.investigator import EvidenceItem
from prahari.ports.investigator import EvidenceBundle

READ_ONLY_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "get_case_summary",
        "get_case_transactions",
        "get_case_evidence",
        "get_risk_evaluation",
        "get_payer_shap_reasons",
        "get_beneficiary_risk",
        "get_graph_neighbourhood",
        "get_fund_trace",
        "get_hold_history",
        "search_approved_policy_documents",
    }
)


class ToolPermissionError(PermissionError):
    """Raised if anything tries to register or invoke a non-allowlisted write tool."""


class TenantNotFoundError(LookupError):
    """Raised when case/entity is missing OR belongs to a different tenant (maps to HTTP 404)."""


def build_case_record_from_evidence_bundle(
    bundle: EvidenceBundle,
    *,
    summary: str | None = None,
    priority: str = "HIGH",
) -> CaseInvestigationRecord:
    """Convert Part 1 `EvidenceBundle` cleanly into a tool-accessible CaseInvestigationRecord."""
    txns: list[dict[str, Any]] = []
    risk_eval: dict[str, Any] = {}
    ben_risk: dict[str, Any] = {}
    holds: list[dict[str, Any]] = []
    traces: list[dict[str, Any]] = []
    notes_findings: list[str] = []

    for item in bundle.items:
        d = dict(item.data)
        d["evidence_id"] = item.evidence_id
        d["summary"] = item.summary
        if item.kind == "TXN":
            txns.append(d)
        elif item.kind == "DECISION":
            risk_eval = d
        elif item.kind in ("MULESCORE", "MULEFEAT"):
            ben_risk.update(d)
        elif item.kind in ("HOLD", "HOLDEVT"):
            holds.append(d)
        elif item.kind in ("TRACE", "TRACEREC"):
            traces.append(d)
        elif item.kind == "NOTE":
            notes_findings.append(item.summary)

    return CaseInvestigationRecord(
        tenant_id=bundle.tenant_id,
        case_id=bundle.case_id,
        case_number=bundle.case_number,
        summary=summary or f"Case {bundle.case_number} with {len(bundle.items)} evidence items.",
        priority=priority,
        evidence_items=list(bundle.items),
        transactions=txns,
        risk_evaluation=risk_eval,
        beneficiary_risk=ben_risk,
        fund_trace=traces,
        hold_history=holds,
    )


@lru_cache(maxsize=1)
def shared_policy_rag_store() -> InMemoryHybridRagStore:
    """Index the policy/SOP corpus once per process (P2 item 21).

    The store is read-only after indexing (search never mutates it), so every registry can
    share it instead of re-reading and re-embedding the whole corpus on each draft request.
    """
    store = InMemoryHybridRagStore()
    store.index_documents(load_prahari_policy_corpus())
    return store


class InvestigatorToolRegistry:
    """Allowlisted read-only tool dispatcher enforcing strict tenant scoping and result caps."""

    def __init__(
        self,
        *,
        rag_store: InMemoryHybridRagStore | None = None,
        max_rows: int = 25,
        max_calls: int = 10,
    ) -> None:
        self._cases: dict[tuple[UUID, UUID], CaseInvestigationRecord] = {}
        self._rag = rag_store or self._default_rag_store()
        self.max_rows = max_rows
        self.max_calls = max_calls

    @staticmethod
    def _default_rag_store() -> InMemoryHybridRagStore:
        return shared_policy_rag_store()

    def register_case(self, record: CaseInvestigationRecord) -> None:
        self._cases[(record.tenant_id, record.case_id)] = record

    def _get_case(self, tenant_id: UUID, case_id: UUID) -> CaseInvestigationRecord:
        rec = self._cases.get((tenant_id, case_id))
        if rec is None:
            # Never leak whether case_id exists under another tenant_id -> uniform 404 semantics
            msg = f"Case {case_id} not found"
            raise TenantNotFoundError(msg)
        return rec

    def invoke(
        self,
        tool_name: str,
        *,
        tenant_id: UUID,
        case_id: UUID,
        call_count: int = 0,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Dispatch a read-only tool call after verifying allowlist and step budget."""
        if tool_name not in READ_ONLY_TOOL_NAMES:
            msg = f"Tool {tool_name!r} is forbidden: investigator is strictly read-only"
            raise ToolPermissionError(msg)
        if call_count >= self.max_calls:
            msg = f"Investigator tool call limit reached ({self.max_calls})"
            raise RuntimeError(msg)

        if tool_name == "search_approved_policy_documents":
            query_text = str(kwargs.get("query_text", ""))
            exclude_drafts = bool(kwargs.get("exclude_drafts", False))
            top_k = min(int(kwargs.get("top_k", 4)), 10)
            raw = self._rag.search(
                RetrievalQuery(
                    query_text=query_text or "APP scam hold rules",
                    exclude_drafts=exclude_drafts,
                    approved_only=True,
                    tenant_scope="SHARED",
                    top_k=top_k,
                )
            )
            reranked: list[RetrievedChunk] = rerank_retrieved_chunks(query_text, raw, top_k=top_k)
            cits: list[RagCitation] = build_citations(reranked)
            return {
                "citations": cits,
                "chunks": reranked,
                "quarantined_count": len(raw) - len(reranked),
            }

        rec = self._get_case(tenant_id, case_id)
        if tool_name == "get_case_summary":
            return {
                "case_id": str(rec.case_id),
                "case_number": rec.case_number,
                "status": rec.status,
                "priority": rec.priority,
                "summary": rec.summary,
                "injections_flagged": scan_for_injection(rec.summary),
            }
        if tool_name == "get_case_evidence":
            items: list[EvidenceItem] = rec.evidence_items[: self.max_rows]
            flagged: list[str] = []
            for it in items:
                flagged.extend(scan_for_injection(it.summary))
            return {"items": items, "injections_flagged": sorted(set(flagged))}
        if tool_name == "get_case_transactions":
            return {"transactions": rec.transactions[: self.max_rows]}
        if tool_name == "get_risk_evaluation":
            return {"risk_evaluation": rec.risk_evaluation}
        if tool_name == "get_payer_shap_reasons":
            return {"payer_shap_reasons": rec.payer_shap_reasons[:10]}
        if tool_name == "get_beneficiary_risk":
            return {"beneficiary_risk": rec.beneficiary_risk}
        if tool_name == "get_graph_neighbourhood":
            return {"graph_neighbourhood": rec.graph_neighbourhood}
        if tool_name == "get_fund_trace":
            return {"fund_trace": rec.fund_trace[: self.max_rows]}
        if tool_name == "get_hold_history":
            return {"hold_history": rec.hold_history[: self.max_rows]}

        msg = f"Unhandled allowlisted tool {tool_name!r}"
        raise ToolPermissionError(msg)


def timestamp_now_iso() -> str:
    return datetime.now(UTC).isoformat()
