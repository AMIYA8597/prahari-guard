"""Config root resolution: one explicit root, never the working directory."""

from __future__ import annotations

from pathlib import Path

import pytest

from prahari.adapters.config_files import (
    CONFIG_DIR_ENV,
    config_dir,
    default_sop_config,
    load_sop_config,
    resolve_config_path,
)
from prahari.adapters.notify.notices import NoticeRenderer

_SOURCE_CONFIG = Path(__file__).resolve().parents[2] / "config"


def test_default_root_is_backend_config_and_ignores_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(CONFIG_DIR_ENV, raising=False)
    decoy = tmp_path / "config" / "sop"
    decoy.mkdir(parents=True)
    (decoy / "rbi_draft_2026_09_11.yaml").write_text("not: a valid sop\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert config_dir() == _SOURCE_CONFIG
    assert resolve_config_path("config/sop/rbi_draft_2026_09_11.yaml") == (
        _SOURCE_CONFIG / "sop" / "rbi_draft_2026_09_11.yaml"
    )
    assert load_sop_config().sop_version == default_sop_config().sop_version


def test_env_override_and_absolute_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CONFIG_DIR_ENV, str(tmp_path))
    assert config_dir() == tmp_path
    assert resolve_config_path("config/models/x.yaml") == tmp_path / "models" / "x.yaml"
    assert resolve_config_path("notices") == tmp_path / "notices"
    absolute = (tmp_path / "elsewhere.yaml").resolve()
    assert resolve_config_path(str(absolute)) == absolute

    # A missing explicit root fails loudly instead of silently falling back.
    with pytest.raises(FileNotFoundError):
        load_sop_config()


def test_notice_renderer_uses_config_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(CONFIG_DIR_ENV, str(_SOURCE_CONFIG))
    assert NoticeRenderer()._dir == _SOURCE_CONFIG / "notices"
