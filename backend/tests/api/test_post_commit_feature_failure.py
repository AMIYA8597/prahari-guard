"""A feature-store failure after the decision commits must not become a 500 (and is counted)."""

from __future__ import annotations

from typing import Any

from prahari.core.metrics import FEATURE_STORE_ERRORS_TOTAL
from prahari.ports.feature_store import PaymentAttemptEvent
from tests.api.test_payments import _score_payload, _setup_b6_env


async def test_score_returns_the_committed_decision_when_feature_recording_fails() -> None:
    env = await _setup_b6_env()

    async def _boom(_event: PaymentAttemptEvent) -> None:
        raise ConnectionError("feature store down")

    env["feat_store"].record_payment_attempt = _boom
    counter = FEATURE_STORE_ERRORS_TOTAL.labels(impl="post_commit_payment_attempt")
    before = counter._value.get()

    r = await env["orch"].post(
        "/v1/payments/score",
        json_body=_score_payload("T-FAIL-1", "PRBA0000001:100000001", "CIF-STD-1", "shop@prbb", 50_000),
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    # The decision the client receives is the one that was persisted.
    stored = [d for (_t, _i), d in env["pay_repo"].decisions.items() if d.txn_ref == "T-FAIL-1"]
    assert len(stored) == 1
    assert str(stored[0].id) == body["decision_id"]
    assert counter._value.get() == before + 1
