"""Apply ordered supabase/migrations/*.sql and seed.sql against a standalone Postgres 16/18 DB."""

from __future__ import annotations

import asyncio
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

import asyncpg  # type: ignore[import-untyped]  # asyncpg lacks py.typed stubs

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"  # pragma: allowlist secret

_BOOTSTRAP_SQL = """
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE SCHEMA IF NOT EXISTS vault;
CREATE SCHEMA IF NOT EXISTS supabase_migrations;
CREATE TABLE IF NOT EXISTS supabase_migrations.schema_migrations (
    version text PRIMARY KEY,
    statements text[],
    name text
);
CREATE TABLE IF NOT EXISTS vault.secrets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text UNIQUE,
    secret text
);
CREATE OR REPLACE VIEW vault.decrypted_secrets AS
    SELECT id, name, secret AS decrypted_secret FROM vault.secrets;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        CREATE ROLE anon NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        CREATE ROLE authenticated NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'service_role') THEN
        CREATE ROLE service_role NOLOGIN;
    END IF;
END $$;
"""


def _filter_supabase_extensions(sql: str) -> str:
    lines: list[str] = []
    for line in sql.splitlines():
        if re.search(r"create\s+extension\s+if\s+not\s+exists\s+(pg_cron|pg_net)", line, re.I):
            continue
        if re.search(r"^select\s+cron\.schedule\(", line.strip(), re.I):
            continue
        lines.append(line)
    return "\n".join(lines)


async def apply_all(admin_url: str, repo_root: Path, *, with_seed: bool = True) -> list[str]:
    host = (urlparse(admin_url).hostname or "").lower()
    if host not in LOCAL_HOSTS:
        msg = f"Refusing standalone migration run on non-local host {host!r}"
        raise ValueError(msg)

    conn = await asyncpg.connect(admin_url)
    applied_now: list[str] = []
    try:
        await conn.execute(_BOOTSTRAP_SQL)
        rows = await conn.fetch("SELECT version FROM supabase_migrations.schema_migrations")
        already = {str(row["version"]) for row in rows}
        migrations = sorted((repo_root / "supabase" / "migrations").glob("*.sql"))
        for mig in migrations:
            ver = mig.name.split("_", 1)[0]
            if ver in already:
                continue
            filtered = _filter_supabase_extensions(mig.read_text(encoding="utf-8"))
            async with conn.transaction():
                await conn.execute(filtered)
                await conn.execute(
                    "INSERT INTO supabase_migrations.schema_migrations(version, name) "
                    "VALUES ($1, $2) ON CONFLICT DO NOTHING",
                    ver,
                    mig.name,
                )
            applied_now.append(mig.name)

        if with_seed:
            seed_path = repo_root / "supabase" / "seed.sql"
            if seed_path.exists():
                await conn.execute(seed_path.read_text(encoding="utf-8"))
    finally:
        await conn.close()
    return applied_now


def main() -> int:
    raw = os.environ.get("TEST_DATABASE_URL") or DEFAULT_URL
    admin_url = raw.replace("postgresql+asyncpg://", "postgresql://")
    repo_root = Path(__file__).resolve().parents[2]
    applied = asyncio.run(apply_all(admin_url, repo_root))
    sys.stdout.write(f"Applied {len(applied)} standalone migrations; database ready.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
