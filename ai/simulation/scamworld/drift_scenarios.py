"""Configurable drift scenarios for testing data, prediction, and concept drift monitors."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DriftScenarioParams:
    scenario_name: str
    amount_scale: float = 1.0
    dwell_scale: float = 1.0
    hard_negative_spike_mult: float = 1.0
    mule_fraction: float = 0.08
    description: str = "Baseline ScamWorld distribution"


DRIFT_PRESETS: dict[str, DriftScenarioParams] = {
    "baseline": DriftScenarioParams(
        scenario_name="baseline",
        description="Reference ScamWorld distribution without adversarial shift.",
    ),
    "amount_smurfing": DriftScenarioParams(
        scenario_name="amount_smurfing",
        amount_scale=0.35,
        dwell_scale=1.2,
        description="Fraudsters split transfers into smaller ticket sizes to evade high-amount rules.",
    ),
    "slow_dwell": DriftScenarioParams(
        scenario_name="slow_dwell",
        amount_scale=0.75,
        dwell_scale=4.5,
        description="Mules hold funds longer before exiting to evade 1h pass-through velocity thresholds.",
    ),
    "festival_hard_negative_surge": DriftScenarioParams(
        scenario_name="festival_hard_negative_surge",
        hard_negative_spike_mult=2.2,
        description="Surge in legitimate merchant fan-in and high-value purchases during festival season.",
    ),
}
