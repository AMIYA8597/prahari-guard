"""Post-generation evidence grounding, Part 1 EV-ID check, and multilingual numeric integrity validator."""

from __future__ import annotations

import re

from ai.investigator.schemas import StructuredClaim
from ai.rag.citations import RagCitation
from prahari.domain.enums import Language
from prahari.domain.investigator import EvidenceItem, validate_evidence_id

_EV_RE = re.compile(r"EV:[A-Z]+:[A-Za-z0-9._-]+")
_INR_RE = re.compile(r"INR\s+[0-9,]+(?:\.[0-9]{2})?")
_OVERCLAIM_PHRASES = (
    "proves fraud",
    "caused a scam",
    "account freeze executed",
    "str submitted",
    "lien placed automatically",
)


def validate_investigation_draft(
    *,
    narrative_markdown: str,
    executive_summary: str,
    claims: list[StructuredClaim],
    evidence_items: list[EvidenceItem],
    policy_citations: list[RagCitation],
    language: Language,
    requires_human_review: bool,
) -> list[str]:
    """Validate strict evidence grounding, draft warning preservation, and numeric parity."""
    errors: list[str] = []
    valid_ev_ids = {item.evidence_id for item in evidence_items}
    valid_chunk_ids = {cit.chunk_id for cit in policy_citations}

    if not requires_human_review:
        errors.append("requires_human_review must always be True on AI investigator outputs")

    # 1. Verify all inline EV:... references in text are valid Part 1 IDs present in EvidenceBundle
    for match in _EV_RE.findall(narrative_markdown):
        if not validate_evidence_id(match):
            errors.append(f"Malformed evidence ID format: {match!r}")
        elif match not in valid_ev_ids:
            errors.append(f"Hallucinated/unfetched evidence ID in narrative: {match!r}")

    # 2. Verify structured claim grounding & category validity
    for cl in claims:
        if cl.claim_type in ("OBSERVED_FACT", "INFERRED_RISK_INDICATOR") and not cl.evidence_ids:
            errors.append(f"Claim {cl.claim_id} ({cl.claim_type}) lacks supporting evidence_ids")
        for eid in cl.evidence_ids:
            if eid not in valid_ev_ids:
                errors.append(f"Claim {cl.claim_id} cites unretrieved evidence {eid!r}")
        for cid in cl.policy_chunk_ids:
            if cid not in valid_chunk_ids:
                errors.append(f"Claim {cl.claim_id} cites unretrieved policy chunk {cid!r}")

    # 3. Verify draft regulatory warnings stay visible when draft citations are present
    for cit in policy_citations:
        if cit.is_draft and ("DRAFT" not in narrative_markdown or cit.is_binding):
            errors.append(f"Draft policy/regulation {cit.doc_id} lost non-binding DRAFT warning")

    # 4. Multilingual numeric preservation check (INR amounts from observed TXNs preserved verbatim)
    expected_amounts: list[str] = []
    for item in evidence_items:
        amt = item.data.get("amount_paise")
        if isinstance(amt, int):
            expected_amounts.append(f"INR {amt / 100:,.2f}")
    for amt_tok in expected_amounts:
        if amt_tok not in narrative_markdown and amt_tok not in executive_summary:
            errors.append(f"Amount token {amt_tok!r} missing from {language.value} draft output")

    observed_in_text = set(_INR_RE.findall(narrative_markdown))
    if expected_amounts:
        for tok in observed_in_text:
            if tok not in expected_amounts:
                errors.append(f"Unexpected amount figure {tok!r} not backed by case evidence")

    # 5. Forbid causal or enforcement-executed overclaims
    lowered = f"{executive_summary}\n{narrative_markdown}".lower()
    for phrase in _OVERCLAIM_PHRASES:
        if phrase in lowered:
            errors.append(f"Forbidden overclaim/action phrase detected: {phrase!r}")

    return errors
