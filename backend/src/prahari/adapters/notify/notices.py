"""Sandboxed Jinja2 notice renderer with front-matter parsing and StrictUndefined."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from prahari.adapters.config_files import resolve_config_path
from prahari.core.money import Paise, format_inr
from prahari.core.timeutil import IST, ensure_utc
from prahari.domain.holds import mask_account_number

_APPROVED = "APPROVED"


@dataclass(frozen=True, slots=True)
class RenderedNotice:
    """Result of rendering a versioned Jinja2 notice template."""

    template_id: str
    template_version: str
    template_sha256: str
    review_status: str
    language: str
    channel: str
    body: str


class NoticeRenderer:
    """Loads and renders `.j2` notice templates inside Jinja2 SandboxedEnvironment."""

    def __init__(self, templates_dir: Path | None = None) -> None:
        self._dir = templates_dir or resolve_config_path("notices")
        self._env = SandboxedEnvironment(
            undefined=StrictUndefined,
            autoescape=False,
            trim_blocks=True,
            lstrip_blocks=True,
        )

    def render(
        self,
        *,
        template_id: str,
        language: str = "en",
        channel: str = "IN_APP",
        context: dict[str, Any],
        allow_unreviewed: bool = False,
    ) -> RenderedNotice:
        """Render `<template_id>.<language>.<channel>.j2`.

        Falls back to the `en` source template when the locale is absent **or** its
        translation has not been approved: a customer must never receive a legal SOP
        notice in an unreviewed translation. ``allow_unreviewed=True`` is only for
        translation-review previews, never for customer delivery.
        """
        chosen_lang = language
        path = self._dir / f"{template_id}.{chosen_lang}.{channel}.j2"
        if not path.exists() and chosen_lang != "en":
            chosen_lang = "en"
            path = self._dir / f"{template_id}.en.{channel}.j2"
        if not path.exists():
            msg = f"Notice template not found: {template_id}.{language}.{channel}.j2"
            raise FileNotFoundError(msg)

        raw_bytes = path.read_bytes()
        version, review_status, body_tpl = _split_front_matter(raw_bytes.decode("utf-8"))
        if chosen_lang != "en" and review_status != _APPROVED and not allow_unreviewed:
            chosen_lang = "en"
            path = self._dir / f"{template_id}.en.{channel}.j2"
            raw_bytes = path.read_bytes()
            version, review_status, body_tpl = _split_front_matter(raw_bytes.decode("utf-8"))
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        rendered = self._env.from_string(body_tpl).render(**context).strip()
        return RenderedNotice(
            template_id=template_id,
            template_version=version,
            template_sha256=sha256,
            review_status=review_status,
            language=chosen_lang,
            channel=channel,
            body=rendered,
        )


_NO_REVIEW_RECORD = "NO_REVIEW_RECORD"


def _split_front_matter(text: str) -> tuple[str, str, str]:
    """Split `---` YAML front matter from the template body.

    Line endings are normalised first (a CRLF checkout must parse the same as LF). A template
    without a readable review record is never treated as APPROVED: it gets `NO_REVIEW_RECORD`,
    so a translation without one falls back to English instead of reaching a customer.
    """
    expected_parts = 2
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return "1.0.0", _NO_REVIEW_RECORD, text
    parts = text.split("\n---\n", 1)
    if len(parts) != expected_parts:
        return "1.0.0", _NO_REVIEW_RECORD, text
    meta_raw, body = parts
    meta = yaml.safe_load(meta_raw[4:]) or {}
    version = str(meta.get("version", "1.0.0"))
    review_status = str(meta.get("review_status", _NO_REVIEW_RECORD))
    return version, review_status, body


@dataclass(frozen=True, slots=True)
class HoldNoticeRenderInput:
    """Normalized variables used to render any RBI SOP hold notice."""

    template_id: str
    language: str
    hold_ref: str
    account_number: str
    amount_paise: int | None
    reasons: tuple[str, ...]
    nodal_officer: dict[str, Any]
    explanation_due_at: datetime | None = None
    decided_at: datetime | None = None
    auto_release_at: datetime | None = None
    max_expiry_at: datetime | None = None
    released_at: datetime | None = None
    explanation_window_days: int = 20
    ncrp_ack_ref: str | None = None
    authority: str = ""
    reference_no: str = ""


def format_ist_display(dt: datetime | None) -> str:
    """Format a UTC/aware datetime cleanly in Asia/Kolkata for notices."""
    if dt is None:
        return "N/A"
    return ensure_utc(dt).astimezone(IST).strftime("%Y-%m-%d %H:%M IST")


def format_nodal_officer_contact(officer: dict[str, Any]) -> str:
    """Render synthetic nodal officer contact block cleanly for notices."""
    name = str(officer.get("name", "Bank Nodal Officer (SOP)"))
    email = str(officer.get("email", "nodal@example.test"))
    phone = str(officer.get("phone", "+91-000-000-0000"))
    return f"{name} ({email}, {phone})"


def render_hold_notice(
    renderer: NoticeRenderer,
    *,
    params: HoldNoticeRenderInput,
    channel: str = "IN_APP",
) -> RenderedNotice:
    """Render an SOP hold lifecycle notice via Jinja2 SandboxedEnvironment."""
    amt_str = format_inr(Paise(params.amount_paise)) if params.amount_paise is not None else "Full Account"
    reasons_text = ", ".join(params.reasons) if params.reasons else "SUSPECTED_MULE_ACTIVITY"
    decided_ist = format_ist_display(params.decided_at)
    released_ist = format_ist_display(params.released_at)
    context: dict[str, Any] = {
        "hold_ref": params.hold_ref,
        "account_masked": mask_account_number(params.account_number),
        "amount_inr": amt_str,
        "amount_formatted": amt_str,
        "reason": reasons_text,
        "reasons_text": reasons_text,
        "explanation_window_days": params.explanation_window_days,
        "explanation_due_ist": format_ist_display(params.explanation_due_at),
        "decided_at_ist": decided_ist,
        "decided_ist": decided_ist,
        "released_at_ist": released_ist,
        "auto_release_ist": format_ist_display(params.auto_release_at),
        "max_expiry_ist": format_ist_display(params.max_expiry_at),
        "nodal_officer_contact": format_nodal_officer_contact(params.nodal_officer),
        "ncrp_ack_ref": params.ncrp_ack_ref or f"NCRP-SIM-{params.hold_ref[:8]}",
        "ncrp_note": "NCRP-CFCFRMS (1930)",
        "authority": params.authority,
        "reference_no": params.reference_no,
    }
    return renderer.render(
        template_id=params.template_id,
        language=params.language,
        channel=channel,
        context=context,
    )
