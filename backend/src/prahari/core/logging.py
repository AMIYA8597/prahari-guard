"""Structured JSON logging with mandatory PII redaction."""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import MutableMapping
from contextvars import ContextVar
from typing import Any

import structlog

from prahari.core.metrics import SECURITY_EVENTS_TOTAL

_request_id_var: ContextVar[str | None] = ContextVar("prahari_request_id", default=None)
_tenant_code_var: ContextVar[str | None] = ContextVar("prahari_tenant_code", default=None)
_principal_type_var: ContextVar[str | None] = ContextVar("prahari_principal_type", default=None)

SENSITIVE_FIELD_NAMES = frozenset(
    {
        "mobile",
        "phone",
        "contact_mobile",
        "email",
        "full_name",
        "contact_name",
        "name",
        "account_number",
        "vpa",
        "payee_vpa",
        "narrative",
        "justification",
        "explanation",
        "password",
        "secret",
        "signing_secret",
        "api_key",
        "token",
        "authorization",
        "access_token",
        "refresh_token",
        "jwt",
        "bearer",
        "cookie",
        "signing_secret_b64",
        "api_key_pepper",
        "pii_encryption_keys",
        "pan",
        "aadhaar",
        "x-api-key",
        "x-prahari-signature",
    }
)

_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\b")
_PRK_RE = re.compile(r"\bprk_(?:live|test)_[a-z0-9]{8}_[A-Za-z0-9]{16,}\b")
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._\-+/=]{12,}\b", re.I)
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_VPA_RE = re.compile(r"\b[a-zA-Z0-9.\-_]{2,256}@[a-zA-Z][a-zA-Z0-9]{1,63}\b")
_MOBILE_RE = re.compile(r"(?<!\d)(?:\+?91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)")
_LONG_DIGITS_RE = re.compile(r"(?<!\d)\d{9,18}(?!\d)")


def bind_log_context(
    *,
    request_id: str | None = None,
    tenant_code: str | None = None,
    principal_type: str | None = None,
) -> None:
    """Bind request-scoped metadata into structlog contextvars."""
    if request_id is not None:
        _request_id_var.set(request_id)
    if tenant_code is not None:
        _tenant_code_var.set(tenant_code)
    if principal_type is not None:
        _principal_type_var.set(principal_type)


def clear_log_context() -> None:
    """Clear request-scoped log contextvars."""
    _request_id_var.set(None)
    _tenant_code_var.set(None)
    _principal_type_var.set(None)


def redact_text(value: str) -> str:
    """Redact credentials, tokens, PANs, emails, VPAs, mobiles, and long digits from free text."""
    redacted = _JWT_RE.sub("[REDACTED_JWT]", value)
    redacted = _PRK_RE.sub("[REDACTED_API_KEY]", redacted)
    redacted = _BEARER_RE.sub("Bearer [REDACTED_TOKEN]", redacted)
    redacted = _PAN_RE.sub("[REDACTED_PAN]", redacted)
    redacted = _EMAIL_RE.sub("[REDACTED_EMAIL]", redacted)
    redacted = _VPA_RE.sub("[REDACTED_VPA]", redacted)
    redacted = _MOBILE_RE.sub("[REDACTED_MOBILE]", redacted)
    return _LONG_DIGITS_RE.sub("[REDACTED_DIGITS]", redacted)


def _redact_value(val: Any) -> Any:
    if isinstance(val, str):
        return redact_text(val)
    if isinstance(val, dict):
        return {
            k: (
                "[REDACTED]"
                if isinstance(k, str) and k.lower() in SENSITIVE_FIELD_NAMES
                else _redact_value(v)
            )
            for k, v in val.items()
        }
    if isinstance(val, list):
        return [_redact_value(item) for item in val]
    if isinstance(val, tuple):
        return tuple(_redact_value(item) for item in val)
    return val


def _inject_context(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    req_id = _request_id_var.get()
    if req_id is not None and "request_id" not in event_dict:
        event_dict["request_id"] = req_id
    tenant_code = _tenant_code_var.get()
    if tenant_code is not None and "tenant_code" not in event_dict:
        event_dict["tenant_code"] = tenant_code
    principal_type = _principal_type_var.get()
    if principal_type is not None and "principal_type" not in event_dict:
        event_dict["principal_type"] = principal_type
    return event_dict


def redact_pii_processor(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """Structlog processor that redacts PII by field name and regex across the entire log record."""
    for key in list(event_dict.keys()):
        if key.lower() in SENSITIVE_FIELD_NAMES:
            event_dict[key] = "[REDACTED]"
        else:
            event_dict[key] = _redact_value(event_dict[key])
    return event_dict


def configure_logging(level: str = "INFO") -> None:
    """Configure structlog JSON logging with PII redaction running last."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=numeric_level,
        force=True,
    )
    structlog.configure(
        processors=[
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True, key="ts"),
            _inject_context,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            redact_pii_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str) -> Any:
    """Return a configured structlog logger."""
    return structlog.get_logger(name)


def emit_security_event(
    event: str,
    *,
    outcome: str,
    severity: str = "warning",
    **fields: Any,
) -> None:
    """Emit a structured redacted security monitoring event and increment Prometheus counter."""
    SECURITY_EVENTS_TOTAL.labels(event=event, outcome=outcome).inc()
    logger = get_logger("prahari.security")
    log_fn = getattr(logger, severity, logger.warning)
    log_fn(event, outcome=outcome, **fields)
