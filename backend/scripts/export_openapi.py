"""Export FastAPI OpenAPI schema to docs/openapi.json deterministically."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

from pydantic import SecretStr

from prahari.main import create_app
from prahari.settings import Settings


def _dummy_b64_key(fill: int) -> str:
    return base64.b64encode(bytes([fill]) * 32).decode("ascii")


def main() -> int:
    settings = Settings(
        ENV="test",
        PII_ENCRYPTION_KEYS=SecretStr(json.dumps({"k1": _dummy_b64_key(1)})),
        PII_ACTIVE_KID="k1",
        BLIND_INDEX_KEY=SecretStr(_dummy_b64_key(2)),
        CONSORTIUM_HMAC_KEYS=SecretStr(json.dumps({"c1": _dummy_b64_key(3)})),
        CONSORTIUM_ACTIVE_KID="c1",
        API_KEY_PEPPER=SecretStr(_dummy_b64_key(4)),
        CURSOR_SIGNING_KEY=SecretStr(_dummy_b64_key(5)),
        TICK_SECRET=SecretStr(_dummy_b64_key(6)),
        METRICS_TOKEN=SecretStr("openapi_export_metrics_token"),
    )
    app = create_app(settings)
    schema = app.openapi()

    repo_root = Path(__file__).resolve().parents[2]
    out_path = repo_root / "docs" / "openapi.json"
    out_path.write_bytes((json.dumps(schema, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    sys.stdout.write(f"Exported OpenAPI schema to {out_path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
