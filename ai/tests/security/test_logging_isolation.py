"""Importing the AI package must not replace the host's structlog configuration (R13)."""

from __future__ import annotations

import importlib
from collections.abc import MutableMapping
from typing import Any

import structlog


def _sentinel_redactor(
    _logger: Any, _method: str, event: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    return event


def test_ai_loggers_keep_the_backend_redaction_pipeline() -> None:
    original = structlog.get_config()
    try:
        structlog.configure(processors=[_sentinel_redactor, structlog.processors.JSONRenderer()])
        import ai.inference.fallback
        import ai.investigator.llm
        from ai.reproducibility import get_ai_logger

        importlib.reload(ai.inference.fallback)
        importlib.reload(ai.investigator.llm)
        get_ai_logger("prahari.ai.test")
        assert structlog.get_config()["processors"][0] is _sentinel_redactor
    finally:
        structlog.configure(**original)
