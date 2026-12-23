"""Port for rendering versioned customer-facing notice templates (config/notices/*.j2)."""

from __future__ import annotations

from typing import Any, Protocol


class RenderedText(Protocol):
    """The parts of a rendered notice an application service needs."""

    @property
    def template_id(self) -> str: ...

    @property
    def language(self) -> str: ...

    @property
    def template_version(self) -> str: ...

    @property
    def template_sha256(self) -> str: ...

    @property
    def body(self) -> str: ...


class NoticeRendererPort(Protocol):
    """Renders `<template_id>.<language>.<channel>.j2`, falling back to reviewed English text."""

    def render(
        self,
        *,
        template_id: str,
        language: str = "en",
        channel: str = "IN_APP",
        context: dict[str, Any],
        allow_unreviewed: bool = False,
    ) -> RenderedText: ...
