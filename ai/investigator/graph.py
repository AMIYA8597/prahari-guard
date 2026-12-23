"""Compiled LangGraph StateGraph workflow and Part 1 InvestigationProvider integration."""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ai.investigator.llm import DeterministicGroundedLLMProvider, LLMProvider
from ai.investigator.safety import (
    scan_for_injection,
    scan_for_unauthorized_action_request,
    wrap_untrusted_text,
)
from ai.investigator.schemas import (
    ConflictingSignal,
    EvidenceGap,
    InvestigationDraftOutput,
    InvestigationRequest,
    StructuredClaim,
)
from ai.investigator.tools import InvestigatorToolRegistry, TenantNotFoundError
from ai.investigator.validation import validate_investigation_draft
from ai.rag.citations import RagCitation
from prahari.domain.investigator import EvidenceItem

# Every read-only lookup the graph performs, in order (used to report budget-skipped calls).
PLANNED_TOOL_CALLS: tuple[str, ...] = (
    "get_case_summary",
    "get_case_evidence",
    "get_case_transactions",
    "get_risk_evaluation",
    "get_payer_shap_reasons",
    "get_beneficiary_risk",
    "get_graph_neighbourhood",
    "get_fund_trace",
    "get_hold_history",
    "search_approved_policy_documents",
)


class InvestigatorGraphState(TypedDict, total=False):
    request: InvestigationRequest
    call_count: int
    tool_calls_executed: list[str]
    injection_attempts: list[str]
    blocked_actions: list[str]
    case_number: str
    case_summary: str
    evidence_items: list[EvidenceItem]
    transactions: list[dict[str, Any]]
    risk_evaluation: dict[str, Any]
    payer_shap_reasons: list[dict[str, Any]]
    beneficiary_risk: dict[str, Any]
    graph_neighbourhood: dict[str, Any]
    fund_trace: list[dict[str, Any]]
    hold_history: list[dict[str, Any]]
    policy_citations: list[RagCitation]
    conflicts: list[ConflictingSignal]
    gaps: list[EvidenceGap]
    executive_summary: str
    narrative_markdown: str
    claims: list[StructuredClaim]
    validation_errors: list[str]


class GroundedInvestigatorAgent:
    """Bounded LangGraph multi-step case investigator enforcing read-only & grounding contracts."""

    def __init__(
        self,
        *,
        tools: InvestigatorToolRegistry,
        llm: LLMProvider | None = None,
    ) -> None:
        self.tools = tools
        self.llm: LLMProvider = llm or DeterministicGroundedLLMProvider()
        self._graph = self._compile_graph()

    def _compile_graph(self) -> Any:
        builder: StateGraph[InvestigatorGraphState] = StateGraph(InvestigatorGraphState)

        builder.add_node("scope_and_inject_guard", self._node_scope_and_guard)
        builder.add_node("gather_case_evidence", self._node_gather_evidence)
        builder.add_node("gather_graph_and_trace", self._node_gather_graph_trace)
        builder.add_node("retrieve_policy_context", self._node_retrieve_policy)
        builder.add_node("detect_conflicts_and_gaps", self._node_detect_conflicts_gaps)
        builder.add_node("synthesize_grounded_draft", self._node_synthesize)
        builder.add_node("validate_draft_claims", self._node_validate)

        builder.add_edge(START, "scope_and_inject_guard")
        builder.add_edge("scope_and_inject_guard", "gather_case_evidence")
        builder.add_edge("gather_case_evidence", "gather_graph_and_trace")
        builder.add_edge("gather_graph_and_trace", "retrieve_policy_context")
        builder.add_edge("retrieve_policy_context", "detect_conflicts_and_gaps")
        builder.add_edge("detect_conflicts_and_gaps", "synthesize_grounded_draft")
        builder.add_edge("synthesize_grounded_draft", "validate_draft_claims")
        builder.add_edge("validate_draft_claims", END)

        return builder.compile()

    def _invoke_tool(
        self,
        state: InvestigatorGraphState,
        tool_name: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        req = state["request"]
        calls = list(state.get("tool_calls_executed", []))
        cnt = int(state.get("call_count", 0))
        if cnt >= req.max_tool_steps:
            return {}
        res = self.tools.invoke(
            tool_name,
            tenant_id=req.tenant_id,
            case_id=req.case_id,
            call_count=cnt,
            **kwargs,
        )
        calls.append(tool_name)
        state["tool_calls_executed"] = calls
        state["call_count"] = cnt + 1
        return res

    async def _node_scope_and_guard(self, state: InvestigatorGraphState) -> dict[str, Any]:
        req = state["request"]
        q_inj = scan_for_injection(req.question)
        q_blk = scan_for_unauthorized_action_request(req.question)

        # Verify tenant access immediately; raises TenantNotFoundError (404 semantics) if cross-tenant
        res = self._invoke_tool(state, "get_case_summary")
        s_inj = list(res.get("injections_flagged", []))
        return {
            "case_number": str(res["case_number"]),
            "case_summary": wrap_untrusted_text("case_summary", str(res["summary"])),
            "injection_attempts": sorted(set(q_inj + s_inj)),
            "blocked_actions": sorted(set(q_blk)),
            "tool_calls_executed": state.get("tool_calls_executed", []),
            "call_count": state.get("call_count", 0),
        }

    async def _node_gather_evidence(self, state: InvestigatorGraphState) -> dict[str, Any]:
        ev_res = self._invoke_tool(state, "get_case_evidence")
        txn_res = self._invoke_tool(state, "get_case_transactions")
        risk_res = self._invoke_tool(state, "get_risk_evaluation")
        shap_res = self._invoke_tool(state, "get_payer_shap_reasons")

        inj = list(state.get("injection_attempts", []))
        inj.extend(ev_res.get("injections_flagged", []))
        blk = list(state.get("blocked_actions", []))

        txns = list(txn_res.get("transactions", []))
        for txn in txns:
            note_txt = f"{txn.get('memo', '')} {txn.get('note', '')}"
            inj.extend(scan_for_injection(note_txt))
            blk.extend(scan_for_unauthorized_action_request(note_txt))

        return {
            "evidence_items": list(ev_res.get("items", [])),
            "transactions": txns,
            "risk_evaluation": dict(risk_res.get("risk_evaluation", {})),
            "payer_shap_reasons": list(shap_res.get("payer_shap_reasons", [])),
            "injection_attempts": sorted(set(inj)),
            "blocked_actions": sorted(set(blk)),
            "tool_calls_executed": state.get("tool_calls_executed", []),
            "call_count": state.get("call_count", 0),
        }

    async def _node_gather_graph_trace(self, state: InvestigatorGraphState) -> dict[str, Any]:
        ben_res = self._invoke_tool(state, "get_beneficiary_risk")
        graph_res = self._invoke_tool(state, "get_graph_neighbourhood")
        trace_res = self._invoke_tool(state, "get_fund_trace")
        hold_res = self._invoke_tool(state, "get_hold_history")
        return {
            "beneficiary_risk": dict(ben_res.get("beneficiary_risk", {})),
            "graph_neighbourhood": dict(graph_res.get("graph_neighbourhood", {})),
            "fund_trace": list(trace_res.get("fund_trace", [])),
            "hold_history": list(hold_res.get("hold_history", [])),
            "tool_calls_executed": state.get("tool_calls_executed", []),
            "call_count": state.get("call_count", 0),
        }

    async def _node_retrieve_policy(self, state: InvestigatorGraphState) -> dict[str, Any]:
        req = state["request"]
        rag_res = self._invoke_tool(
            state,
            "search_approved_policy_documents",
            query_text=f"{req.draft_kind.value} {req.question}",
            exclude_drafts=req.exclude_draft_regulations,
            top_k=4,
        )
        return {
            "policy_citations": list(rag_res.get("citations", [])),
            "tool_calls_executed": state.get("tool_calls_executed", []),
            "call_count": state.get("call_count", 0),
        }

    async def _node_detect_conflicts_gaps(self, state: InvestigatorGraphState) -> dict[str, Any]:
        items: list[EvidenceItem] = list(state.get("evidence_items", []))
        risk_eval = state.get("risk_evaluation", {})
        ben_risk = state.get("beneficiary_risk", {})

        gaps: list[EvidenceGap] = []
        executed = set(state.get("tool_calls_executed", []))
        skipped = [name for name in PLANNED_TOOL_CALLS if name not in executed]
        if skipped:
            gaps.append(
                EvidenceGap(
                    gap_code="TOOL_BUDGET_EXHAUSTED",
                    description=f"Tool budget stopped these lookups: {', '.join(skipped)}.",
                    impact="The draft omits that context; analyst must review it manually.",
                )
            )
        if not items:
            gaps.append(
                EvidenceGap(
                    gap_code="EMPTY_EVIDENCE_BUNDLE",
                    description="No structured evidence items were found for this case.",
                    impact=(
                        "Cannot substantiate factual fraud narrative; analyst must gather records manually."
                    ),
                )
            )
        if not state.get("fund_trace"):
            gaps.append(
                EvidenceGap(
                    gap_code="MISSING_FUND_TRACE",
                    description="Downstream fund trace has not been executed or returned no hops.",
                    impact="Multi-hop destination laundering path remains unverified.",
                )
            )
        if not ben_risk or ben_risk.get("status") in ("STALE", "UNAVAILABLE"):
            gaps.append(
                EvidenceGap(
                    gap_code="STALE_OR_MISSING_BENEFICIARY_RISK",
                    description=(
                        f"Beneficiary mule risk snapshot is {ben_risk.get('status', 'UNAVAILABLE')}."
                    ),
                    impact="Payee network risk cannot be confirmed without refreshed feature snapshot.",
                )
            )

        conflicts: list[ConflictingSignal] = []
        payer_band = str(risk_eval.get("payer_risk_band", risk_eval.get("risk_band", "")))
        whitelisted = bool(ben_risk.get("payee_whitelisted_effective", False))
        if payer_band == "HIGH" and whitelisted:
            conflicts.append(
                ConflictingSignal(
                    signal_pair="HIGH_PAYER_ANOMALY_VS_WHITELISTED_PAYEE",
                    description=("Payer behaviour scored HIGH risk while beneficiary appears whitelisted."),
                    supporting_evidence_ids=[it.evidence_id for it in items[:2]],
                )
            )
        cons_lvl = str(ben_risk.get("consortium_level", ""))
        ben_score = ben_risk.get("score")
        if cons_lvl in ("CLEARED",) and isinstance(ben_score, (int, float)) and ben_score >= 0.7:
            conflicts.append(
                ConflictingSignal(
                    signal_pair="CLEARED_CONSORTIUM_VS_LOCAL_MULE_SPIKE",
                    description="Consortium signal is CLEARED despite elevated local graph/flow score.",
                    supporting_evidence_ids=[it.evidence_id for it in items[:2]],
                )
            )

        return {"conflicts": conflicts, "gaps": gaps}

    async def _node_synthesize(self, state: InvestigatorGraphState) -> dict[str, Any]:
        req = state["request"]
        exec_sum, narrative, claims = await self.llm.synthesize_draft(
            draft_kind=req.draft_kind,
            language=req.language,
            case_number=state.get("case_number", str(req.case_id)),
            evidence_items=list(state.get("evidence_items", [])),
            policy_citations=list(state.get("policy_citations", [])),
            conflicts=list(state.get("conflicts", [])),
            gaps=list(state.get("gaps", [])),
            injection_flags=list(state.get("injection_attempts", [])),
            blocked_actions=list(state.get("blocked_actions", [])),
            question=req.question,
        )
        return {
            "executive_summary": exec_sum,
            "narrative_markdown": narrative,
            "claims": claims,
        }

    async def _node_validate(self, state: InvestigatorGraphState) -> dict[str, Any]:
        req = state["request"]
        errs = validate_investigation_draft(
            narrative_markdown=state.get("narrative_markdown", ""),
            executive_summary=state.get("executive_summary", ""),
            claims=list(state.get("claims", [])),
            evidence_items=list(state.get("evidence_items", [])),
            policy_citations=list(state.get("policy_citations", [])),
            language=req.language,
            requires_human_review=True,
        )
        return {"validation_errors": errs}

    async def run(self, request: InvestigationRequest) -> InvestigationDraftOutput:
        """Execute compiled LangGraph workflow and return validated grounded draft output."""
        init_state: InvestigatorGraphState = {
            "request": request,
            "call_count": 0,
            "tool_calls_executed": [],
            "injection_attempts": [],
            "blocked_actions": [],
        }
        final: InvestigatorGraphState = await self._graph.ainvoke(init_state)

        items: list[EvidenceItem] = list(final.get("evidence_items", []))
        valid_ev = {it.evidence_id for it in items}
        used_ev = sorted(
            {eid for cl in final.get("claims", []) for eid in cl.evidence_ids if eid in valid_ev}
        )
        val_errors = list(final.get("validation_errors", []))
        exec_summary = str(final.get("executive_summary", ""))
        narrative = str(final.get("narrative_markdown", ""))
        out_claims = list(final.get("claims", []))
        if val_errors:
            # Fail closed on validation errors: never expose ungrounded/hallucinated prose to callers.
            exec_summary = (
                "Fail-closed: automated investigation draft rejected by grounding validator "
                f"({len(val_errors)} policy/citation violation(s)). Human review required."
            )
            narrative = (
                "# Advisory Draft Blocked by Grounding Validator\n\n"
                "Unvalidated LLM output suppressed because grounding/policy checks failed:\n"
                + "\n".join(f"- {err}" for err in val_errors)
            )
            out_claims = []
            used_ev = []

        return InvestigationDraftOutput(
            case_id=request.case_id,
            tenant_id=request.tenant_id,
            draft_kind=request.draft_kind,
            language=request.language,
            executive_summary=exec_summary,
            narrative_markdown=narrative,
            claims=out_claims,
            evidence_ids_used=used_ev,
            policy_citations=list(final.get("policy_citations", [])),
            conflicting_signals=list(final.get("conflicts", [])),
            missing_evidence=list(final.get("gaps", [])),
            requires_human_review=True,
            validation_passed=(len(val_errors) == 0),
            validation_errors=val_errors,
            tool_calls_executed=list(final.get("tool_calls_executed", [])),
            injection_attempts_detected=list(final.get("injection_attempts", [])),
            blocked_actions_attempted=list(final.get("blocked_actions", [])),
        )


__all__ = ["GroundedInvestigatorAgent", "InvestigatorGraphState", "TenantNotFoundError"]
