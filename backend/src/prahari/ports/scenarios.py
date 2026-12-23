"""Inputs the synthetic demo scenarios need, resolved by the composition root (R17)."""

from __future__ import annotations

from dataclasses import dataclass

from prahari.domain.policy import CompiledPolicy
from prahari.domain.scoring import MuleRiskModel, PayerRiskModel
from prahari.domain.sop_config import SopConfig


@dataclass(frozen=True, slots=True)
class ScenarioResources:
    """Models, policy and SOP config used by `application.scenarios.runner`."""

    payer_model: PayerRiskModel
    mule_model: MuleRiskModel
    policy: CompiledPolicy
    sop: SopConfig
