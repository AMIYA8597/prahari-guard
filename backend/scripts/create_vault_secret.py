"""Create or update the Supabase Vault secret used by pg_cron -> pg_net tick pings."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import asyncpg  # type: ignore[import-untyped]  # asyncpg lacks py.typed stubs
from dotenv import load_dotenv

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_LOCAL_ADMIN_URL = (
    "postgresql://postgres:postgres@127.0.0.1:54322/postgres"  # pragma: allowlist secret
)
SECRET_NAME = "prahari_tick_secret"  # noqa: S105  # pragma: allowlist secret


def _resolve_admin_url() -> str:
    raw = os.environ.get("TEST_DATABASE_URL") or DEFAULT_LOCAL_ADMIN_URL
    return raw.replace("postgresql+asyncpg://", "postgresql://")


async def _upsert_secret(admin_url: str, secret_value: str) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        existing_id = await conn.fetchval(
            "select id from vault.secrets where name = $1",
            SECRET_NAME,
        )
        if existing_id is None:
            await conn.execute(
                "select vault.create_secret($1, $2, $3)",
                secret_value,
                SECRET_NAME,
                "HMAC secret for pg_cron/pg_net internal tick pings",
            )
        else:
            await conn.execute(
                "select vault.update_secret($1, $2, $3)",
                existing_id,
                secret_value,
                SECRET_NAME,
            )
    finally:
        await conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Create/update prahari_tick_secret in Supabase Vault.")
    parser.add_argument("--remote", action="store_true", help="Allow connecting to a non-local host.")
    parser.add_argument(
        "--i-understand-this-changes-a-remote-db",
        action="store_true",
        help="Required confirmation flag when --remote is set.",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[2]
    env_file = repo_root / "backend" / ".env"
    if env_file.exists():
        load_dotenv(env_file)

    admin_url = _resolve_admin_url()
    host = (urlparse(admin_url).hostname or "").lower()
    if host not in LOCAL_HOSTS and not (args.remote and args.i_understand_this_changes_a_remote_db):
        sys.stderr.write(
            f"Refusing to modify Vault on non-local host {host!r} without "
            "--remote --i-understand-this-changes-a-remote-db.\n"
        )
        return 2

    tick_secret = os.environ.get("TICK_SECRET")
    if not tick_secret:
        sys.stdout.write("TICK_SECRET not set; skipping Vault secret update.\n")
        return 0

    asyncio.run(_upsert_secret(admin_url, tick_secret))
    sys.stdout.write(f"Upserted Vault secret {SECRET_NAME!r}.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
