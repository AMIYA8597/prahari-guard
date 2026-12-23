"""Create local synthetic Supabase Auth users and bind their tenant memberships."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlparse
from uuid import UUID

import asyncpg  # type: ignore[import-untyped]  # asyncpg lacks py.typed stubs
import httpx
from dotenv import load_dotenv

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_LOCAL_ADMIN_DB = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"  # pragma: allowlist secret

DEV_USERS: tuple[tuple[str, str, str, str], ...] = (
    ("analyst.prba@example.test", "PRBA", "ANALYST", "Aarav Analyst (Synthetic)"),
    ("nodal.prba@example.test", "PRBA", "NODAL_OFFICER", "Neha Nodal (Synthetic)"),
    ("compliance.prba@example.test", "PRBA", "COMPLIANCE_OFFICER", "Charu Compliance (Synthetic)"),
    ("admin.prba@example.test", "PRBA", "BANK_ADMIN", "Bhaskar Admin (Synthetic)"),
    ("operator.hub@example.test", "PRHUB", "CONSORTIUM_OPERATOR", "Omkar Hub (Synthetic)"),
    ("admin.platform@example.test", "PLATFORM", "PLATFORM_ADMIN", "Prakash Platform (Synthetic)"),
)


async def _ensure_users_and_memberships(
    *,
    supabase_url: str,
    service_role_key: str,
    password: str,
    db_url: str,
) -> None:
    headers = {
        "apikey": service_role_key,
        "Authorization": f"Bearer {service_role_key}",
        "Content-Type": "application/json",
    }
    conn = await asyncpg.connect(db_url)
    try:
        async with httpx.AsyncClient(base_url=supabase_url.rstrip("/"), timeout=10.0) as client:
            for email, tenant_code, role, display_name in DEV_USERS:
                resp = await client.post(
                    "/auth/v1/admin/users",
                    headers=headers,
                    json={"email": email, "password": password, "email_confirm": True},
                )
                if resp.status_code in (200, 201):
                    user_id = UUID(resp.json()["id"])
                else:
                    list_resp = await client.get("/auth/v1/admin/users", headers=headers)
                    list_resp.raise_for_status()
                    users = list_resp.json().get("users", [])
                    match = next((u for u in users if u.get("email") == email), None)
                    if match is None:
                        resp.raise_for_status()
                        msg = f"Failed to provision Auth user {email}"
                        raise RuntimeError(msg)
                    user_id = UUID(match["id"])

                tenant_id = await conn.fetchval(
                    "select id from prahari.tenants where code = $1",
                    tenant_code,
                )
                if tenant_id is None:
                    msg = f"Seed tenant {tenant_code} not found; run poe db-reset first."
                    raise RuntimeError(msg)
                await conn.execute(
                    """
                    insert into prahari.memberships (tenant_id, user_id, role, display_name, active)
                    values ($1, $2, $3, $4, true)
                    on conflict (tenant_id, user_id, role) do update
                    set display_name = excluded.display_name, active = true
                    """,
                    tenant_id,
                    user_id,
                    role,
                    display_name,
                )
                sys.stdout.write(f"Provisioned {email} -> {tenant_code}:{role}\n")
    finally:
        await conn.close()


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    env_file = repo_root / "backend" / ".env"
    if env_file.exists():
        load_dotenv(env_file)

    supabase_url = os.environ.get("SUPABASE_URL", "http://127.0.0.1:54321")
    host = (urlparse(supabase_url).hostname or "").lower()
    if host not in LOCAL_HOSTS:
        sys.stderr.write(f"Refusing to run dev_create_users against non-local host {host!r}.\n")
        return 2

    service_key = os.environ.get("LOCAL_SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not service_key:
        sys.stderr.write("Set LOCAL_SUPABASE_SERVICE_ROLE_KEY from `supabase status`.\n")
        return 2

    password = os.environ.get("DEV_TEST_USER_PASSWORD", "PrahariLocalDev!2026")
    db_url = (os.environ.get("TEST_DATABASE_URL") or DEFAULT_LOCAL_ADMIN_DB).replace(
        "postgresql+asyncpg://", "postgresql://"
    )
    db_host = (urlparse(db_url).hostname or "").lower()
    if db_host not in LOCAL_HOSTS:
        sys.stderr.write(f"Refusing to write memberships to non-local database host {db_host!r}.\n")
        return 2
    asyncio.run(
        _ensure_users_and_memberships(
            supabase_url=supabase_url,
            service_role_key=service_key,
            password=password,
            db_url=db_url,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
