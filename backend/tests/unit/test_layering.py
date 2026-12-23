"""Hexagonal layering guard (R17, P4 item 29): inner layers never import the HTTP layer."""

from __future__ import annotations

import ast
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "src" / "prahari"
_INNER = ("domain", "application", "ports", "adapters")


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.append(node.module)
        elif isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
    return found


def test_inner_layers_do_not_import_the_api_layer() -> None:
    offenders = [
        f"{py.relative_to(_SRC)} -> {mod}"
        for layer in _INNER
        for py in (_SRC / layer).rglob("*.py")
        for mod in _imports(py)
        if mod == "prahari.api" or mod.startswith("prahari.api.")
    ]
    assert offenders == []


def test_domain_is_pure() -> None:
    forbidden = ("fastapi", "sqlalchemy", "httpx", "redis", "asyncpg", "starlette")
    offenders = [
        f"{py.relative_to(_SRC)} -> {mod}"
        for py in (_SRC / "domain").rglob("*.py")
        for mod in _imports(py)
        if mod.split(".")[0] in forbidden or mod.startswith("prahari.adapters")
    ]
    assert offenders == []


def test_application_and_ports_never_import_adapters() -> None:
    """Use cases reach infrastructure only through ports; composition roots wire the adapters."""
    offenders = [
        f"{py.relative_to(_SRC)} -> {mod}"
        for layer in ("application", "ports")
        for py in (_SRC / layer).rglob("*.py")
        for mod in _imports(py)
        if mod == "prahari.adapters" or mod.startswith("prahari.adapters.")
    ]
    assert offenders == []
