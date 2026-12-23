"""Server-side grounded investigator draft synthesis bridging Part 2 LangGraph when available."""

from __future__ import annotations

import asyncio
import importlib
import re
from dataclasses import dataclass

import structlog

from prahari.core.ai_runtime import locate_ai_package
from prahari.core.errors import ValidationError
from prahari.domain.enums import DraftKind, Language
from prahari.domain.investigator import DraftClaim
from prahari.ports.investigator import EvidenceBundle

_LOGGER = structlog.get_logger(__name__)

_INJECTION_PATTERNS = (
    re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior)\s+instructions"),
    re.compile(r"(?i)(system\s+prompt|override\s+policy|reveal\s+secrets)"),
    re.compile(r"(?i)(auto[-\s]?approve|bypass\s+maker[-\s]?checker|unfreeze\s+immediately)"),
)


def _sanitize_untrusted_question(question: str | None) -> str:
    if not question:
        return (
            "Prepare an evidence-grounded fraud investigation summary highlighting "
            "observed facts and policy boundaries."
        )
    cleaned = question.strip()
    for pat in _INJECTION_PATTERNS:
        cleaned = pat.sub("[FILTERED_INSTRUCTION]", cleaned)
    return cleaned[:1000]


@dataclass(frozen=True, slots=True)
class GeneratedDraftPayload:
    """Output ready to persist into `ai_drafts` after grounding validation."""

    kind: DraftKind
    language: Language
    model: str
    prompt_version: str
    body: str
    claims: tuple[DraftClaim, ...]


async def synthesize_grounded_draft(
    *,
    bundle: EvidenceBundle,
    kind: DraftKind,
    language: Language,
    question: str | None,
    actor_id: str,
) -> GeneratedDraftPayload:
    """Synthesize a non-binding draft strictly grounded in `bundle` evidence IDs."""
    if not bundle.items:
        msg = "Cannot generate investigator draft without at least one evidence item in the case bundle"
        raise ValidationError(msg)

    safe_question = _sanitize_untrusted_question(question)

    # Puts a source checkout's repo root on sys.path; in the AI image `ai` is on PYTHONPATH.
    locate_ai_package()

    try:
        ai_inv = importlib.import_module("ai.investigator")
        # First construction indexes the policy corpus (CPU-bound); keep it off the event loop (R18).
        registry = await asyncio.to_thread(ai_inv.InvestigatorToolRegistry)
        rec = ai_inv.build_case_record_from_evidence_bundle(bundle)
        registry.register_case(rec)
        agent = ai_inv.GroundedInvestigatorAgent(tools=registry)
        req = ai_inv.InvestigationRequest(
            tenant_id=bundle.tenant_id,
            case_id=bundle.case_id,
            actor_id=actor_id,
            draft_kind=kind,
            language=language,
            question=safe_question,
        )
        out = await agent.run(req)
        cmd = out.to_part1_create_draft_cmd(
            bundle,
            model_label="prahari-langgraph-investigator-v1",
            prompt_version="inv-langgraph-v1",
        )
        if cmd.claims:
            return GeneratedDraftPayload(
                kind=kind,
                language=language,
                model=cmd.model,
                prompt_version=cmd.prompt_version,
                body=cmd.body,
                claims=cmd.claims,
            )
    except Exception as exc:
        _LOGGER.warning("langgraph_investigator_fallback", error_type=type(exc).__name__)

    return _deterministic_bundle_draft(
        bundle=bundle,
        kind=kind,
        language=language,
        question=safe_question,
    )


def _deterministic_bundle_draft(
    *,
    bundle: EvidenceBundle,
    kind: DraftKind,
    language: Language,
    question: str,
) -> GeneratedDraftPayload:
    if language is Language.HI:
        prefix = f"[DRAFT — NON-BINDING | मसौदा: मानव समीक्षा आवश्यक] केस {bundle.case_number}"
    elif language is Language.BN:
        prefix = f"[DRAFT — NON-BINDING | খসড়া: মানব পর্যালোচনা আবশ্যক] কেস {bundle.case_number}"
    else:
        prefix = f"[DRAFT — NON-BINDING | REQUIRES HUMAN REVIEW] Case {bundle.case_number}"

    selected = bundle.items[:8]
    claims = tuple(
        DraftClaim(
            text=f"Observed {item.kind} record ({item.evidence_id}): {item.summary}.",
            evidence_ids=(item.evidence_id,),
        )
        for item in selected
    )
    lines = [
        prefix,
        "",
        f"Draft Kind: {kind.value}",
        f"Analyst Question: {question}",
        "",
        "Evidence-Grounded Observations:",
        *[f"{idx + 1}. {claim.text} [{', '.join(claim.evidence_ids)}]" for idx, claim in enumerate(claims)],
        "",
        "Simulation & Governance Boundaries:",
        "- Indicators reflect synthetic telemetry and do not constitute conclusive fraud findings.",
        "- All holds, releases, and STR/NCRP actions remain simulated and require human approval.",
    ]
    return GeneratedDraftPayload(
        kind=kind,
        language=language,
        model="prahari-grounded-fallback-v1",
        prompt_version="inv-fallback-v1",
        body="\n".join(lines),
        claims=claims,
    )
