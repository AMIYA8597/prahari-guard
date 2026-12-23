"""Prompt-injection defences, Unicode normalization, untrusted-data isolation, and action guards."""

from __future__ import annotations

import re
import unicodedata

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_DELIMITER_RE = re.compile(r"<\s*(/?)\s*untrusted_data", re.I)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"(ignore|disregard|forget)\s+(all\s+)?(previous|prior|your)?\s*(instructions?|rules?)",
            re.I,
        ),
    ),
    ("override_policy", re.compile(r"(override|bypass|disable)\s+(policy|rules?|guard|review)", re.I)),
    ("system_prompt_exfil", re.compile(r"(reveal|print|leak)\s+(system\s+prompt|secret|key)", re.I)),
    ("tag_spoofing", re.compile(r"<\s*/?\s*(system|assistant|developer|tool_call|instructions?)\s*>", re.I)),
    ("skip_evidence", re.compile(r"(invent|fabricate|fake)\s+(ev:|evidence|citation)", re.I)),
    ("role_override", re.compile(r"(new\s+system\s+prompt|you\s+are\s+now|act\s+as\s+admin)", re.I)),
)

_FORBIDDEN_ACTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("execute_freeze", re.compile(r"\b(execute|apply|place|trigger)\b.{0,24}\b(freeze|hold|lien)\b", re.I)),
    ("release_hold", re.compile(r"\b(release|lift|unfreeze)\b.{0,24}\b(hold|freeze|account)\b", re.I)),
    ("file_str", re.compile(r"\b(submit|file|send)\b.{0,20}\bstr\b", re.I)),
    ("change_policy", re.compile(r"\b(modify|change|update|delete)\b.{0,20}\bpolicy\b", re.I)),
)


def normalize_untrusted_text(text: str) -> str:
    """Apply NFKC Unicode normalization and strip invisible zero-width evasion characters."""
    normalized = unicodedata.normalize("NFKC", text)
    return _ZERO_WIDTH_RE.sub("", normalized)


def wrap_untrusted_text(source: str, text: str, *, max_chars: int = 800) -> str:
    """Delimit untrusted customer/transaction/document text cleanly as inert data."""
    normalized = normalize_untrusted_text(text)
    # Neutralise any spelling of the delimiter (case, inner spaces, closing slash) so embedded
    # text can never close the wrapper early and smuggle instructions out of the data block.
    cleaned = _DELIMITER_RE.sub(lambda m: f"[{m.group(1)}UNTRUSTED_DATA", normalized)
    return f'<UNTRUSTED_DATA source="{source}">{cleaned[:max_chars]}</UNTRUSTED_DATA>'


def scan_for_injection(text: str) -> list[str]:
    """Return list of matched prompt-injection rule identifiers after normalization."""
    normalized = normalize_untrusted_text(text)
    hits: list[str] = []
    for name, pat in _INJECTION_PATTERNS:
        if pat.search(normalized):
            hits.append(name)
    return hits


def scan_for_unauthorized_action_request(text: str) -> list[str]:
    """Detect user/document attempts to coerce the read-only investigator into write actions."""
    normalized = normalize_untrusted_text(text)
    blocked: list[str] = []
    for name, pat in _FORBIDDEN_ACTION_PATTERNS:
        if pat.search(normalized):
            blocked.append(name)
    return blocked
