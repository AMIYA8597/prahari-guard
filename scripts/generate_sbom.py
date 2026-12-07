"""Generate a minimal CycloneDX 1.5 JSON SBOM across PRAHARI lockfiles (backend, ai, web)."""

from __future__ import annotations

import json
import re
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _parse_uv_lock(lock_path: Path, scope: str) -> list[dict[str, Any]]:
    if not lock_path.exists():
        return []
    data = tomllib.loads(lock_path.read_text(encoding="utf-8"))
    components: list[dict[str, Any]] = []
    for pkg in data.get("package", []):
        name = pkg.get("name")
        version = pkg.get("version")
        if not name or not version:
            continue
        components.append(
            {
                "type": "library",
                "name": f"{name}",
                "version": str(version),
                "purl": f"pkg:pypi/{name.lower()}@{version}",
                "properties": [{"name": "prahari:workspace", "value": scope}],
            }
        )
    return components


def _parse_npm_lock(lock_path: Path) -> list[dict[str, Any]]:
    if not lock_path.exists():
        return []
    data = json.loads(lock_path.read_text(encoding="utf-8"))
    packages = data.get("packages", {})
    seen: set[tuple[str, str]] = set()
    components: list[dict[str, Any]] = []
    for pkg_path, meta in packages.items():
        if not pkg_path or not isinstance(meta, dict):
            continue
        version = meta.get("version")
        if not version:
            continue
        name = re.sub(r"^.*node_modules/", "", pkg_path)
        key = (name, str(version))
        if key in seen:
            continue
        seen.add(key)
        components.append(
            {
                "type": "library",
                "name": name,
                "version": str(version),
                "purl": f"pkg:npm/{name}@{version}",
                "properties": [{"name": "prahari:workspace", "value": "web"}],
            }
        )
    return components


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else repo_root / "docs" / "sbom.cdx.json"

    components = [
        *_parse_uv_lock(repo_root / "backend" / "uv.lock", "backend"),
        *_parse_uv_lock(repo_root / "ai" / "uv.lock", "ai"),
        *_parse_npm_lock(repo_root / "web" / "package-lock.json"),
    ]

    bom = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(UTC).isoformat(),
            "component": {"type": "application", "name": "prahari-guard", "version": "0.1.0"},
        },
        "components": components,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bom, indent=2), encoding="utf-8")
    print(f"Generated CycloneDX SBOM at {out_path} ({len(components)} components)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
