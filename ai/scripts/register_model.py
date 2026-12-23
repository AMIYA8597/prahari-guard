"""CLI script for governed model promotion and rollback checks via LocalModelRegistry."""

from __future__ import annotations

import argparse
import json

from ai.inference.registry import LocalModelRegistry


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage PRAHARI local model registry lifecycle.")
    parser.add_argument("--list", action="store_true", help="List all registered manifests.")
    parser.add_argument("--promote", type=str, default=None, help="Model version to promote.")
    parser.add_argument(
        "--state",
        type=str,
        default="APPROVED",
        choices=["STAGING", "APPROVED", "DEPLOYED", "RETIRED"],
        help="Target lifecycle state.",
    )
    parser.add_argument("--approver", type=str, default="ml-governance-review", help="Approver actor id.")
    parser.add_argument(
        "--set-trainer",
        type=str,
        default=None,
        metavar="VERSION",
        help="Record --approver as the trainer of VERSION (only if unset); approval then needs someone else.",
    )
    parser.add_argument("--rollback-kind", type=str, default=None, help="Model kind for rollback.")
    parser.add_argument("--rollback-to", type=str, default=None, help="Target version for rollback.")
    parser.add_argument("--reason", type=str, default="manual rollback test", help="Rollback reason.")
    args = parser.parse_args()

    registry = LocalModelRegistry()
    if args.set_trainer:
        current = registry.get(args.set_trainer)
        if current.trained_by is not None:
            print(f"trainer already recorded for {args.set_trainer}: {current.trained_by}")
            return 1
        registry.register(current, registered_by=args.approver)
        print(f"recorded trainer {args.approver!r} for {args.set_trainer}")
    elif args.promote:
        updated = registry.promote(
            model_version=args.promote,
            target_state=args.state,
            approved_by=args.approver,
        )
        print(json.dumps(updated.model_dump(mode="json"), indent=2))
    elif args.rollback_kind and args.rollback_to:
        restored = registry.rollback(
            kind=args.rollback_kind,
            target_version=args.rollback_to,
            actor=args.approver,
            reason=args.reason,
        )
        print(json.dumps(restored.model_dump(mode="json"), indent=2))
    else:
        rows = [
            {
                "model_name": m.model_name,
                "model_version": m.model_version,
                "kind": m.kind,
                "approval_state": m.approval_state,
                "leakage_checks_passed": m.leakage_checks_passed,
                "pr_auc": m.metrics.get("pr_auc"),
            }
            for m in registry.list_all()
        ]
        print(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
