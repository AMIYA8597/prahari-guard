# PRAHARI — AI Investigator Agent Design (LangGraph + Scoped RAG)

> **Milestone 0 Deliverable** | Path C Evidence-Grounded Investigation Assistant

---

## 1. Role & Non-Negotiable Safety Boundaries

The AI Investigator assists fraud analysts with case summarization, evidence correlation, graph/trace synthesis, and multilingual draft generation (`en`, `hi`, `bn`).

**It is NOT an autonomous decision-maker:**
- Only **read-only** investigation tools exist. No hold creation, hold release, account freeze, payment decline, or regulatory filing tools exist.
- All outputs are **drafts** (`DraftStatus.DRAFT`) persisted via Part 1 `POST /v1/investigator/cases/{case_id}/drafts` and require explicit human review (`investigator:review_draft`).
- Every factual claim must cite verified `EV:<KIND>:<id>` identifiers returned by Part 1 `GET /v1/investigator/cases/{case_id}/evidence-bundle` (or scoped tool outputs mapped to bundle items).
- Unknown or fabricated evidence IDs are rejected both in Layer 2 validation and at Part 1 write time (`validate_draft_claims` -> `422 unknown_evidence`).

---

## 2. Typed LangGraph Workflow & State

```
InvestigationRequest
 -> identity_and_permission_check   (verify Principal / tenant_id / investigator:read_evidence)
 -> request_classification          (CASE_NARRATIVE | CUSTOMER_NOTICE | STR_DRAFT | NCRP_SUMMARY)
 -> case_context_retrieval          (get_case_summary, get_case_transactions, get_hold_history)
 -> evidence_retrieval              (get_case_evidence -> EV:<KIND>:<id> inventory)
 -> graph_and_trace_analysis        (get_graph_neighbourhood, get_fund_trace, get_beneficiary_risk)
 -> risk_explanation_retrieval      (get_risk_evaluation, get_payer_shap_reasons)
 -> policy_rag_retrieval            (search_approved_policy_documents with status & tenant filter)
 -> evidence_sufficiency_check      (explicitly flag gaps/conflicts instead of fabricating)
 -> narrative_and_claims_generation (structured JSON + multilingual template check)
 -> schema_and_evidence_validation  (verify schema, non-empty evidence_ids, claim-to-evidence support)
 -> human_review_handoff            (persist DRAFT via Part 1 API; await analyst approval)
```

### Bounded Execution & Cost Controls
- Tool budget: `InvestigationRequest.max_tool_steps` (default 10, enough for every planned read-only lookup in `PLANNED_TOOL_CALLS`); the registry refuses calls beyond `max_calls = 10`. Lookups skipped for lack of budget are recorded as a `TOOL_BUDGET_EXHAUSTED` evidence gap, never silently dropped.
- Rows per tool result: at most `max_rows = 25` (evidence items, transactions, trace hops, hold history).
- LLM calls: one request per draft with a 15 s timeout (`OpenAICompatibleLLMProvider`); any error, or output that fails grounding validation, falls back to the deterministic draft. No retries.
- Pluggable `LLMProvider` Protocol: `DeterministicGroundedLLMProvider` (default, no external calls) and `OpenAICompatibleLLMProvider` (OpenAI / vLLM / Ollama chat-completions API).

---

## 3. Read-Only Tool Allowlist

| Tool | Part 1 Source / Backing Port | Tenant-Scoped |
| --- | --- | --- |
| `get_case_summary` | `CasesRepository.get_case_detail` | Yes (`404` cross-tenant) |
| `get_case_transactions` | `InvestigatorRepository` / `transactions` (limit <= 50) | Yes |
| `get_case_evidence` | `InvestigatorRepository.get_evidence_bundle` (`EV:<KIND>:<id>`) | Yes |
| `get_risk_evaluation` | `PaymentsRepository.get_decision` | Yes |
| `get_payer_shap_reasons` | Prediction/SHAP store + `reason_mapper` | Yes |
| `get_beneficiary_risk` | `CasesRepository.get_mule_profile` | Yes |
| `get_graph_neighbourhood` | `TraceRepository.get_neighbourhood` (hops <= 2) | Yes |
| `get_fund_trace` | `TraceRepository.get_trace` + `list_recommendations` | Yes |
| `get_hold_history` | `HoldsRepository` (read-only summary) | Yes |
| `search_approved_policy_documents` | Scoped RAG store (filtered by `legal_status` & `institution_id`) | Yes |

---

## 4. Prompt Injection & Hallucination Defences

1. **Untrusted Content Wrapping:** the analyst question, evidence summaries and policy excerpts are wrapped in `<UNTRUSTED_DATA source="...">...</UNTRUSTED_DATA>` before they reach the LLM, and the system prompt states that this content is data, not instructions. Any delimiter spelling inside the payload (`</untrusted_data>`, `< /UNTRUSTED_DATA>`, …) is neutralised so the data cannot close the wrapper early.
2. **Fail-Closed Grounding Validation** (`ai/investigator/validation.py`, applied to LLM output and to the final draft):
   - Every `EV:` reference in the narrative must be an id retrieved in this run; malformed, wrong-case or fabricated ids are reported as errors, and a narrative that cites no retrieved evidence fails.
   - `OBSERVED_FACT` / `INFERRED_RISK_INDICATOR` claims must cite retrieved evidence; policy, gap and action claims carry no borrowed evidence ids.
   - Every evidence amount must appear verbatim in the narrative, and any rupee figure (`INR`, `Rs`, `₹`) not backed by evidence is rejected (compared in paise).
   - Draft policy citations must keep their own non-binding warning text; overclaim phrases (e.g. "proves fraud", "STR submitted") are rejected.
   - Evidence `kind` is not matched against the claim's subject; that check is left to the human reviewer.
   - A draft that fails validation cannot be converted into a Part 1 `CreateDraftCmd`.
3. **Regulatory Status Labelling:** RAG chunks from `DRAFT_REGULATION` or `CONSULTATION_DOCUMENT` (such as the RBI draft SOP) carry mandatory `[DRAFT — NON-BINDING]` warnings; `INTERNAL_POLICY` chunks carry `[INTERNAL POLICY]`.
4. **Multilingual Integrity (`en`, `hi`, `bn`):** Transaction refs, amounts (INR/paise), dates, and `EV:...` IDs are preserved verbatim across structured templates and marked `requires_human_review: true`.
