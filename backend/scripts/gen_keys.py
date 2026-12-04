"""Generate fresh 32-byte base64 cryptographic keys for local .env setup."""

from __future__ import annotations

import base64
import json
import secrets
import sys


def _b64_32() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode("ascii")


def main() -> int:
    pii_keys = json.dumps({"k1": _b64_32()}, separators=(",", ":"))
    consortium_keys = json.dumps({"c1": _b64_32()}, separators=(",", ":"))
    lines = [
        f"PII_ENCRYPTION_KEYS={pii_keys}",
        "PII_ACTIVE_KID=k1",
        f"BLIND_INDEX_KEY={_b64_32()}",
        f"CONSORTIUM_HMAC_KEYS={consortium_keys}",
        "CONSORTIUM_ACTIVE_KID=c1",
        f"API_KEY_PEPPER={_b64_32()}",
        f"CURSOR_SIGNING_KEY={_b64_32()}",
        f"TICK_SECRET={_b64_32()}",
        f"METRICS_TOKEN={secrets.token_urlsafe(24)}",
        f"PRAHARI_API_DB_PASSWORD={secrets.token_urlsafe(18)}",
        f"PRAHARI_WORKER_DB_PASSWORD={secrets.token_urlsafe(18)}",
    ]
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
