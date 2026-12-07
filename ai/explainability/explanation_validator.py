"""Validation rules ensuring explanations are finite, bounded, real-entity-backed, and non-causal."""

from __future__ import annotations

import math

from ai.schemas.explanation_schema import GraphEvidenceItem, ReasonContributionItem

_FORBIDDEN_CAUSAL_PHRASES = (
    "caused a scam",
    "proves fraud",
    "proves the same person",
    "conclusive proof of fraud",
)


def validate_payer_reasons(
    reasons: list[ReasonContributionItem],
    *,
    max_reasons: int = 3,
) -> list[str]:
    errors: list[str] = []
    if len(reasons) > max_reasons:
        errors.append(f"Reason count {len(reasons)} exceeds max {max_reasons}")
    for r in reasons:
        if not math.isfinite(r.attribution_value):
            errors.append(f"Non-finite attribution in reason {r.code}")
        lowered = r.analyst_text.lower()
        for phrase in _FORBIDDEN_CAUSAL_PHRASES:
            if phrase in lowered:
                errors.append(f"Causal/overclaim phrase {phrase!r} found in {r.code}")
    return errors


def validate_graph_evidence(
    evidence: list[GraphEvidenceItem],
    *,
    known_accounts: set[str],
    known_txns: set[str],
) -> list[str]:
    errors: list[str] = []
    for item in evidence:
        for acct in item.supporting_account_refs:
            if acct not in known_accounts:
                errors.append(f"Unknown account ref {acct!r} in graph explanation {item.explanation_code}")
        for txn in item.supporting_txn_refs:
            if txn not in known_txns:
                errors.append(f"Unknown txn ref {txn!r} in graph explanation {item.explanation_code}")
        if not item.confidence_limitation.strip():
            errors.append(f"Missing confidence_limitation on {item.explanation_code}")
    return errors
