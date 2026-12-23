"""Operator scripts must never put repo-published passwords on, or write to, a remote DB (R29)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"_script_{name}", SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def no_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("PRAHARI_API_DB_PASSWORD", "PRAHARI_WORKER_DB_PASSWORD", "PRAHARI_READONLY_DB_PASSWORD"):
        monkeypatch.delenv(var, raising=False)


@pytest.mark.usefixtures("no_dotenv")
def test_remote_role_passwords_never_fall_back_to_repo_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load("set_db_role_passwords")
    applied: list[Any] = []
    monkeypatch.setattr(mod, "load_dotenv", lambda *_a, **_k: None)
    monkeypatch.setattr(mod, "_apply", lambda *a: applied.append(a))
    monkeypatch.setattr(mod.asyncio, "run", lambda coro: coro)
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://postgres:x@db.example.test:5432/postgres")
    monkeypatch.setattr(
        sys, "argv", ["set_db_role_passwords.py", "--remote", "--i-understand-this-changes-a-remote-db"]
    )
    assert mod.main() == 2
    assert applied == []

    monkeypatch.setenv("PRAHARI_API_DB_PASSWORD", "short")
    monkeypatch.setenv("PRAHARI_WORKER_DB_PASSWORD", "w" * 32)
    assert mod.main() == 2
    assert applied == []

    monkeypatch.setenv("PRAHARI_API_DB_PASSWORD", "a" * 32)
    assert mod.main() == 0
    assert applied[0][1:3] == ("a" * 32, "w" * 32)


@pytest.mark.usefixtures("no_dotenv")
def test_local_role_passwords_keep_dev_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load("set_db_role_passwords")
    applied: list[Any] = []
    monkeypatch.setattr(mod, "load_dotenv", lambda *_a, **_k: None)
    monkeypatch.setattr(mod, "_apply", lambda *a: applied.append(a))
    monkeypatch.setattr(mod.asyncio, "run", lambda coro: coro)
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://postgres:x@127.0.0.1:54322/postgres")
    monkeypatch.setattr(sys, "argv", ["set_db_role_passwords.py"])
    assert mod.main() == 0
    assert applied[0][1:3] == ("prahari_api_local_dev", "prahari_worker_local_dev")


def test_dev_create_users_refuses_a_remote_database(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load("dev_create_users")
    called: list[Any] = []
    monkeypatch.setattr(mod, "load_dotenv", lambda *_a, **_k: None)
    monkeypatch.setattr(mod.asyncio, "run", called.append)
    monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:54321")
    monkeypatch.setenv("LOCAL_SUPABASE_SERVICE_ROLE_KEY", "local-test-key")  # pragma: allowlist secret
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql+asyncpg://postgres:x@db.example.test:5432/postgres")
    monkeypatch.setattr(sys, "argv", ["dev_create_users.py"])
    assert mod.main() == 2
    assert called == []
