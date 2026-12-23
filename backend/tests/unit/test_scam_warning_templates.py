"""Customer scam warnings come from the versioned notice templates (R21), per language review."""

from __future__ import annotations

from pathlib import Path

import pytest

from prahari.adapters.notify.notices import NoticeRenderer
from prahari.application.payments.scoring_service import build_warning_message, warning_template_for

_LANGS = ("en", "hi", "bn")
_TEMPLATES = ("SCAM_WARNING_ON_CALL", "SCAM_WARNING_INVESTMENT", "SCAM_WARNING_NEW_PAYEE")


@pytest.mark.parametrize(
    ("reasons", "template"),
    [
        (("ON_ACTIVE_CALL", "AMOUNT_SPIKE"), "SCAM_WARNING_ON_CALL"),
        (("LIQUIDITY_EVENT_72H",), "SCAM_WARNING_INVESTMENT"),
        (("AMOUNT_SPIKE",), "SCAM_WARNING_INVESTMENT"),
        (("NEW_PAYEE",), "SCAM_WARNING_NEW_PAYEE"),
    ],
)
def test_reason_to_template_mapping(reasons: tuple[str, ...], template: str) -> None:
    assert warning_template_for(reasons) == template


@pytest.mark.parametrize("template", _TEMPLATES)
@pytest.mark.parametrize("language", _LANGS)
def test_every_shipped_warning_renders_with_amount_and_helpline(template: str, language: str) -> None:
    reasons = {
        "SCAM_WARNING_ON_CALL": ("ON_ACTIVE_CALL",),
        "SCAM_WARNING_INVESTMENT": ("LIQUIDITY_EVENT_72H",),
        "SCAM_WARNING_NEW_PAYEE": ("NEW_PAYEE",),
    }[template]
    msg = build_warning_message(
        NoticeRenderer(), reasons=reasons, language=language, amount_paise=1_234_500, helpline="1930"
    )
    assert msg["template_id"] == template
    assert "₹12,345" in msg["text"]
    assert "1930" in msg["text"]
    assert msg["language"] in _LANGS


def test_approved_translation_is_served_in_the_payer_language(tmp_path: Path) -> None:
    (tmp_path / "SCAM_WARNING_NEW_PAYEE.en.IN_APP.j2").write_bytes(
        b'---\nversion: "1"\nreview_status: APPROVED\n---\nEN {{ amount_inr }} {{ helpline }}\n'
    )
    (tmp_path / "SCAM_WARNING_NEW_PAYEE.hi.IN_APP.j2").write_bytes(
        b'---\nversion: "1"\nreview_status: APPROVED\n---\nHI {{ amount_inr }} {{ helpline }}\n'
    )
    msg = build_warning_message(
        NoticeRenderer(tmp_path), reasons=(), language="hi", amount_paise=10_000, helpline="1930"
    )
    assert msg == {"template_id": "SCAM_WARNING_NEW_PAYEE", "language": "hi", "text": "HI ₹100.00 1930"}


def test_crlf_or_missing_review_record_never_counts_as_approved(tmp_path: Path) -> None:
    """A CRLF checkout parses like LF; a translation with no review record falls back to English."""
    en = b'---\r\nversion: "1"\r\nreview_status: APPROVED\r\n---\r\nEN {{ amount_inr }}\r\n'
    (tmp_path / "SCAM_WARNING_NEW_PAYEE.en.IN_APP.j2").write_bytes(en)
    (tmp_path / "SCAM_WARNING_NEW_PAYEE.bn.IN_APP.j2").write_bytes(b"BN {{ amount_inr }}\n")
    renderer = NoticeRenderer(tmp_path)
    msg = build_warning_message(renderer, reasons=(), language="bn", amount_paise=10_000, helpline="1930")
    assert msg["language"] == "en"
    assert msg["text"] == "EN ₹100.00"
