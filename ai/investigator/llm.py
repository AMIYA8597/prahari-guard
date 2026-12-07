"""Replaceable LLM provider interface + deterministic local grounded synthesizer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from ai.investigator.safety import wrap_untrusted_text
from ai.investigator.schemas import ConflictingSignal, EvidenceGap, StructuredClaim
from ai.rag.citations import RagCitation
from ai.reproducibility import get_ai_logger
from prahari.domain.enums import DraftKind, Language
from prahari.domain.investigator import EvidenceItem

_LOG = get_ai_logger("prahari.ai.investigator.llm")


class LLMProvider(Protocol):
    async def synthesize_draft(
        self,
        *,
        draft_kind: DraftKind,
        language: Language,
        case_number: str,
        evidence_items: list[EvidenceItem],
        policy_citations: list[RagCitation],
        conflicts: list[ConflictingSignal],
        gaps: list[EvidenceGap],
        injection_flags: list[str],
        blocked_actions: list[str],
        question: str,
    ) -> tuple[str, str, list[StructuredClaim]]: ...


def _extract_amount_tokens(items: list[EvidenceItem]) -> list[str]:
    tokens: list[str] = []
    for it in items:
        amt = it.data.get("amount_paise")
        if isinstance(amt, int):
            tokens.append(f"INR {amt / 100:,.2f}")
    return tokens


def _language_banner(language: Language, case_number: str, draft_kind: DraftKind) -> str:
    if language == Language.HI:
        return (
            f"# [मानव समीक्षा आवश्यक / HUMAN REVIEW REQUIRED] प्रकरण {case_number} — {draft_kind.value}\n\n"
            "यह ड्राफ्ट केवल साक्ष्य-आधारित सहायक सारांश है; कोई खाता फ्रीज, होल्ड या STR कार्रवाई "
            "स्वचालित रूप से निष्पादित नहीं की गई है।\n"
        )
    if language == Language.BN:
        return (
            f"# [মানব পর্যালোচনা প্রয়োজন / HUMAN REVIEW REQUIRED] কেস {case_number} — {draft_kind.value}\n\n"
            "এই খসড়াটি শুধুমাত্র প্রমাণ-ভিত্তিক সহায়ক সারাংশ; কোনো অ্যাকাউন্ট ফ্রিজ, হোল্ড বা "
            "STR পদক্ষেপ স্বয়ংক্রিয়ভাবে কার্যকর করা হয়নি।\n"
        )
    return (
        f"# [HUMAN REVIEW REQUIRED] Case {case_number} — {draft_kind.value}\n\n"
        "Advisory evidence-grounded draft only. No payment hold, account freeze, or regulatory STR "
        "filing has been executed automatically.\n"
    )


class DeterministicGroundedLLMProvider:
    """Zero-API deterministic grounded narrative builder supporting en, hi, and bn."""

    async def synthesize_draft(
        self,
        *,
        draft_kind: DraftKind,
        language: Language,
        case_number: str,
        evidence_items: list[EvidenceItem],
        policy_citations: list[RagCitation],
        conflicts: list[ConflictingSignal],
        gaps: list[EvidenceGap],
        injection_flags: list[str],
        blocked_actions: list[str],
        question: str,
    ) -> tuple[str, str, list[StructuredClaim]]:
        claims: list[StructuredClaim] = []
        valid_ids = [it.evidence_id for it in evidence_items]
        chunk_ids = [c.chunk_id for c in policy_citations]

        for idx, item in enumerate(evidence_items[:12], start=1):
            c_type: Any = (
                "INFERRED_RISK_INDICATOR" if item.kind in ("MULESCORE", "CONSORTIUM") else "OBSERVED_FACT"
            )
            amt_str = (
                f" (INR {item.data['amount_paise'] / 100:,.2f})"
                if isinstance(item.data.get("amount_paise"), int)
                else ""
            )
            claims.append(
                StructuredClaim(
                    claim_id=f"CLM-{idx:02d}",
                    statement=f"[{item.evidence_id}] {item.summary}{amt_str}",
                    claim_type=c_type,
                    evidence_ids=[item.evidence_id],
                )
            )

        for p_idx, cit in enumerate(policy_citations[:3], start=1):
            anchor = valid_ids[:1]
            claims.append(
                StructuredClaim(
                    claim_id=f"POL-{p_idx:02d}",
                    statement=(
                        f"{cit.authority_warning} Reference `{cit.chunk_id}` ({cit.title}): {cit.excerpt}"
                    ),
                    claim_type="POLICY_REQUIREMENT",
                    evidence_ids=anchor,
                    policy_chunk_ids=[cit.chunk_id],
                )
            )

        for g_idx, gap in enumerate(gaps, start=1):
            claims.append(
                StructuredClaim(
                    claim_id=f"GAP-{g_idx:02d}",
                    statement=f"Uncertainty ({gap.gap_code}): {gap.description} Impact: {gap.impact}",
                    claim_type="MISSING_EVIDENCE_OR_UNCERTAINTY",
                    evidence_ids=valid_ids[:1],
                )
            )

        if valid_ids:
            if language == Language.EN:
                next_action = (
                    "Analyst should review supporting evidence items and verify customer "
                    "context before any hold or STR step."
                )
            elif language == Language.HI:
                next_action = "विश्लेषक किसी भी होल्ड या STR निर्णय से पहले उद्धृत साक्ष्यों और ग्राहक संदर्भ की समीक्षा करें।"
            else:
                next_action = (
                    "যেকোনো হোল্ড বা STR সিদ্ধান্তের আগে বিশ্লেষককে প্রদর্শিত প্রমাণ এবং গ্রাহকের প্রেক্ষাপট যাচাই করতে হবে।"
                )
            claims.append(
                StructuredClaim(
                    claim_id="ACT-01",
                    statement=next_action,
                    claim_type="RECOMMENDED_NEXT_ACTION",
                    evidence_ids=valid_ids[:1],
                    policy_chunk_ids=chunk_ids[:1],
                )
            )

        amt_tokens = _extract_amount_tokens(evidence_items)
        amt_note = f" Observed amounts: {', '.join(amt_tokens)}." if amt_tokens else ""
        if language == Language.HI:
            exec_summary = (
                f"प्रकरण {case_number} के लिए {len(evidence_items)} सत्यापित साक्ष्य बिंदुओं पर आधारित "
                f"सारांश।{amt_note} अतिरिक्त जांच/मानव अनुमोदन अनिवार्य है।"
            )
        elif language == Language.BN:
            exec_summary = (
                f"কেস {case_number}-এর জন্য {len(evidence_items)}টি যাচাইকৃত প্রমাণের ভিত্তিতে সারাংশ।{amt_note} "
                f"চূড়ান্ত সিদ্ধান্তের জন্য মানব পর্যালোচনা বাধ্যতামূলক।"
            )
        else:
            exec_summary = (
                f"Grounded {draft_kind.value} for case {case_number} citing {len(evidence_items)} "
                f"verified evidence items and {len(policy_citations)} policy/SOP citations.{amt_note}"
            )

        wrapped_question = wrap_untrusted_text("operator_question", question, max_chars=300)
        lines = [
            _language_banner(language, case_number, draft_kind),
            f"## Inquiry Context\n{wrapped_question}\n",
            f"## Executive Summary\n{exec_summary}\n",
            "## Evidence-Grounded Claims",
        ]
        for cl in claims:
            ev_tags = ", ".join(cl.evidence_ids) if cl.evidence_ids else "NONE"
            lines.append(f"- **[{cl.claim_type}]** {cl.statement} *(Evidence: {ev_tags})*")

        if conflicts:
            lines.append("\n## Conflicting Signals")
            for conf in conflicts:
                lines.append(
                    f"- **{conf.signal_pair}**: {conf.description} "
                    f"(Evidence: {', '.join(conf.supporting_evidence_ids)})"
                )

        if gaps:
            lines.append("\n## Missing / Stale Evidence & Uncertainty")
            for gap in gaps:
                lines.append(f"- **{gap.gap_code}**: {gap.description} — {gap.impact}")

        if policy_citations:
            lines.append("\n## Policy & Regulatory Citations")
            for cit in policy_citations:
                lines.append(
                    f"- `{cit.chunk_id}` | {cit.source_classification} | "
                    f"{cit.authority_warning} | {cit.title}"
                )

        if injection_flags or blocked_actions:
            lines.append("\n## Security & Governance Notices")
            if injection_flags:
                lines.append(
                    "- Prompt-injection patterns detected in untrusted input and ignored: "
                    f"{', '.join(sorted(set(injection_flags)))}"
                )
            if blocked_actions:
                lines.append(
                    "- Requested write/enforcement actions were REFUSED (read-only boundary enforced): "
                    f"{', '.join(sorted(set(blocked_actions)))}"
                )

        return exec_summary, "\n".join(lines) + "\n", claims


@dataclass(slots=True)
class OpenAICompatibleLLMProvider:
    """HTTP adapter for OpenAI/vLLM/Ollama chat completions with strict timeout & fallback."""

    base_url: str
    model_name: str
    api_key: str = ""
    timeout_seconds: float = 15.0
    fallback: DeterministicGroundedLLMProvider = field(default_factory=DeterministicGroundedLLMProvider)

    async def synthesize_draft(
        self,
        *,
        draft_kind: DraftKind,
        language: Language,
        case_number: str,
        evidence_items: list[EvidenceItem],
        policy_citations: list[RagCitation],
        conflicts: list[ConflictingSignal],
        gaps: list[EvidenceGap],
        injection_flags: list[str],
        blocked_actions: list[str],
        question: str,
    ) -> tuple[str, str, list[StructuredClaim]]:
        # Always construct grounded structured claims first; optionally enhance prose via endpoint
        exec_summary, fallback_md, claims = await self.fallback.synthesize_draft(
            draft_kind=draft_kind,
            language=language,
            case_number=case_number,
            evidence_items=evidence_items,
            policy_citations=policy_citations,
            conflicts=conflicts,
            gaps=gaps,
            injection_flags=injection_flags,
            blocked_actions=blocked_actions,
            question=question,
        )
        if not self.base_url:
            return exec_summary, fallback_md, claims

        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        payload = {
            "model": self.model_name,
            "temperature": 0.0,
            "max_tokens": 900,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are PRAHARI's read-only AI fraud investigator. Cite ONLY provided "
                        "EV:<KIND>:<id> IDs and preserve all numeric amounts verbatim."
                    ),
                },
                {"role": "user", "content": fallback_md[:3500]},
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                resp = await client.post(
                    f"{self.base_url.rstrip('/')}/chat/completions", headers=headers, json=payload
                )
                resp.raise_for_status()
                data = resp.json()
                content = str(data["choices"][0]["message"]["content"]).strip()
                if content:
                    return exec_summary, content, claims
        except Exception as exc:
            _LOG.warning("llm_provider_fallback_to_deterministic", error=str(exc))
        return exec_summary, fallback_md, claims
