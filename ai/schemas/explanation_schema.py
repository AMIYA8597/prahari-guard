"""Explainability schemas for SHAP payer attributions and graph evidence."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ReasonContributionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    direction: Literal["INCREASED_RISK", "DECREASED_RISK"]
    feature_name: str
    attribution_value: float
    analyst_text: str
    customer_text: str | None = None


class GraphEvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explanation_code: str
    summary: str
    supporting_account_refs: list[str] = Field(default_factory=list)
    supporting_txn_refs: list[str] = Field(default_factory=list)
    relationship_type: str
    time_window: str
    model_version: str
    graph_snapshot_version: str
    confidence_limitation: str
