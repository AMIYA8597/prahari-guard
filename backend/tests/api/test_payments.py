"""API tests for Phase B6 payments, controls, policy lifecycle, and models (T-PAY-01..08,12,13)."""

from __future__ import annotations

import base64
import math
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import jwt as pyjwt
from pydantic import SecretStr

from prahari.adapters.auth.rate_limit import InMemoryGcraRateLimiter
from prahari.adapters.features.memory import InMemoryFeatureStore
from prahari.adapters.features.resilient import ResilientFeatureStore
from prahari.api.security import JwksVerifier
from prahari.application.admin_auth import IssueApiClientInput, issue_api_client
from prahari.client import SignedClient
from prahari.core.clock import MutableClock
from prahari.core.crypto import AesGcmKeyring, BlindIndexer, ConsortiumHasher
from prahari.domain.audit import verify_audit_chain
from prahari.domain.enums import IdentifierType, Role, TenantKind
from prahari.main import create_app
from prahari.ports.feature_store import FeatureReadQuery, FeatureReadResult
from prahari.settings import Settings
from tests.conftest import make_test_settings
from tests.factories.auth_fakes import (
    FakeAuthRepository,
    FakeIdempotencyStore,
    FakeNonceStore,
)
from tests.factories.payments_fakes import InMemoryPaymentsRepository

_HS_SECRET = "b6-test-hs256-secret-32-bytes-minimum!!"  # noqa: S105  # pragma: allowlist secret


async def _setup_b6_env() -> dict[str, Any]:
    now = datetime(2026, 12, 4, 10, 0, 0, tzinfo=UTC)
    clock = MutableClock(now)
    settings: Settings = make_test_settings(
        SUPABASE_JWT_SECRET=SecretStr(_HS_SECRET),
        RATE_LIMIT_DEFAULT_PER_SEC=500,
        RATE_LIMIT_SCORE_PER_SEC=1000,
    )
    auth_repo = FakeAuthRepository()
    tenant_id = uuid4()
    other_tenant_id = uuid4()
    platform_tenant_id = uuid4()
    auth_repo.register_tenant(tenant_id, "PRBA", TenantKind.BANK)
    auth_repo.register_tenant(other_tenant_id, "PRBB", TenantKind.BANK)
    auth_repo.register_tenant(platform_tenant_id, "PLATFORM", TenantKind.PLATFORM)

    admin_a = uuid4()
    admin_b = uuid4()
    analyst_id = uuid4()
    other_user = uuid4()
    platform_admin = uuid4()
    auth_repo.memberships[(tenant_id, admin_a, Role.BANK_ADMIN)] = ("Admin A", True)
    auth_repo.memberships[(tenant_id, admin_a, Role.NODAL_OFFICER)] = ("Admin A", True)
    auth_repo.memberships[(tenant_id, admin_b, Role.BANK_ADMIN)] = ("Admin B", True)
    auth_repo.memberships[(tenant_id, analyst_id, Role.ANALYST)] = ("Analyst", True)
    auth_repo.memberships[(other_tenant_id, other_user, Role.BANK_ADMIN)] = ("Other Bank", True)
    auth_repo.memberships[(other_tenant_id, other_user, Role.ANALYST)] = ("Other Bank", True)
    auth_repo.memberships[(platform_tenant_id, platform_admin, Role.PLATFORM_ADMIN)] = (
        "Platform Admin",
        True,
    )

    app = create_app(settings)
    app.state.clock = clock
    app.state.auth_repo = auth_repo
    app.state.nonce_store = FakeNonceStore()
    app.state.idempotency_store = FakeIdempotencyStore()
    app.state.rate_limiter = InMemoryGcraRateLimiter()
    app.state.jwks_verifier = JwksVerifier(settings=settings, clock=clock)

    pay_repo = InMemoryPaymentsRepository(cursor_signing_key=settings.cursor_signing_key_bytes)
    feat_store = InMemoryFeatureStore()
    app.state.payments_repo = pay_repo
    app.state.feature_store = feat_store

    blind = BlindIndexer(settings.blind_index_key_bytes)
    consortium = ConsortiumHasher(settings.consortium_keys, settings.CONSORTIUM_ACTIVE_KID)

    pay_repo.seed_customer_account(
        tenant_id=tenant_id,
        external_ref="CIF-STD-1",
        account_bidx=blind.digest(IdentifierType.ACCOUNT, "PRBA0000001:100000001"),
        meta={"birth_year": 1990, "preferred_language": "en"},
    )
    pay_repo.seed_customer_account(
        tenant_id=tenant_id,
        external_ref="CIF-SEN-1",
        account_bidx=blind.digest(IdentifierType.ACCOUNT, "PRBA0000001:200000002"),
        meta={"birth_year": 1950, "preferred_language": "bn"},
    )

    issued_orch = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=tenant_id,
            name="bank-orch",
            scopes=["payments:score", "payments:outcome", "payments:read"],
            allowed_ips=None,
            created_by=admin_a,
        ),
    )
    issued_psp = await issue_api_client(
        repo=auth_repo,
        settings=settings,
        clock=clock,
        params=IssueApiClientInput(
            tenant_id=tenant_id,
            name="psp-app",
            scopes=["payments:customer", "customers:controls", "payments:read"],
            allowed_ips=None,
            created_by=admin_a,
        ),
    )

    transport = httpx.ASGITransport(app=app)
    orch_client = SignedClient(
        base_url="http://test",
        api_key=issued_orch.api_key,
        signing_secret=base64.b64decode(issued_orch.signing_secret_b64),
        clock=clock,
        transport=transport,
    )
    psp_client = SignedClient(
        base_url="http://test",
        api_key=issued_psp.api_key,
        signing_secret=base64.b64decode(issued_psp.signing_secret_b64),
        clock=clock,
        transport=transport,
    )

    def _token(uid: UUID) -> str:
        payload = {
            "sub": str(uid),
            "aud": settings.SUPABASE_JWT_AUDIENCE,
            "iss": settings.effective_jwt_issuer,
            "iat": int(clock.now().timestamp()) - 10,
            "nbf": int(clock.now().timestamp()) - 10,
            "exp": int(clock.now().timestamp()) + 360000,
        }
        return str(pyjwt.encode(payload, _HS_SECRET, algorithm="HS256"))

    return {
        "app": app,
        "clock": clock,
        "settings": settings,
        "pay_repo": pay_repo,
        "feat_store": feat_store,
        "blind": blind,
        "consortium": consortium,
        "tenant_id": tenant_id,
        "orch": orch_client,
        "psp": psp_client,
        "admin_a": _token(admin_a),
        "admin_b": _token(admin_b),
        "analyst": _token(analyst_id),
        "other_bank": _token(other_user),
        "platform_admin": _token(platform_admin),
    }


def _score_payload(
    txn_ref: str,
    acct_ref: str,
    cust_ref: str,
    vpa: str,
    amount_paise: int,
    **session_kw: Any,
) -> dict[str, Any]:
    return {
        "txn_ref": txn_ref,
        "rail": "UPI",
        "initiated_at": "2026-12-04T10:00:00+05:30",
        "payer": {"account_ref": acct_ref, "customer_ref": cust_ref},
        "payee": {"kind": "VPA", "vpa": vpa, "verified_merchant": False},
        "amount_paise": amount_paise,
        "channel": "MOBILE_APP",
        "session": {"new_device": False, "on_active_call": False, "call_duration_seconds": 0, **session_kw},
    }


async def test_t_pay_02_03_senior_and_trusted_contact_cooling() -> None:
    """T-PAY-02 & T-PAY-03: Cooling period fallback vs active trusted confirmation + delay."""
    env = await _setup_b6_env()
    clock: MutableClock = env["clock"]
    orch: SignedClient = env["orch"]
    psp: SignedClient = env["psp"]

    r_tc_set = await psp.request(
        "PUT",
        "/v1/customers/CIF-SEN-1/trusted-contact",
        json_body={"name": "Son", "mobile": "+919876500001"},
    )
    assert r_tc_set.status_code == 200

    # T-PAY-03: Within 24h cooling -> falls back to DELAY + WARN + TRUSTED_CONTACT_UNAVAILABLE
    r_early = await orch.post(
        "/v1/payments/score",
        json_body=_score_payload(
            "T-SEN-1", "PRBA0000001:200000002", "CIF-SEN-1", "fraud@prbb", 6_000_000, on_active_call=True
        ),
    )
    assert r_early.status_code == 200
    b_early = r_early.json()
    assert b_early["action"] == "DELAY"
    assert "TRUSTED_CONTACT_UNAVAILABLE" in b_early["reasons"]
    # The payer prefers Bengali, but the bn scam templates are still NEEDS_NATIVE_REVIEW, so the
    # rendered notice falls back to the approved English template (never unreviewed text).
    msg = b_early["customer_message"]
    assert msg["template_id"] == "SCAM_WARNING_ON_CALL"
    assert msg["language"] == "en"
    assert "Active Phone Call Detected" in msg["text"]
    assert "1930" in msg["text"]
    assert "₹60,000" in msg["text"]

    # T-PAY-02: Past 24h cooling -> TRUSTED_CONFIRM (+ DELAY) -> confirm -> DELAYED
    clock.advance(timedelta(hours=25))
    r_eff = await orch.post(
        "/v1/payments/score",
        json_body=_score_payload("T-SEN-2", "PRBA0000001:200000002", "CIF-SEN-1", "fraud@prbb", 6_000_000),
    )
    assert r_eff.status_code == 200
    b_eff = r_eff.json()
    assert b_eff["action"] == "TRUSTED_CONFIRM"
    assert b_eff["state"] == "AWAITING_TRUSTED_CONFIRMATION"
    assert set(b_eff["obligations"]) == {"DELAY", "TRUSTED_CONFIRM"}

    r_conf = await psp.post(
        f"/v1/payments/{b_eff['decision_id']}/trusted-confirmation",
        headers={"Idempotency-Key": "tc-conf-0001"},
        json_body={"decision": "CONFIRM", "confirmer_mobile": "9876500001"},
    )
    assert r_conf.status_code == 200
    assert r_conf.json()["state"] == "DELAYED"

    # Detail timeline & revoke trusted contact
    r_rev_tc = await psp.request("DELETE", "/v1/customers/CIF-SEN-1/trusted-contact")
    assert r_rev_tc.status_code == 200
    assert r_rev_tc.json()["revoked"] is True
    # Setting and removing the trusted contact each queue a customer notice (the CIF-SEN-1
    # customer prefers bn; its templates are not yet approved, so English is used).
    # DELAY decisions also queue a PAYMENT_DELAYED notice with the scheduled release time.
    tc_notices = [n for _t, _c, n in env["pay_repo"].customer_notices]
    assert [n.template_id for n in tc_notices] == [
        "TRUSTED_CONTACT_CHANGED",
        "PAYMENT_DELAYED",
        "PAYMENT_DELAYED",
        "TRUSTED_CONTACT_CHANGED",
    ]
    assert {n.language for n in tc_notices} == {"en"}


async def test_t_pay_01_04_05_06_08_flows_and_audit() -> None:
    """Exercise T-PAY-01, 04, 05, 06, 08 (lag cancel, whitelist, consortium hold, kill switch, audit)."""
    env = await _setup_b6_env()
    app = env["app"]
    clock: MutableClock = env["clock"]
    orch: SignedClient = env["orch"]
    psp: SignedClient = env["psp"]
    hdr_analyst = {"Authorization": f"Bearer {env['analyst']}"}
    hdr_other = {"Authorization": f"Bearer {env['other_bank']}"}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        # T-PAY-04: Lag -> cancel
        r_delay = await orch.post(
            "/v1/payments/score",
            json_body=_score_payload(
                "T-LAG-1", "PRBA0000001:100000001", "CIF-STD-1", "newguy@prbb", 1_500_000
            ),
        )
        assert r_delay.status_code == 200
        d_lag = r_delay.json()
        assert d_lag["action"] == "DELAY"
        assert d_lag["delay_seconds"] == 3600
        assert "Server-Timing" in r_delay.headers
        assert (
            await client.get(f"/v1/payments/{d_lag['decision_id']}", headers=hdr_other)
        ).status_code == 404

        r_cancel = await psp.post(
            f"/v1/payments/{d_lag['decision_id']}/cancel",
            headers={"Idempotency-Key": "cancel-0001"},
            json_body={"reason": "user stopped"},
        )
        assert r_cancel.status_code == 200
        assert r_cancel.json()["state"] == "CANCELLED"

        # T-PAY-08: Replay + conflict
        r_rep = await orch.post(
            "/v1/payments/score",
            json_body=_score_payload(
                "T-LAG-1", "PRBA0000001:100000001", "CIF-STD-1", "newguy@prbb", 1_500_000
            ),
        )
        assert r_rep.headers.get("Idempotent-Replayed") == "true"
        assert (
            await orch.post(
                "/v1/payments/score",
                json_body=_score_payload(
                    "T-LAG-1", "PRBA0000001:100000001", "CIF-STD-1", "newguy@prbb", 2_500_000
                ),
            )
        ).status_code == 409

        # T-PAY-05: Whitelisted payee past cooling -> ALLOW -> EXECUTED
        assert (
            await psp.post(
                "/v1/customers/CIF-STD-1/payees/whitelist",
                headers={"Idempotency-Key": "wl-000001"},
                json_body={
                    "payer_account_ref": "PRBA0000001:100000001",
                    "payee_identifier": "trusted.vpa@prbb",
                },
            )
        ).status_code == 200
        payee_bidx = env["blind"].digest(IdentifierType.VPA, "trusted.vpa@prbb")
        payer_acct_id = env["pay_repo"].accounts[
            (env["tenant_id"], env["blind"].digest(IdentifierType.ACCOUNT, "PRBA0000001:100000001"))
        ]["account_id"]
        env["feat_store"].set_whitelist(
            tenant_id=env["tenant_id"],
            payer_account_id=payer_acct_id,
            payee_bidx=payee_bidx,
            effective_at=clock.now() + timedelta(hours=24),
        )
        clock.advance(timedelta(hours=25))
        r_allow = await orch.post(
            "/v1/payments/score",
            json_body=_score_payload(
                "T-WL-1", "PRBA0000001:100000001", "CIF-STD-1", "trusted.vpa@prbb", 2_000_000
            ),
        )
        assert r_allow.json()["action"] == "ALLOW"
        assert (
            await orch.post(
                f"/v1/payments/{r_allow.json()['decision_id']}/outcome",
                headers={"Idempotency-Key": "out-000001"},
                json_body={"outcome": "EXECUTED"},
            )
        ).json()["state"] == "EXECUTED"

        # T-PAY-06: Consortium CONFIRMED_MULE -> HOLD_FOR_REVIEW -> Analyst RELEASE
        _, mule_net = env["consortium"].net_id(IdentifierType.VPA, "mule@prbb")
        env["feat_store"].set_consortium_level(net_id=mule_net, level="CONFIRMED_MULE")
        r_hold = await orch.post(
            "/v1/payments/score",
            json_body=_score_payload("T-MULE-1", "PRBA0000001:100000001", "CIF-STD-1", "mule@prbb", 500_000),
        )
        assert r_hold.json()["action"] == "HOLD_FOR_REVIEW"
        assert (
            await client.post(
                f"/v1/payments/{r_hold.json()['decision_id']}/review",
                headers={**hdr_analyst, "Idempotency-Key": "rev-000001"},
                json={"decision": "RELEASE", "reason": "Verified invoices present"},
            )
        ).json()["state"] == "APPROVED"

        # T-PAY-01: Kill switch -> DECLINE
        assert (
            await psp.request(
                "PUT",
                "/v1/customers/CIF-STD-1/controls",
                json_body={"kill_switch_on": True},
            )
        ).status_code == 200
        r_kill = await orch.post(
            "/v1/payments/score",
            json_body=_score_payload("T-KILL-1", "PRBA0000001:100000001", "CIF-STD-1", "anyone@prbb", 10_000),
        )
        assert r_kill.json()["action"] == "DECLINE"

        # The customer is told about the control change: a rendered, encrypted IN_APP notice is
        # queued in the same transaction (delivered later by the notice.deliver job, R19).
        tid = env["tenant_id"]
        all_notices = [n for t, _c, n in env["pay_repo"].customer_notices if t == tid]
        assert "PAYMENT_DELAYED" in {n.template_id for n in all_notices}  # the earlier DELAY decision
        notices = [n for n in all_notices if n.template_id == "KILL_SWITCH_CHANGED"]
        assert len(notices) == 1
        keyring = AesGcmKeyring(env["settings"].pii_keys, env["settings"].PII_ACTIVE_KID)
        body = keyring.decrypt_text(notices[0].body_enc, aad=str(tid).encode("utf-8"))
        assert "Status: ON (digital payments blocked)" in body
        assert "Effective At (IST):" in body
        assert verify_audit_chain(env["pay_repo"].audit_rows[env["tenant_id"]]).ok is True


async def test_t_pay_07_degraded_shadow_policy_and_latency_t_pay_12_13() -> None:
    """Verify T-PAY-07 degraded fallback, T-PAY-12 shadow policy, maker-checker, and T-PAY-13 latency."""
    env = await _setup_b6_env()
    app = env["app"]
    orch: SignedClient = env["orch"]
    hdr_a = {"Authorization": f"Bearer {env['admin_a']}"}
    hdr_b = {"Authorization": f"Bearer {env['admin_b']}"}

    class _DownStore(InMemoryFeatureStore):
        async def read_scoring_features(self, _q: FeatureReadQuery) -> FeatureReadResult:
            raise TimeoutError("redis timeout")

    app.state.feature_store = ResilientFeatureStore(primary=_DownStore(), fallback=None, timeout_ms=5)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        r_small = await orch.post(
            "/v1/payments/score",
            json_body=_score_payload("DEG-1", "PRBA0000001:100000001", "CIF-STD-1", "small@prbb", 500_000),
        )
        assert r_small.json()["degraded"] is True
        assert r_small.json()["action"] == "ALLOW"

        r_big = await orch.post(
            "/v1/payments/score",
            json_body=_score_payload("DEG-2", "PRBA0000001:100000001", "CIF-STD-1", "big@prbb", 1_500_000),
        )
        assert r_big.json()["degraded"] is True
        assert r_big.json()["action"] == "HOLD_FOR_REVIEW"

        app.state.feature_store = env["feat_store"]
        shadow_policy = {
            "policy_version": "2026.12.shadow",
            "thresholds": {"min_hold": 1000},
            "rules": [
                {
                    "id": "S1",
                    "when": {"fact": "txn.amount_paise", "op": "gte", "value": "$min_hold"},
                    "then": {"action": "DECLINE", "reasons": ["CUSTOMER_KILL_SWITCH"]},
                }
            ],
            "degraded": {"allow_below_paise": 1000000, "else_action": "HOLD_FOR_REVIEW"},
        }
        assert (
            await client.post(
                "/v1/admin/policies",
                headers={**hdr_a, "Idempotency-Key": "pol-draft-0001"},
                json={"content": shadow_policy},
            )
        ).status_code == 201
        assert (
            await client.post(
                "/v1/admin/policies/2026.12.shadow:simulate",
                headers={**hdr_a, "Idempotency-Key": "pol-sim-0001"},
            )
        ).status_code == 200
        assert (
            await client.post(
                "/v1/admin/policies/2026.12.shadow:approve",
                headers={**hdr_a, "Idempotency-Key": "pol-app-self-01"},
            )
        ).status_code == 403
        assert (
            await client.post(
                "/v1/admin/policies/2026.12.shadow:approve",
                headers={**hdr_b, "Idempotency-Key": "pol-app-b-0001"},
            )
        ).status_code == 200
        assert (
            await client.post(
                "/v1/admin/policies/2026.12.shadow:shadow",
                headers={**hdr_a, "Idempotency-Key": "pol-shad-0001"},
            )
        ).status_code == 200

        r_live = await orch.post(
            "/v1/payments/score",
            json_body=_score_payload(
                "SHAD-CHECK-1", "PRBA0000001:100000001", "CIF-STD-1", "norm@prbb", 50_000
            ),
        )
        assert r_live.json()["action"] == "ALLOW"

        # SEC-002: BANK_ADMIN cannot register/promote global CHAMPION models; PLATFORM_ADMIN can
        r_mod_forbidden = await client.post(
            "/v1/admin/models",
            headers={**hdr_a, "Idempotency-Key": "mod-reg-bank-01"},
            json={"name": "xgb_payer", "version": "2.0.0", "kind": "PAYER_APP"},
        )
        assert r_mod_forbidden.status_code == 403

        hdr_plat = {"Authorization": f"Bearer {env['platform_admin']}"}
        r_mod = await client.post(
            "/v1/admin/models",
            headers={**hdr_plat, "Idempotency-Key": "mod-reg-0001"},
            json={"name": "xgb_payer", "version": "2.0.0", "kind": "PAYER_APP"},
        )
        assert r_mod.status_code == 201
        r_prom_forbidden = await client.post(
            f"/v1/admin/models/{r_mod.json()['id']}:promote",
            headers={**hdr_a, "Idempotency-Key": "mod-prom-bank-01"},
        )
        assert r_prom_forbidden.status_code == 403
        r_prom = await client.post(
            f"/v1/admin/models/{r_mod.json()['id']}:promote",
            headers={**hdr_plat, "Idempotency-Key": "mod-prom-0001"},
        )
        assert r_prom.json()["status"] == "CHAMPION"

        # Re-promoting an already CHAMPION model or external ONNX model without sha256 fails (409)
        r_prom_again = await client.post(
            f"/v1/admin/models/{r_mod.json()['id']}:promote",
            headers={**hdr_plat, "Idempotency-Key": "mod-prom-0002"},
        )
        assert r_prom_again.status_code == 409

        r_onnx_nosha = await client.post(
            "/v1/admin/models",
            headers={**hdr_plat, "Idempotency-Key": "mod-reg-onnx-nosha"},
            json={
                "name": "payer_onnx",
                "version": "1.0.0",
                "kind": "PAYER_APP",
                "format": "ONNX",
            },
        )
        assert r_onnx_nosha.status_code == 201
        r_prom_nosha = await client.post(
            f"/v1/admin/models/{r_onnx_nosha.json()['id']}:promote",
            headers={**hdr_plat, "Idempotency-Key": "mod-prom-onnx-nosha"},
        )
        assert r_prom_nosha.status_code == 409

        # Registration cannot skip the promotion gates by asking for CHAMPION (or RETIRED) directly.
        for i, status in enumerate(("CHAMPION", "RETIRED")):
            r_direct = await client.post(
                "/v1/admin/models",
                headers={**hdr_plat, "Idempotency-Key": f"mod-reg-direct-{i:02d}"},
                json={
                    "name": "payer_onnx",
                    "version": f"9.0.{i}",
                    "kind": "PAYER_APP",
                    "format": "ONNX",
                    "status": status,
                },
            )
            assert r_direct.status_code == 409, r_direct.text


async def test_policy_lifecycle_pagination_and_latency_t_pay_13() -> None:
    """Exercise keyset pagination, policy maker-checker activation, and T-PAY-13 local latency."""
    env = await _setup_b6_env()
    app = env["app"]
    orch: SignedClient = env["orch"]
    hdr_a = {"Authorization": f"Bearer {env['admin_a']}"}
    hdr_b = {"Authorization": f"Bearer {env['admin_b']}"}
    draft2 = {
        "policy_version": "2026.12.v2",
        "thresholds": {"min_hold": 1000},
        "rules": [
            {
                "id": "S1",
                "when": {"fact": "txn.amount_paise", "op": "gte", "value": "$min_hold"},
                "then": {"action": "ALLOW", "reasons": ["FIRST_TIME_PAYEE"]},
            }
        ],
        "degraded": {"allow_below_paise": 1000000, "else_action": "HOLD_FOR_REVIEW"},
    }

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for i in range(3):
            r = await orch.post(
                "/v1/payments/score",
                json_body=_score_payload(
                    f"LIST-{i}", "PRBA0000001:100000001", "CIF-STD-1", f"l{i}@prbb", 50_000
                ),
            )
            assert r.status_code == 200

        r_list = await client.get("/v1/payments?limit=2", headers=hdr_a)
        assert r_list.status_code == 200
        page1 = r_list.json()
        assert len(page1["items"]) == 2
        # Three decisions with limit=2 must paginate: a missing cursor is a bug, not a skip.
        assert page1["next_cursor"]
        r_p2 = await client.get(f"/v1/payments?limit=2&cursor={page1['next_cursor']}", headers=hdr_a)
        assert r_p2.status_code == 200
        page2_ids = {item["id"] for item in r_p2.json()["items"]}
        assert page2_ids
        assert page2_ids.isdisjoint({item["id"] for item in page1["items"]})

        assert (await client.get("/v1/admin/policies", headers=hdr_a)).status_code == 200
        assert (await client.get("/v1/admin/models", headers=hdr_a)).status_code == 200

        assert (
            await client.post(
                "/v1/admin/policies",
                headers={**hdr_a, "Idempotency-Key": "pol-draft-0002"},
                json={"content": draft2},
            )
        ).status_code == 201
        assert (
            await client.put(
                "/v1/admin/policies/2026.12.v2",
                headers={**hdr_a, "Idempotency-Key": "pol-upd-0002"},
                json={"content": draft2},
            )
        ).status_code == 200
        assert (
            await client.post(
                "/v1/admin/policies/2026.12.v2:simulate",
                headers={**hdr_a, "Idempotency-Key": "pol-sim-0002"},
            )
        ).status_code == 200
        assert (
            await client.post(
                "/v1/admin/policies/2026.12.v2:approve",
                headers={**hdr_b, "Idempotency-Key": "pol-app-0002"},
            )
        ).status_code == 200
        assert (
            await client.post(
                "/v1/admin/policies/2026.12.v2:activate",
                headers={**hdr_b, "Idempotency-Key": "pol-act-0002"},
            )
        ).status_code == 200

        server_latencies_ms: list[float] = []
        for idx in range(20):
            resp = await orch.post(
                "/v1/payments/score",
                json_body=_score_payload(
                    f"PERF-{idx}", "PRBA0000001:100000001", "CIF-STD-1", f"p{idx}@prbb", 200_000
                ),
            )
            assert resp.status_code == 200
            server_latencies_ms.append(float(resp.json()["server_latency_ms"]))
        server_latencies_ms.sort()
        assert server_latencies_ms[math.ceil(0.95 * len(server_latencies_ms)) - 1] < 30.0
