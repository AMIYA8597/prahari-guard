"""Dev/demo scenario runner API endpoints (mounted only when ENV in ('dev', 'demo'))."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from prahari.adapters.models.yaml_loader import load_scenario_resources
from prahari.api.security import require
from prahari.application.scenarios.runner import run_named_scenario
from prahari.domain.authz import Permission, Principal

router = APIRouter(prefix="/v1/dev", tags=["dev-scenarios"])


class ScenarioRunOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario: str
    passed: bool
    steps: list[str]
    metrics: dict[str, Any]


@router.post("/scenarios/{name}:run", response_model=ScenarioRunOut)
async def run_scenario_endpoint(
    name: str,
    _principal: Annotated[Principal, Depends(require(Permission.DEV_SCENARIOS))],
) -> ScenarioRunOut:
    out = await run_named_scenario(name, load_scenario_resources())
    return ScenarioRunOut(
        scenario=out.scenario,
        passed=out.passed,
        steps=list(out.steps),
        metrics=out.metrics,
    )
