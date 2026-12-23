"""Configure LOGIN and passwords for dedicated Postgres app roles."""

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
MIN_REMOTE_PASSWORD_LEN = 24
DEFAULT_LOCAL_ADMIN_URL = (
    "postgresql://postgres:postgres@127.0.0.1:54322/postgres"  # pragma: allowlist secret
)


def _quote_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _resolve_admin_url() -> str:
    raw = os.environ.get("TEST_DATABASE_URL") or DEFAULT_LOCAL_ADMIN_URL
    return raw.replace("postgresql+asyncpg://", "postgresql://")


async def _apply(
    admin_url: str,
    api_password: str,
    worker_password: str,
    readonly_password: str | None,
) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        await conn.execute(f"alter role prahari_api with login password {_quote_literal(api_password)}")
        await conn.execute(f"alter role prahari_worker with login password {_quote_literal(worker_password)}")
        if readonly_password:
            await conn.execute(
                f"alter role prahari_readonly with login password {_quote_literal(readonly_password)}"
            )
    finally:
        await conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Set LOGIN passwords for prahari Postgres roles.")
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
            f"Refusing to alter roles on non-local host {host!r} without "
            "--remote --i-understand-this-changes-a-remote-db.\n"
        )
        return 2

    api_pw = os.environ.get("PRAHARI_API_DB_PASSWORD", "").strip()
    worker_pw = os.environ.get("PRAHARI_WORKER_DB_PASSWORD", "").strip()
    if host not in LOCAL_HOSTS:
        # Never give remote app roles a password that is published in this repository.
        if len(api_pw) < MIN_REMOTE_PASSWORD_LEN or len(worker_pw) < MIN_REMOTE_PASSWORD_LEN:
            sys.stderr.write(
                "Remote role passwords must come from PRAHARI_API_DB_PASSWORD and "
                f"PRAHARI_WORKER_DB_PASSWORD (at least {MIN_REMOTE_PASSWORD_LEN} characters each).\n"
            )
            return 2
    else:
        api_pw = api_pw or "prahari_api_local_dev"
        worker_pw = worker_pw or "prahari_worker_local_dev"
    ro_pw = os.environ.get("PRAHARI_READONLY_DB_PASSWORD")

    asyncio.run(_apply(admin_url, api_pw, worker_pw, ro_pw))
    sys.stdout.write("Updated Postgres login passwords for prahari_api and prahari_worker.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
