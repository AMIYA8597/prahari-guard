"""Headless Locust load-test script for `POST /v1/payments/score` (S13.1)."""

from __future__ import annotations

import json
import os
from uuid import uuid4

from locust import HttpUser, between, task

from prahari.client import SignedRequestInput, build_signed_headers


class PaymentScoringUser(HttpUser):
    """Simulates a bank orchestrator submitting HMAC-signed pre-debit scoring requests."""

    wait_time = between(0.01, 0.05)

    def on_start(self) -> None:
        self.api_key = os.environ.get("PRAHARI_LOAD_API_KEY", "prk_test_demo0001_placeholder00000000")
        self.secret = os.environ.get("PRAHARI_LOAD_SIGNING_SECRET", "0" * 32).encode("utf-8")

    @task
    def score_payment(self) -> None:
        body_dict = {
            "txn_ref": f"LOAD-{uuid4().hex[:16]}",
            "rail": "UPI",
            "initiated_at": "2026-12-04T10:15:00+05:30",
            "payer": {"account_ref": "PRBA0000001:100000001", "customer_ref": "CIF-PRBA-000001"},
            "payee": {
                "kind": "VPA",
                "vpa": "merchant.demo@prbb",
                "verified_merchant": False,
            },
            "amount_paise": 500_000,
            "channel": "MOBILE_APP",
            "session": {
                "device_id": "dev-load-01",
                "new_device": False,
                "on_active_call": False,
                "screen_share_active": False,
                "remote_access_app_present": False,
            },
        }
        raw = json.dumps(body_dict).encode("utf-8")
        headers = build_signed_headers(
            SignedRequestInput(
                api_key=self.api_key,
                signing_secret=self.secret,
                method="POST",
                url_or_path="/v1/payments/score",
                raw_body=raw,
            )
        )
        headers["Content-Type"] = "application/json"
        self.client.post("/v1/payments/score", data=raw, headers=headers)
