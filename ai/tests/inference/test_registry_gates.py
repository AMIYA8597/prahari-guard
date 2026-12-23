"""P3 item 26: registry gates cannot be bypassed (state machine, separation of duties, rollback)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai.inference.registry import LocalModelRegistry, ModelPromotionError
from ai.schemas.model_schema import CalibrationMetadata, ModelManifest

NOW = datetime(2026, 12, 12, 6, 0, tzinfo=UTC)


def _manifest(version: str, **over: object) -> ModelManifest:
    base: dict[str, object] = {
        "model_name": "payer_app_risk",
        "model_version": version,
        "model_type": "LIGHTGBM",
        "kind": "PAYER_APP",
        "dataset_version": "scamworld-v1",
        "feature_schema_version": "fs-1",
        "training_code_commit": "abc123",
        "training_config": {"seed": 42},
        "random_seed": 42,
        "training_timestamp": NOW,
        "metrics": {"pr_auc": 0.9},
        "calibration": CalibrationMetadata(
            calibrator_version="cal-v1",
            method="isotonic",
            calibration_dataset="scamworld-v1",
            calibration_timestamp=NOW,
            brier_score=0.01,
            ece=0.01,
        ),
        "artifact_path": "artifacts/models/x.json",
        "artifact_sha256": "00",
        "leakage_checks_passed": True,
        "model_card_path": "docs/MODEL_CARD.md",
    }
    base.update(over)
    return ModelManifest.model_validate(base)


@pytest.fixture
def registry(tmp_path: Path) -> LocalModelRegistry:
    return LocalModelRegistry(registry_dir=tmp_path, now_fn=lambda: NOW)


def test_deploy_requires_prior_approval(registry: LocalModelRegistry) -> None:
    registry.register(_manifest("v1"), registered_by="trainer")
    with pytest.raises(ModelPromotionError, match="from TRAINED to DEPLOYED"):
        registry.promote(model_version="v1", target_state="DEPLOYED", approved_by="reviewer")


def test_retired_model_cannot_be_promoted_again(registry: LocalModelRegistry) -> None:
    registry.register(_manifest("v1"), registered_by="trainer")
    registry.promote(model_version="v1", target_state="RETIRED", approved_by="reviewer")
    with pytest.raises(ModelPromotionError, match="use rollback"):
        registry.promote(model_version="v1", target_state="APPROVED", approved_by="reviewer")


def test_trainer_cannot_approve_own_model(registry: LocalModelRegistry) -> None:
    registry.register(_manifest("v1"), registered_by="Trainer")
    with pytest.raises(ModelPromotionError, match="approver must differ"):
        registry.promote(model_version="v1", target_state="APPROVED", approved_by="trainer ")


def test_unknown_trainer_blocks_approval(registry: LocalModelRegistry) -> None:
    registry.register(_manifest("v1"))
    with pytest.raises(ModelPromotionError, match="trainer identity unknown"):
        registry.promote(model_version="v1", target_state="APPROVED", approved_by="reviewer")


def test_blank_registrant_is_rejected(registry: LocalModelRegistry) -> None:
    with pytest.raises(ModelPromotionError, match="non-empty"):
        registry.register(_manifest("v1"), registered_by="  ")


def test_deploy_keeps_the_original_approver(registry: LocalModelRegistry) -> None:
    registry.register(_manifest("v1"), registered_by="trainer")
    registry.promote(model_version="v1", target_state="APPROVED", approved_by="reviewer")
    deployed = registry.promote(model_version="v1", target_state="DEPLOYED", approved_by="release-mgr")
    assert deployed.approved_by == "reviewer"
    assert deployed.approved_at == NOW


def test_rollback_rejects_a_never_approved_version(registry: LocalModelRegistry) -> None:
    registry.register(_manifest("v1"), registered_by="trainer")
    registry.promote(model_version="v1", target_state="RETIRED", approved_by="reviewer")
    with pytest.raises(ModelPromotionError, match="never approved"):
        registry.rollback(kind="PAYER_APP", target_version="v1", actor="oncall", reason="drift")


def test_rollback_reruns_the_gates(registry: LocalModelRegistry, tmp_path: Path) -> None:
    for v in ("v1", "v2"):
        registry.register(_manifest(v), registered_by="trainer")
        registry.promote(model_version=v, target_state="APPROVED", approved_by="reviewer")
        registry.promote(model_version=v, target_state="DEPLOYED", approved_by="reviewer")
    # v1 (now RETIRED) is later found to have failed leakage checks.
    tainted = registry.get("v1").model_copy(update={"leakage_checks_passed": False})
    (tmp_path / "v1.manifest.json").write_text(tainted.model_dump_json(indent=2), encoding="utf-8")
    with pytest.raises(ModelPromotionError, match="leakage_checks_passed"):
        registry.rollback(kind="PAYER_APP", target_version="v1", actor="oncall", reason="drift")
    assert registry.get_deployed("PAYER_APP") is not None
    assert registry.get("v2").approval_state == "DEPLOYED"


def test_rollback_requires_a_reason_and_preserves_approval(registry: LocalModelRegistry) -> None:
    for v in ("v1", "v2"):
        registry.register(_manifest(v), registered_by="trainer")
        registry.promote(model_version=v, target_state="APPROVED", approved_by="reviewer")
        registry.promote(model_version=v, target_state="DEPLOYED", approved_by="reviewer")
    with pytest.raises(ModelPromotionError, match="reason"):
        registry.rollback(kind="PAYER_APP", target_version="v1", actor="oncall", reason=" ")
    restored = registry.rollback(kind="PAYER_APP", target_version="v1", actor="oncall", reason="drift")
    assert restored.approved_by == "reviewer"
    assert restored.rollback_from_version == "v2"
    assert registry.get("v2").approval_state == "RETIRED"


def test_manifest_writes_leave_no_temp_files(registry: LocalModelRegistry, tmp_path: Path) -> None:
    registry.register(_manifest("v1"), registered_by="trainer")
    registry.promote(model_version="v1", target_state="APPROVED", approved_by="reviewer")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["registry_audit_log.jsonl", "v1.manifest.json"]
