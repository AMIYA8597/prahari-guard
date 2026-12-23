"""Live HTTP performance & headless Locust load benchmark against ephemeral FastAPI server."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path
from time import perf_counter
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
import uvicorn
from pydantic import SecretStr

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend" / "src"))
sys.path.insert(0, str(REPO_ROOT / "backend"))

from tests.factories.auth_fakes import FakeAuthRepository, FakeIdempotencyStore, FakeNonceStore  # noqa: E402
from tests.factories.cases_fakes import InMemoryCasesRepository  # noqa: E402
from tests.factories.dashboard_fakes import InMemoryDashboardRepository  # noqa: E402
from tests.factories.holds_fakes import InMemoryHoldsRepository  # noqa: E402
from tests.factories.investigator_fakes import InMemoryInvestigatorRepository  # noqa: E402
from tests.factories.payments_fakes import InMemoryPaymentsRepository  # noqa: E402
from tests.factories.trace_fakes import InMemoryTraceRepository  # noqa: E402

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter  # noqa: E402
from prahari.adapters.auth.token_revocation import InMemoryTokenRevocationStore  # noqa: E402
from prahari.adapters.features.memory import InMemoryFeatureStore  # noqa: E402
from prahari.api.security import JwksVerifier  # noqa: E402
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client  # noqa: E402
from prahari.core.clock import SystemClock  # noqa: E402
from prahari.core.crypto import AesGcmKeyring, BlindIndexer  # noqa: E402
from prahari.domain.authz import BANK_MACHINE_SCOPES  # noqa: E402
from prahari.domain.enums import ApiClientStatus, IdentifierType, Role, TenantKind  # noqa: E402
from prahari.main import create_app  # noqa: E402
from prahari.ports.auth import ApiClientAuthRecord, ApiClientSummary, UpsertMembershipCmd  # noqa: E402
from prahari.settings import Settings  # noqa: E402


def _b64(fill: int) -> str:
    import base64

    return base64.b64encode(bytes([fill]) * 32).decode("ascii")


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 3)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run live HTTP & Locust baseline benchmark.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "evidence",
        help="Directory to write benchmark JSON and Locust CSV outputs.",
    )
    args = parser.parse_args()
    clock = SystemClock()
    now = clock.now()
    secret_str = "perf-load-hs256-secret-32-bytes-minimum!"  # noqa: S105  # pragma: allowlist secret
    settings = Settings(
        ENV="demo",
        LOG_LEVEL="WARNING",
        SUPABASE_JWT_SECRET=SecretStr(secret_str),
        RATE_LIMIT_PREAUTH_PER_SEC=5000,
        RATE_LIMIT_DEFAULT_PER_SEC=5000,
        RATE_LIMIT_SCORE_PER_SEC=10000,
        PII_ENCRYPTION_KEYS=SecretStr(json.dumps({"k1": _b64(1)})),
        PII_ACTIVE_KID="k1",
        BLIND_INDEX_KEY=SecretStr(_b64(3)),
        CONSORTIUM_HMAC_KEYS=SecretStr(json.dumps({"c1": _b64(4)})),
        CONSORTIUM_ACTIVE_KID="c1",
        API_KEY_PEPPER=SecretStr(_b64(6)),
        CURSOR_SIGNING_KEY=SecretStr(_b64(7)),
        TICK_SECRET=SecretStr(_b64(8)),
        METRICS_TOKEN=SecretStr("perf_metrics_token_value_12345"),
        RUN_INPROCESS_WORKER=False,
    )
    tid = UUID("01930000-0000-7000-8000-000000000011")
    admin_uid = UUID("01930000-0000-7000-8000-000000000104")
    auth_repo = FakeAuthRepository()
    auth_repo.register_tenant(tid, "PRBA", TenantKind.BANK)

    ascii_signing_secret = "prahari-load-hmac-secret-32-byt!"  # noqa: S105  # pragma: allowlist secret

    async def _prep() -> tuple[object, str, str]:
        await auth_repo.upsert_membership(
            UpsertMembershipCmd(
                tenant_id=tid,
                user_id=admin_uid,
                role=Role.BANK_ADMIN,
                display_name="Load Admin",
                active=True,
                created_at=now,
                changed_by=str(admin_uid),
            )
        )
        issued = await issue_api_client(
            repo=auth_repo,
            settings=settings,
            clock=clock,
            params=IssueApiClientInput(
                tenant_id=tid,
                name="load-runner",
                scopes=sorted(BANK_MACHINE_SCOPES),
                allowed_ips=None,
                created_by=admin_uid,
                environment="test",
            ),
        )
        # Re-encrypt UTF-8 ASCII signing secret so locustfile `.encode("utf-8")` signs identically
        keyring = AesGcmKeyring(settings.pii_keys, settings.PII_ACTIVE_KID)
        auth_rec, summary = auth_repo.clients[issued.summary.id]
        auth_repo.clients[issued.summary.id] = (
            ApiClientAuthRecord(
                id=auth_rec.id,
                tenant_id=auth_rec.tenant_id,
                tenant_code=auth_rec.tenant_code,
                tenant_kind=auth_rec.tenant_kind,
                key_hash=auth_rec.key_hash,
                signing_secret_enc=keyring.encrypt(ascii_signing_secret.encode("utf-8")),
                scopes=auth_rec.scopes,
                allowed_ips=auth_rec.allowed_ips,
                status=ApiClientStatus.ACTIVE,
            ),
            summary,
        )

        blind = BlindIndexer(settings.blind_index_key_bytes)
        pay_repo = InMemoryPaymentsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
        pay_repo.seed_customer_account(
            tenant_id=tid,
            external_ref="CIF-PRBA-000001",
            account_bidx=blind.digest(IdentifierType.ACCOUNT, "PRBA0000001:100000001"),
            meta={"birth_year": 1990, "preferred_language": "en"},
        )
        app = create_app(settings)
        app.state.clock = clock
        app.state.auth_repo = auth_repo
        app.state.nonce_store = FakeNonceStore()
        app.state.idempotency_store = FakeIdempotencyStore()
        app.state.token_revocation_store = InMemoryTokenRevocationStore()
        app.state.rate_limiter = InMemoryGcraRateLimiter()
        app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)
        app.state.feature_store = InMemoryFeatureStore()
        app.state.payments_repo = pay_repo
        app.state.cases_repo = InMemoryCasesRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
        app.state.holds_repo = InMemoryHoldsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
        app.state.investigator_repo = InMemoryInvestigatorRepository()
        app.state.trace_repo = InMemoryTraceRepository()
        app.state.dashboard_repo = InMemoryDashboardRepository(
            cases_repo=app.state.cases_repo,
            holds_repo=app.state.holds_repo,
            payments_repo=pay_repo,
            trace_repo=app.state.trace_repo,
        )

        tok = str(
            pyjwt.encode(
                {
                    "sub": str(admin_uid),
                    "aud": settings.SUPABASE_JWT_AUDIENCE,
                    "iss": settings.effective_jwt_issuer,
                    "jti": str(uuid4()),
                    "iat": int(now.timestamp()),
                    "nbf": int(now.timestamp()),
                    "exp": int((now + timedelta(hours=1)).timestamp()),
                },
                secret_str,
                algorithm="HS256",
            )
        )
        return app, issued.api_key, tok

    app, api_key, admin_jwt = asyncio.run(_prep())
    config = uvicorn.Config(app, host="127.0.0.1", port=8019, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    try:
        for _ in range(50):
            try:
                if httpx.get("http://127.0.0.1:8019/health/live", timeout=1.0).status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)

        evidence_dir = args.output_dir.resolve()
        evidence_dir.mkdir(parents=True, exist_ok=True)

        # 1. Endpoint baseline latencies (50 requests each over loopback TCP HTTP)
        headers = {"Authorization": f"Bearer {admin_jwt}"}
        endpoint_stats: dict[str, dict[str, float]] = {}
        with httpx.Client(base_url="http://127.0.0.1:8019", timeout=5.0) as client:
            for ep in [
                "/health/live",
                "/v1/alerts",
                "/v1/cases",
                "/v1/accounts",
                "/v1/dashboard/summary",
                "/v1/traces",
                "/v1/reports/str",
            ]:
                # Warmup
                client.get(ep, headers=headers)
                samples: list[float] = []
                for _ in range(50):
                    t0 = perf_counter()
                    r = client.get(ep, headers=headers)
                    if r.status_code != 200:
                        msg = f"Unexpected status {r.status_code} on {ep}: {r.text}"
                        raise RuntimeError(msg)
                    samples.append((perf_counter() - t0) * 1000.0)
                samples.sort()
                endpoint_stats[ep] = {
                    "n": float(len(samples)),
                    "p50_ms": _percentile(samples, 50),
                    "p95_ms": _percentile(samples, 95),
                    "p99_ms": _percentile(samples, 99),
                    "mean_ms": round(statistics.fmean(samples), 3),
                }

        # 2. Headless Locust run against POST /v1/payments/score (20 concurrent users, 10s)
        env = os.environ.copy()
        env["PRAHARI_LOAD_API_KEY"] = api_key
        env["PRAHARI_LOAD_SIGNING_SECRET"] = ascii_signing_secret
        locust_exe = str(REPO_ROOT / "backend" / ".venv" / "Scripts" / "locust.exe")
        csv_prefix = str(evidence_dir / "locust_scoring")
        proc = subprocess.run(
            [
                locust_exe,
                "-f",
                str(REPO_ROOT / "backend" / "tests" / "perf" / "locustfile.py"),
                "--headless",
                "-u",
                "20",
                "-r",
                "10",
                "-t",
                "10s",
                "--host",
                "http://127.0.0.1:8019",
                "--csv",
                csv_prefix,
                "--only-summary",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        result_summary = {
            "measured_at_utc": clock.now().isoformat(),
            "host": "127.0.0.1:8019 (uvicorn loopback, InMemory stores)",
            "endpoint_baseline_ms": endpoint_stats,
            "locust_exit_code": proc.returncode,
            "locust_csv_stats": f"{csv_prefix}_stats.csv",
        }
        (evidence_dir / "perf_baseline_results.json").write_text(
            json.dumps(result_summary, indent=2),
            encoding="utf-8",
        )
        print(json.dumps(result_summary, indent=2))
        if proc.returncode != 0:
            print("LOCUST STDERR:", proc.stderr)
            return proc.returncode
        return 0
    finally:
        server.should_exit = True
        thread.join(timeout=3)


if __name__ == "__main__":
    raise SystemExit(main())
