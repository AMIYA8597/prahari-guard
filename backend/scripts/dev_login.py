"""Fetch a local Supabase Auth JWT for a synthetic dev user."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv

LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Print a Supabase JWT for a local synthetic dev user.")
    parser.add_argument("email", help="Synthetic user email, e.g. analyst.prba@example.test")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[2]
    env_file = repo_root / "backend" / ".env"
    if env_file.exists():
        load_dotenv(env_file)

    supabase_url = os.environ.get("SUPABASE_URL", "http://127.0.0.1:54321")
    host = (urlparse(supabase_url).hostname or "").lower()
    if host not in LOCAL_HOSTS:
        sys.stderr.write(f"Refusing to run dev_login against non-local host {host!r}.\n")
        return 2

    anon_key = os.environ.get("LOCAL_SUPABASE_ANON_KEY", "").strip()
    if not anon_key:
        sys.stderr.write("Set LOCAL_SUPABASE_ANON_KEY from `supabase status`.\n")
        return 2

    password = os.environ.get("DEV_TEST_USER_PASSWORD", "PrahariLocalDev!2026")
    resp = httpx.post(
        f"{supabase_url.rstrip('/')}/auth/v1/token?grant_type=password",
        headers={"apikey": anon_key, "Content-Type": "application/json"},
        json={"email": args.email, "password": password},
        timeout=10.0,
    )
    resp.raise_for_status()
    sys.stdout.write(resp.json()["access_token"] + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
