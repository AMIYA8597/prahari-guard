"""Post-generation evidence grounding, Part 1 EV-ID check, and multilingual numeric integrity validator."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from ai.investigator.schemas import StructuredClaim
from ai.rag.citations import RagCitation
from prahari.domain.enums import Language
from prahari.domain.investigator import EvidenceItem, UnknownEvidenceError, validate_evidence_id

# Case-insensitive on purpose: `ev:txn:...` must be found and then rejected (ids are exact-case),
# never silently skipped. The id alphabet matches the Part 1 grammar (letters, digits, _-:.).
_EV_RE = re.compile(r"\bEV:[A-Za-z_]+:[A-Za-z0-9_\-:.]+", re.I)
# Any rupee figure: "INR 1,234.00", "Rs. 1234", "Rs 1,234", "₹1,234.50".
_AMOUNT_RE = re.compile(r"(?:INR|Rs\.?|₹)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)", re.I)
_OVERCLAIM_PHRASES = (
    "proves fraud",
    "caused a scam",
    "account freeze executed",
    "str submitted",
    "lien placed automatically",
)


def _amount_to_paise(token: str) -> int | None:
    try:
        return int((Decimal(token.replace(",", "")) * 100).to_integral_value())
    except InvalidOperation:
        return None


def _check_citations(narrative_markdown: str, valid_ev_ids: set[str]) -> list[str]:
    errors: list[str] = []
    cited_valid = 0
    for raw in _EV_RE.findall(narrative_markdown):
        match = raw.rstrip(".:-")
        if match in valid_ev_ids:
            cited_valid += 1
            continue
        try:
            validate_evidence_id(match)
        except UnknownEvidenceError:
            # Untrusted text (customer notes, LLM output) can contain any `EV:` string; that is a
            # validation failure to report, never an exception that aborts the run.
            errors.append(f"Malformed evidence ID format: {match!r}")
            continue
        errors.append(f"Hallucinated/unfetched evidence ID in narrative: {match!r}")
    if valid_ev_ids and cited_valid == 0:
        errors.append("Narrative cites none of the retrieved evidence items")
    return errors


def _check_amounts(
    narrative_markdown: str, evidence_items: list[EvidenceItem], language: Language
) -> list[str]:
    errors: list[str] = []
    expected: dict[int, str] = {}
    for item in evidence_items:
        amt = item.data.get("amount_paise")
        if isinstance(amt, int):
            expected[amt] = f"INR {amt / 100:,.2f}"
    # Checked against the narrative only: the deterministic executive summary always carries every
    # amount, so accepting it there would let rewritten prose drop or alter figures unnoticed.
    for tok in expected.values():
        if tok not in narrative_markdown:
            errors.append(f"Amount token {tok!r} missing from {language.value} draft output")
    if expected:
        for figure in _AMOUNT_RE.findall(narrative_markdown):
            paise = _amount_to_paise(figure)
            if paise is None or paise not in expected:
                errors.append(f"Unexpected amount figure {figure!r} not backed by case evidence")
    return errors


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

    # 1. Every inline EV reference must be a retrieved Part 1 id, and at least one must be cited.
    errors.extend(_check_citations(narrative_markdown, valid_ev_ids))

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

    # 3. Each draft citation's own non-binding warning must stay visible (a bare "DRAFT" substring,
    # e.g. from "STR_DRAFT" in the banner, is not enough).
    for cit in policy_citations:
        if cit.is_draft and (cit.is_binding or cit.authority_warning not in narrative_markdown):
            errors.append(f"Draft policy/regulation {cit.doc_id} lost non-binding DRAFT warning")

    # 4. Multilingual numeric preservation check (amounts from observed TXNs preserved verbatim)
    errors.extend(_check_amounts(narrative_markdown, evidence_items, language))

    # 5. Forbid causal or enforcement-executed overclaims
    lowered = f"{executive_summary}\n{narrative_markdown}".lower()
    for phrase in _OVERCLAIM_PHRASES:
        if phrase in lowered:
            errors.append(f"Forbidden overclaim/action phrase detected: {phrase!r}")

    return errors
