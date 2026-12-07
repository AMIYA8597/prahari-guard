"""Grounded read-only AI Investigator package backed by LangGraph and scoped RAG."""

from ai.investigator.evaluation import InvestigatorEvalMetrics, run_investigator_benchmark
from ai.investigator.graph import GroundedInvestigatorAgent, InvestigatorGraphState
from ai.investigator.llm import (
    DeterministicGroundedLLMProvider,
    LLMProvider,
    OpenAICompatibleLLMProvider,
)
from ai.investigator.safety import (
    scan_for_injection,
    scan_for_unauthorized_action_request,
    wrap_untrusted_text,
)
from ai.investigator.schemas import (
    CaseInvestigationRecord,
    ClaimType,
    ConflictingSignal,
    EvidenceGap,
    InvestigationDraftOutput,
    InvestigationRequest,
    StructuredClaim,
)
from ai.investigator.tools import (
    READ_ONLY_TOOL_NAMES,
    InvestigatorToolRegistry,
    TenantNotFoundError,
    ToolPermissionError,
    build_case_record_from_evidence_bundle,
)
from ai.investigator.validation import validate_investigation_draft

__all__ = [
    "READ_ONLY_TOOL_NAMES",
    "CaseInvestigationRecord",
    "ClaimType",
    "ConflictingSignal",
    "DeterministicGroundedLLMProvider",
    "EvidenceGap",
    "GroundedInvestigatorAgent",
    "InvestigationDraftOutput",
    "InvestigationRequest",
    "InvestigatorEvalMetrics",
    "InvestigatorGraphState",
    "InvestigatorToolRegistry",
    "LLMProvider",
    "OpenAICompatibleLLMProvider",
    "StructuredClaim",
    "TenantNotFoundError",
    "ToolPermissionError",
    "build_case_record_from_evidence_bundle",
    "run_investigator_benchmark",
    "scan_for_injection",
    "scan_for_unauthorized_action_request",
    "validate_investigation_draft",
    "wrap_untrusted_text",
]
