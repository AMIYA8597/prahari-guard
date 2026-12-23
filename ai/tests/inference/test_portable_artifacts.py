"""P3 item 24: artifact references are machine-independent and resolve on any OS."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

import ai.inference.loader as loader
import ai.reproducibility as repro

_MANIFESTS = Path(__file__).resolve().parents[2] / "artifacts" / "manifests"
_PATH_KEYS = ("artifact_path", "onnx_artifact_path", "calibrator_artifact_path")


def _fake_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "ai"
    (root / "artifacts" / "models").mkdir(parents=True)
    (root / "artifacts" / "models" / "m.onnx").write_bytes(b"x")
    monkeypatch.setattr(loader, "AI_ROOT", root)
    monkeypatch.setattr(repro, "AI_ROOT", root)
    return root


def test_relative_reference_resolves_under_ai_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _fake_root(tmp_path, monkeypatch)
    got = loader._resolve_portable_artifact("artifacts/models/m.onnx", "models")
    assert got == (root / "artifacts" / "models" / "m.onnx").resolve()


def test_legacy_windows_path_from_another_machine_falls_back_to_file_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fake_root(tmp_path, monkeypatch)
    legacy = "Z:" + "\\".join(["", "elsewhere", "ai", "artifacts", "models", "m.onnx"])
    got = loader._resolve_portable_artifact(legacy, "models")
    # On POSIX a naive Path(...).name would be the whole string; Windows parsing fixes that.
    assert got == (root / "artifacts" / "models" / "m.onnx").resolve()


def test_relative_reference_cannot_escape_ai_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _fake_root(tmp_path, monkeypatch)
    (tmp_path / "secret.json").write_text("{}", encoding="utf-8")
    got = loader._resolve_portable_artifact("../secret.json", "models")
    assert got.is_relative_to(root.resolve())
    assert not got.exists()


def test_portable_ref_is_relative_posix_inside_root_and_absolute_outside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _fake_root(tmp_path, monkeypatch)
    assert repro.portable_artifact_ref(root / "artifacts" / "models" / "m.onnx") == "artifacts/models/m.onnx"
    outside = tmp_path / "outside" / "x.json"
    assert repro.portable_artifact_ref(outside) == str(outside.resolve())


@pytest.mark.parametrize("manifest", sorted(_MANIFESTS.glob("*.manifest.json")), ids=lambda p: p.name)
def test_tracked_manifests_hold_no_absolute_paths(manifest: Path) -> None:
    data = json.loads(manifest.read_text(encoding="utf-8"))
    values = [data.get(k) for k in _PATH_KEYS] + [
        (data.get("calibration") or {}).get("calibrator_artifact_path")
    ]
    for value in filter(None, values):
        assert not PureWindowsPath(value).is_absolute(), value
        assert not PureWindowsPath(value).drive, value
        assert not PurePosixPath(value).is_absolute(), value
        assert ".." not in PurePosixPath(value).parts, value
