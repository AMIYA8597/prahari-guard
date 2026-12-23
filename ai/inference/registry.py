"""Model registry lifecycle, promotion gates, and atomic rollback preserving artifact history."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ai.reproducibility import AI_ROOT
from ai.schemas.model_schema import ModelApprovalState, ModelManifest

# Forward-only lifecycle. DEPLOYED is reachable only from APPROVED, so every deployment has
# passed an explicit approval; RETIRED is terminal for promote() (rollback() is the only way
# back, and it re-runs the gates).
_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "EXPERIMENT": frozenset({"TRAINED", "RETIRED"}),
    "TRAINED": frozenset({"VALIDATED", "CALIBRATED", "STAGING", "APPROVED", "RETIRED"}),
    "VALIDATED": frozenset({"CALIBRATED", "STAGING", "APPROVED", "RETIRED"}),
    "CALIBRATED": frozenset({"STAGING", "APPROVED", "RETIRED"}),
    "STAGING": frozenset({"APPROVED", "RETIRED"}),
    "APPROVED": frozenset({"DEPLOYED", "RETIRED"}),
    "DEPLOYED": frozenset({"RETIRED"}),
    "RETIRED": frozenset(),
}


class ModelPromotionError(ValueError):
    """Raised when a model fails mandatory governance checks for promotion."""


class LocalModelRegistry:
    """File-backed model registry enforcing promotion gates and auditable rollbacks."""

    def __init__(
        self,
        registry_dir: str | Path | None = None,
        *,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self.root = Path(registry_dir) if registry_dir else AI_ROOT / "artifacts" / "manifests"
        self.root.mkdir(parents=True, exist_ok=True)
        self.history_path = self.root / "registry_audit_log.jsonl"
        self._now: Callable[[], datetime] = now_fn or (lambda: datetime.now(UTC))

    def _path(self, model_version: str) -> Path:
        return self.root / f"{model_version}.manifest.json"

    def _write(self, manifest: ModelManifest) -> Path:
        """Write a manifest atomically (temp file + rename) so a crash never leaves half a file."""
        path = self._path(manifest.model_version)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        os.replace(tmp, path)
        return path

    def _append_event(self, action: str, manifest: ModelManifest, details: dict[str, Any]) -> None:
        entry = {
            "occurred_at": self._now().isoformat(),
            "action": action,
            "model_name": manifest.model_name,
            "model_version": manifest.model_version,
            "kind": manifest.kind,
            "approval_state": manifest.approval_state,
            "details": details,
        }
        with self.history_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

    def register(self, manifest: ModelManifest, *, registered_by: str | None = None) -> Path:
        """Store a manifest; ``registered_by`` becomes ``trained_by`` when the manifest has none.

        Refuses manifests whose computed ``leakage_checks_passed`` is false.
        """
        if registered_by is not None and not registered_by.strip():
            msg = "registered_by must be a non-empty identity"
            raise ModelPromotionError(msg)
        if not manifest.leakage_checks_passed:
            # The flag is computed by ai.evaluation.leakage_checks; a failing (or never-run) check
            # keeps the model out of the registry entirely, not only out of promotion.
            failed = [
                name
                for name, chk in ((manifest.leakage_report or {}).get("checks") or {}).items()
                if not chk.get("passed", False)
            ]
            msg = (
                f"Cannot register {manifest.model_version}: leakage_checks_passed is False (failed: {failed})"
            )
            raise ModelPromotionError(msg)
        if manifest.trained_by is None and registered_by is not None:
            manifest = manifest.model_copy(update={"trained_by": registered_by.strip()})
        path = self._write(manifest)
        self._append_event(
            "model.registered",
            manifest,
            {"manifest_path": path.name, "registered_by": registered_by},
        )
        return path

    def get(self, model_version: str) -> ModelManifest:
        path = self._path(model_version)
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

    @staticmethod
    def _check_gates(m: ModelManifest, *, actor: str, require_model_card: bool) -> None:
        """Governance gates shared by approval, deployment and rollback."""
        if not actor.strip():
            msg = "Approver identity is required for promotion"
            raise ModelPromotionError(msg)
        if not m.leakage_checks_passed:
            msg = f"Cannot promote {m.model_version}: leakage_checks_passed is False"
            raise ModelPromotionError(msg)
        if not m.metrics:
            msg = f"Cannot promote {m.model_version}: evaluation metrics missing"
            raise ModelPromotionError(msg)
        if m.kind in ("PAYER_APP", "PAYEE_MULE") and m.calibration is None:
            msg = f"Cannot promote {m.model_version}: calibration metadata missing"
            raise ModelPromotionError(msg)
        if require_model_card and not m.model_card_path:
            msg = f"Cannot promote {m.model_version}: model_card_path missing"
            raise ModelPromotionError(msg)

    @staticmethod
    def _check_separation_of_duties(m: ModelManifest, *, actor: str) -> None:
        if m.trained_by is None:
            msg = (
                f"Cannot approve {m.model_version}: trainer identity unknown; "
                "register it with registered_by first (separation of duties)"
            )
            raise ModelPromotionError(msg)
        if actor.strip().casefold() == m.trained_by.strip().casefold():
            msg = f"Cannot approve {m.model_version}: approver must differ from trainer {m.trained_by!r}"
            raise ModelPromotionError(msg)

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
        allowed = _ALLOWED_TRANSITIONS[m.approval_state]
        if target_state not in allowed:
            options = ", ".join(sorted(allowed)) or "none (use rollback)"
            msg = f"Cannot move {model_version} from {m.approval_state} to {target_state}; allowed: {options}"
            raise ModelPromotionError(msg)

        if target_state in ("APPROVED", "DEPLOYED"):
            self._check_gates(m, actor=approved_by, require_model_card=require_model_card)
            self._check_separation_of_duties(m, actor=approved_by)

        if target_state == "DEPLOYED":
            self._retire_other_deployed(m, replaced_by=model_version)

        update: dict[str, Any] = {"approval_state": target_state}
        if target_state == "APPROVED":
            # Only an approval records the approver; deploy/retire keep the original approval.
            update |= {"approved_by": approved_by.strip(), "approved_at": self._now()}
        updated = m.model_copy(update=update)
        self._write(updated)
        self._append_event(
            "model.promoted",
            updated,
            {"from_state": m.approval_state, "target_state": target_state, "actor": approved_by},
        )
        return updated

    def _retire_other_deployed(self, m: ModelManifest, *, replaced_by: str) -> None:
        for existing in self.list_all(kind=m.kind):
            if existing.approval_state == "DEPLOYED" and existing.model_version != m.model_version:
                retired = existing.model_copy(update={"approval_state": "RETIRED"})
                self._write(retired)
                self._append_event("model.retired", retired, {"replaced_by": replaced_by})

    def rollback(
        self,
        *,
        kind: str,
        target_version: str,
        actor: str,
        reason: str,
        require_model_card: bool = True,
    ) -> ModelManifest:
        """Roll back DEPLOYED model of `kind` to a previously approved version, re-running the gates."""
        if not reason.strip():
            msg = "A rollback reason is required"
            raise ModelPromotionError(msg)
        current = self.get_deployed(kind)
        target = self.get(target_version)
        if target.kind != kind:
            msg = f"Kind mismatch: {target.kind} != {kind}"
            raise ModelPromotionError(msg)
        if target.approval_state not in ("APPROVED", "RETIRED", "DEPLOYED") or target.approved_by is None:
            msg = f"Target rollback version {target_version} was never approved ({target.approval_state})"
            raise ModelPromotionError(msg)
        # The gates may have tightened since the original approval; a rollback must still pass them.
        self._check_gates(target, actor=actor, require_model_card=require_model_card)

        self._retire_other_deployed(target, replaced_by=target_version)
        restored = target.model_copy(
            update={
                "approval_state": "DEPLOYED",
                "rollback_from_version": current.model_version if current else None,
            }
        )
        self._write(restored)
        from_version = current.model_version if current else None
        self._append_event(
            "model.rollback",
            restored,
            {"reason": reason, "actor": actor, "from_version": from_version},
        )
        return restored
