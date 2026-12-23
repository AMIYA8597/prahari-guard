"""End-to-end 3-bank scenario tests (T-E2E-01, T-E2E-02, T-E2E-03)."""

from __future__ import annotations

import pytest

from prahari.adapters.models.yaml_loader import load_scenario_resources
from prahari.application.scenarios.runner import run_named_scenario

pytestmark = pytest.mark.e2e


async def test_e2e_digital_arrest_t_e2e_01() -> None:
    """T-E2E-01: 3-bank digital arrest interception -> trace -> holds -> CONTINUE_AND_REPORT."""
    out = await run_named_scenario("digital_arrest", load_scenario_resources())
    assert out.passed is True
    assert "payer_scored:TRUSTED_CONFIRM" in out.steps
    assert out.metrics["effective_hold_b_paise"] == 15_000_000


async def test_e2e_mule_ring_consortium_t_e2e_02() -> None:
    """T-E2E-02: Consortium ring sharing + DSU flags next victim transfer for review."""
    out = await run_named_scenario("mule_ring", load_scenario_resources())
    assert out.passed is True
    assert "dsu_cluster_confirmed_mule" in out.steps
    assert "victim_payment:HOLD_FOR_REVIEW" in out.steps


async def test_e2e_kirana_false_positive_guard_t_e2e_03() -> None:
    """T-E2E-03: Genuine kirana merchant with heavy small fan-in is not flagged for hold."""
    out = await run_named_scenario("kirana_fp_guard", load_scenario_resources())
    assert out.passed is True
    assert out.metrics["hold_triggered"] is False
