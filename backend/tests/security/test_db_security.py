"""Milestone 2 database security & tenant-isolation verification tests (offline SQL + crypto AAD)."""

from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

import pytest

from prahari.adapters.db import tables
from prahari.core.crypto import AesGcmKeyring, CryptoTamperError
from tests.conftest import make_test_settings

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"
BACKEND_SRC = REPO_ROOT / "backend" / "src"


def _all_migration_sql() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS_DIR.glob("*.sql")))


def test_every_prahari_table_has_rls_and_force_rls_in_migrations() -> None:
    """SEC-008: Verify every table in prahari schema enables and forces Row-Level Security."""
    sql = _all_migration_sql()
    all_tables = {tbl.name for tbl in tables.metadata.tables.values()}

    # Collect tables enabled via direct statements or foreach array loops
    enabled_direct = set(re.findall(r"alter table prahari\.([a-z_]+)\s+enable row level security", sql))
    forced_direct = set(re.findall(r"alter table prahari\.([a-z_]+)\s+force row level security", sql))

    array_blocks = re.findall(r"array\[(.*?)\]", sql, flags=re.DOTALL)
    loop_tables: set[str] = set()
    for blk in array_blocks:
        loop_tables.update(re.findall(r"'([a-z_]+)'", blk))

    enabled_all = enabled_direct | loop_tables
    forced_all = forced_direct | loop_tables

    missing_enable = all_tables - enabled_all
    missing_force = all_tables - forced_all
    assert not missing_enable, f"Tables missing ENABLE ROW LEVEL SECURITY: {sorted(missing_enable)}"
    assert not missing_force, f"Tables missing FORCE ROW LEVEL SECURITY: {sorted(missing_force)}"


def test_no_public_or_supabase_client_grants_in_migrations() -> None:
    """Verify anon, authenticated, and public are never granted schema or table access in prahari."""
    sql = _all_migration_sql().lower()
    assert "revoke all on schema prahari from public" in sql
    assert "revoke all on schema prahari from anon, authenticated" in sql
    forbidden_grant = re.search(
        r"grant\s+(?:select|insert|update|delete|all)\s+on\s+.*?prahari\..*?to\s+(?:anon|authenticated|public)\b",
        sql,
    )
    assert forbidden_grant is None, f"Forbidden client grant found: {forbidden_grant}"


def test_security_definer_functions_pin_search_path() -> None:
    """Verify every SECURITY DEFINER function pins `set search_path = ''` against search_path hijacking."""
    sql = _all_migration_sql()
    matches = list(re.finditer(r"security definer", sql, flags=re.IGNORECASE))
    assert matches, "Expected security definer functions in migrations"
    for m in matches:
        window = sql[max(0, m.start() - 40) : m.end() + 80].lower()
        assert "set search_path = ''" in window, f"SECURITY DEFINER missing search_path='': {window}"


def test_no_fstring_sql_in_backend_src() -> None:
    """Verify zero interpolated f-string SQL calls (`text(f...)` / `execute(f...)`) in backend/src."""
    bad_hits: list[str] = []
    for py_file in BACKEND_SRC.rglob("*.py"):
        txt = py_file.read_text(encoding="utf-8")
        for idx, line in enumerate(txt.splitlines(), start=1):
            if re.search(r"\b(?:text|execute)\(\s*f['\"]", line):
                bad_hits.append(f"{py_file}:{idx}: {line.strip()}")
    assert not bad_hits, f"Unsafe f-string SQL found: {bad_hits}"


def test_aad_bound_encryption_prevents_cross_tenant_ciphertext_swap() -> None:
    """SEC-008: Ciphertext encrypted with Tenant A AAD fails decryption under Tenant B AAD."""
    settings = make_test_settings()
    keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
    tenant_a = str(uuid4()).encode("utf-8")
    tenant_b = str(uuid4()).encode("utf-8")

    ct = keyring.encrypt("Sensitive customer explanation text", aad=tenant_a)
    assert keyring.decrypt_text(ct, aad=tenant_a) == "Sensitive customer explanation text"
    with pytest.raises(CryptoTamperError):
        keyring.decrypt_text(ct, aad=tenant_b)
    with pytest.raises(CryptoTamperError):
        keyring.decrypt_text(ct)
