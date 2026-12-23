"""RAG document ingestion, source classification, and authority labelling."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ai.reproducibility import REPO_ROOT, sha256_bytes
from prahari.adapters.config_files import config_dir

SourceClassification = Literal[
    "FINAL_OFFICIAL_REGULATION",
    "OFFICIAL_GUIDANCE",
    "DRAFT_REGULATION",
    "CONSULTATION_DOCUMENT",
    "INTERNAL_POLICY",
    "RESEARCH_PUBLICATION",
    "OTHER_REFERENCE",
]

_DRAFT_CLASSES: frozenset[SourceClassification] = frozenset({"DRAFT_REGULATION", "CONSULTATION_DOCUMENT"})
_INTERNAL_CLASSES: frozenset[SourceClassification] = frozenset({"INTERNAL_POLICY"})
_BINDING_CLASSES: frozenset[SourceClassification] = frozenset(
    {"FINAL_OFFICIAL_REGULATION", "OFFICIAL_GUIDANCE"}
)


def authority_metadata(classification: SourceClassification) -> tuple[bool, bool, str]:
    """Return (is_draft, is_binding, mandatory_warning_label) for a source class."""
    if classification in _DRAFT_CLASSES:
        return (
            True,
            False,
            "[DRAFT — NON-BINDING] Proposed or consultation guidance; "
            "verify current statutory notification before enforcement.",
        )
    if classification in _INTERNAL_CLASSES:
        return (
            False,
            False,
            "[INTERNAL POLICY] Institution-configured control/heuristic; not a statutory mandate.",
        )
    if classification in _BINDING_CLASSES:
        return (
            False,
            True,
            "[OFFICIAL REGULATION/GUIDANCE] Binding regulatory instrument as of stated effective date.",
        )
    return (
        False,
        False,
        "[REFERENCE ONLY] Informational/research material; verify with compliance team.",
    )


class RagDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_id: str
    title: str
    source_classification: SourceClassification
    institution: str = "SHARED"
    document_status: str = "ACTIVE"
    effective_date: str | None = None
    version: str = "1.0"
    source_path: str
    sha256: str
    approved_for_rag: bool = True
    tenant_scope: str = "SHARED"
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    raw_text: str


def build_rag_document(
    *,
    doc_id: str,
    title: str,
    raw_text: str,
    source_classification: SourceClassification,
    source_path: str,
    institution: str = "SHARED",
    document_status: str = "ACTIVE",
    effective_date: str | None = None,
    version: str = "1.0",
    approved_for_rag: bool = True,
    tenant_scope: str = "SHARED",
) -> RagDocument:
    """Create a checksummed RagDocument with explicit classification and scope."""
    return RagDocument(
        doc_id=doc_id,
        title=title,
        source_classification=source_classification,
        institution=institution,
        document_status=document_status,
        effective_date=effective_date,
        version=version,
        source_path=source_path,
        sha256=sha256_bytes(raw_text.encode("utf-8")),
        approved_for_rag=approved_for_rag,
        tenant_scope=tenant_scope,
        raw_text=raw_text,
    )


def load_prahari_policy_corpus(repo_root: str | Path | None = None) -> list[RagDocument]:
    """Load real Prahari SOP/policy configs & curated compliance references with accurate authority tags."""
    root = Path(repo_root) if repo_root else REPO_ROOT
    # Backend config follows the backend's own resolver (PRAHARI_CONFIG_DIR in containers, where
    # config lives at /app/config rather than <repo>/backend/config) unless a root is given.
    cfg_root = root / "backend" / "config" if repo_root else config_dir()
    docs: list[RagDocument] = []

    sop_yaml_path = cfg_root / "sop" / "rbi_draft_2026_09_11.yaml"
    if sop_yaml_path.exists():
        sop_text = sop_yaml_path.read_text(encoding="utf-8")
        sop_data = yaml.safe_load(sop_text) or {}
        docs.append(
            build_rag_document(
                doc_id="rbi-kyc-amend-draft-2026-09-11",
                title="RBI Draft KYC Amendment — Mule Account Freeze & Hold Timeline Parameters",
                raw_text=(
                    "# RBI Draft KYC Amendment Parameters (2026-09-11)\n\n"
                    f"Status: {sop_data.get('status', 'DRAFT')}\n"
                    f"SOP Version: {sop_data.get('sop_version', 'RBI-KYC-AMEND-DRAFT-2026-09-11')}\n"
                    f"Implement By Target: {sop_data.get('implement_by', '2027-04-01')}\n\n"
                    "## Hold & Notice Timelines\n"
                    f"- Minimum suspicious amount threshold (paise): {sop_data.get('min_amount_paise')}\n"
                    f"- Excluded account types: {', '.join(sop_data.get('excluded_account_types', []))}\n"
                    f"- Day counting rule: {sop_data.get('day_counting')} ({sop_data.get('timezone')})\n"
                    f"- Digital customer notice SLA: "
                    f"{sop_data.get('notify', {}).get('digital_sla_minutes')} minutes\n"
                    f"- Explanation window: {sop_data.get('explanation_window_days')} calendar days IST\n"
                    f"- Decision after explanation: "
                    f"{sop_data.get('decision_after_explanation_days')} calendar days\n"
                    f"- Decision without explanation: "
                    f"{sop_data.get('decision_without_explanation_days')} calendar days\n"
                    f"- Continuation wait window: "
                    f"{sop_data.get('continuation_wait_days')} calendar days; "
                    f"auto-release on day {sop_data.get('auto_release_on_day')}; "
                    f"max hold cap {sop_data.get('max_hold_days')} days\n"
                    f"- Account-level hold requires second COMPLIANCE_OFFICER approval: "
                    f"{sop_data.get('account_level', {}).get('requires_second_approval')}\n\n"
                    "## Raw Config\n```yaml\n" + sop_text + "\n```"
                ),
                source_classification="DRAFT_REGULATION",
                source_path=str(sop_yaml_path),
                institution="RBI",
                document_status="DRAFT",
                effective_date=str(sop_data.get("implement_by", "2027-04-01")),
                version=str(sop_data.get("sop_version", "2026-09-11")),
            )
        )

    sop_interp_path = root / "docs" / "sop-interpretation.md"
    if sop_interp_path.exists():
        docs.append(
            build_rag_document(
                doc_id="prahari-sop-interpretation-register",
                title="Prahari SOP Interpretation Register (I-01 to I-10)",
                raw_text=sop_interp_path.read_text(encoding="utf-8"),
                source_classification="INTERNAL_POLICY",
                source_path=str(sop_interp_path),
                institution="PRAHARI_INTERNAL",
                document_status="ACTIVE",
                version="1.0",
            )
        )

    policy_yaml_path = cfg_root / "policy" / "default_v1.yaml"
    if policy_yaml_path.exists():
        p_text = policy_yaml_path.read_text(encoding="utf-8")
        docs.append(
            build_rag_document(
                doc_id="prahari-policy-default-v1",
                title="Prahari Default Payment Policy Rules (R001-R006+)",
                raw_text=(
                    "# Prahari Internal Payment Policy Configuration\n\n"
                    "These thresholds and deterministic policy DSL rules govern STEP_UP, DELAY (APP lag), "
                    "TRUSTED_CONFIRM, HOLD_FOR_REVIEW, and DECLINE decisions.\n\n"
                    "```yaml\n" + p_text + "\n```"
                ),
                source_classification="INTERNAL_POLICY",
                source_path=str(policy_yaml_path),
                institution="PRAHARI_INTERNAL",
                document_status="ACTIVE",
                version="2026.12.0",
            )
        )

    # Curated official-guidance / internal governance reference docs for complete grounded retrieval tests
    docs.append(
        build_rag_document(
            doc_id="rbi-internal-app-consultation-notes",
            title="RBI Discussion Paper Notes on APP Fraud Friction & Cooling-Off Controls",
            raw_text=(
                "# RBI Discussion Paper Notes on Authorised Push Payment (APP) Fraud\n\n"
                "## Friction Mechanisms\n"
                "- Cooling-off delay windows (e.g., 1h APP lag) and trusted-person confirmation "
                "help slow down social-engineering coercion during live phone/screen-share scams.\n"
                "- Digital warning prompts should disclose scam typology indicators without claiming proof.\n"
            ),
            source_classification="CONSULTATION_DOCUMENT",
            source_path="synthetic://corpus/rbi_app_discussion_notes.md",
            institution="RBI",
            document_status="CONSULTATION",
            version="2026-discussion",
        )
    )

    docs.append(
        build_rag_document(
            doc_id="pmla-fiu-str-playbook",
            title="Fintech Financial Crime STR Escalation & Human-in-the-Loop Playbook",
            raw_text=(
                "# Financial Crime STR Escalation & Human Review Governance\n\n"
                "## Boundary of Automated AI Investigator\n"
                "- Automated AI drafts (CASE_NARRATIVE, CUSTOMER_NOTICE, STR_DRAFT, NCRP_SUMMARY) are "
                "advisory outputs only (`requires_human_review = true`).\n"
                "- ML models and LLM agents MUST NOT execute account freezes, payment holds, "
                "or regulatory STR submissions.\n"
                "- Every factual statement in a draft narrative must cite verified evidence "
                "(`EV:<KIND>:<id>`).\n"
                "- Unverified or unretrieved external references must never be cited.\n"
            ),
            # Project-authored text, so it must never be presented as binding FIU guidance (R1).
            source_classification="INTERNAL_POLICY",
            source_path="synthetic://corpus/fiu_str_governance_guidance.md",
            institution="PRAHARI_COMPLIANCE",
            document_status="ACTIVE",
            effective_date="2026-01-01",
            version="1.0",
        )
    )

    return docs
