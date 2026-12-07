"""Model registry lifecycle, promotion gates, and atomic rollback preserving artifact history."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ai.reproducibility import AI_ROOT
from ai.schemas.model_schema import ModelApprovalState, ModelManifest


class ModelPromotionError(ValueError):
    """Raised when a model fails mandatory governance checks for promotion."""


class LocalModelRegistry:
    """File-backed model registry enforcing promotion gates and auditable rollbacks."""

    def __init__(self, registry_dir: str | Path | None = None) -> None:
        self.root = Path(registry_dir) if registry_dir else AI_ROOT / "artifacts" / "manifests"
        self.root.mkdir(parents=True, exist_ok=True)
        self.history_path = self.root / "registry_audit_log.jsonl"

    def _append_event(self, action: str, manifest: ModelManifest, details: dict[str, Any]) -> None:
        entry = {
            "occurred_at": datetime.now(UTC).isoformat(),
            "action": action,
            "model_name": manifest.model_name,
            "model_version": manifest.model_version,
            "kind": manifest.kind,
            "approval_state": manifest.approval_state,
            "details": details,
        }
        with self.history_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

    def register(self, manifest: ModelManifest) -> Path:
        path = self.root / f"{manifest.model_version}.manifest.json"
        path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        self._append_event("model.registered", manifest, {"manifest_path": str(path)})
        return path

    def get(self, model_version: str) -> ModelManifest:
        path = self.root / f"{model_version}.manifest.json"
        if not path.exists():
            msg = f"Model manifest not found for version {model_version!r}"
            raise FileNotFoundError(msg)
        return ModelManifest.model_validate_json(path.read_text(encoding="utf-8"))

    def list_all(self, *, kind: str | None = None) -> list[ModelManifest]:
        manifests: list[ModelManifest] = []
        for p in sorted(self.root.glob("*.manifest.json")):
            m = ModelManifest.model_validate_json(p.read_text(encoding="utf-8"))
            if kind is None or m.kind == kind:
                manifests.append(m)
        return manifests

    def get_deployed(self, kind: str) -> ModelManifest | None:
        deployed = [m for m in self.list_all(kind=kind) if m.approval_state == "DEPLOYED"]
        return deployed[-1] if deployed else None

    def promote(
        self,
        *,
        model_version: str,
        target_state: ModelApprovalState,
        approved_by: str,
        require_model_card: bool = True,
    ) -> ModelManifest:
        """Promote model through lifecycle gates; retires prior DEPLOYED version of same kind."""
        m = self.get(model_version)

        if target_state in ("APPROVED", "DEPLOYED"):
            if not m.leakage_checks_passed:
                msg = f"Cannot promote {model_version}: leakage_checks_passed is False"
                raise ModelPromotionError(msg)
            if not m.metrics:
                msg = f"Cannot promote {model_version}: evaluation metrics missing"
                raise ModelPromotionError(msg)
            if m.kind in ("PAYER_APP", "PAYEE_MULE") and m.calibration is None:
                msg = f"Cannot promote {model_version}: calibration metadata missing"
                raise ModelPromotionError(msg)
            if require_model_card and not m.model_card_path:
                msg = f"Cannot promote {model_version}: model_card_path missing"
                raise ModelPromotionError(msg)
            if not approved_by.strip():
                msg = "Approver identity is required for promotion"
                raise ModelPromotionError(msg)

        if target_state == "DEPLOYED":
            for existing in self.list_all(kind=m.kind):
                if existing.approval_state == "DEPLOYED" and existing.model_version != m.model_version:
                    retired = existing.model_copy(update={"approval_state": "RETIRED"})
                    (self.root / f"{retired.model_version}.manifest.json").write_text(
                        retired.model_dump_json(indent=2), encoding="utf-8"
                    )
                    self._append_event("model.retired", retired, {"replaced_by": model_version})

        updated = m.model_copy(
            update={
                "approval_state": target_state,
                "approved_by": approved_by,
                "approved_at": datetime.now(UTC),
            }
        )
        (self.root / f"{updated.model_version}.manifest.json").write_text(
            updated.model_dump_json(indent=2), encoding="utf-8"
        )
        self._append_event(
            "model.promoted", updated, {"target_state": target_state, "approved_by": approved_by}
        )
        return updated

    def rollback(self, *, kind: str, target_version: str, actor: str, reason: str) -> ModelManifest:
        """Roll back DEPLOYED model of `kind` to a previously approved/retired version."""
        current = self.get_deployed(kind)
        target = self.get(target_version)
        if target.kind != kind:
            msg = f"Kind mismatch: {target.kind} != {kind}"
            raise ModelPromotionError(msg)
        if target.approval_state not in ("APPROVED", "RETIRED", "DEPLOYED"):
            msg = f"Target rollback version {target_version} was never approved ({target.approval_state})"
            raise ModelPromotionError(msg)

        if current is not None and current.model_version != target_version:
            retired = current.model_copy(update={"approval_state": "RETIRED"})
            (self.root / f"{retired.model_version}.manifest.json").write_text(
                retired.model_dump_json(indent=2), encoding="utf-8"
            )

        restored = target.model_copy(
            update={
                "approval_state": "DEPLOYED",
                "approved_by": actor,
                "approved_at": datetime.now(UTC),
                "rollback_from_version": current.model_version if current else None,
            }
        )
        (self.root / f"{restored.model_version}.manifest.json").write_text(
            restored.model_dump_json(indent=2), encoding="utf-8"
        )
        self._append_event("model.rollback", restored, {"reason": reason, "actor": actor})
        return restored
