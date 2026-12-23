"""The ONNX graph that scores live payments is never loaded without a verified checksum."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ai.inference.loader import load_payer_artifact
from ai.models.payer.model import PayerLightGBMModel, validate_lightgbm_model_str
from ai.reproducibility import AI_ROOT, sha256_bytes

MANIFEST = AI_ROOT / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json"
MODEL_JSON = AI_ROOT / "artifacts" / "models" / "payer-lgbm-v1.lgbm.json"


def _variant(tmp_path: Path, **changes: object) -> Path:
    raw = json.loads(MANIFEST.read_text(encoding="utf-8"))
    raw.update(changes)
    out = tmp_path / "payer.manifest.json"
    out.write_text(json.dumps(raw), encoding="utf-8")
    return out


def test_onnx_without_checksum_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no onnx_artifact_sha256"):
        load_payer_artifact(_variant(tmp_path, onnx_artifact_sha256=None), warmup=False)


def test_onnx_with_wrong_checksum_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ONNX artifact checksum mismatch"):
        load_payer_artifact(_variant(tmp_path, onnx_artifact_sha256="0" * 64), warmup=False)


def test_verified_artifact_loads_and_scores() -> None:
    loaded = load_payer_artifact(MANIFEST, warmup=True)
    assert loaded.onnx_session is not None


def _minimal_tree_model(
    *,
    num_leaves: int = 3,
    split_feature: str = "0 1",
    left_child: str = "1 -1",
    right_child: str = "-3 -2",
    leaf_value: str = "0.1 0.2 0.3",
    max_feature_idx: int = 2,
) -> str:
    return (
        "tree\n"
        "version=v4\n"
        f"max_feature_idx={max_feature_idx}\n\n"
        "Tree=0\n"
        f"num_leaves={num_leaves}\n"
        f"split_feature={split_feature}\n"
        f"left_child={left_child}\n"
        f"right_child={right_child}\n"
        f"leaf_value={leaf_value}\n"
        "end of trees\n"
    )


def test_lightgbm_tree_validator_accepts_valid_and_real_model() -> None:
    validate_lightgbm_model_str(_minimal_tree_model(), n_features=3)
    raw = json.loads(MODEL_JSON.read_text(encoding="utf-8"))
    validate_lightgbm_model_str(raw["model_str"], n_features=len(raw["feature_names"]))


@pytest.mark.parametrize(
    ("kwargs", "pattern"),
    [
        ({"left_child": "99 -1"}, "internal child 99 out of bounds"),
        ({"right_child": "-99 -2"}, "leaf child -99 out of bounds"),
        ({"split_feature": "0 5"}, "split_feature=5 out of bounds"),
        ({"left_child": "1 0"}, "cycle or shared internal node"),
        ({"leaf_value": "0.1 0.2"}, "leaf_value count"),
        ({"max_feature_idx": 10}, "max_feature_idx=10 out of range"),
    ],
)
def test_lightgbm_tree_validator_rejects_crafted_trees(kwargs: dict[str, object], pattern: str) -> None:
    crafted = _minimal_tree_model(**kwargs)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match=pattern):
        validate_lightgbm_model_str(crafted, n_features=3)


def test_payer_model_load_rejects_crafted_model_str_even_with_valid_sha(tmp_path: Path) -> None:
    payload = {
        "format": "prahari-lgbm-v1",
        "feature_names": ["f0", "f1", "f2"],
        "random_state": 42,
        "model_str": _minimal_tree_model(left_child="99 -1"),
    }
    raw = json.dumps(payload).encode("utf-8")
    p = tmp_path / "crafted.lgbm.json"
    p.write_bytes(raw)
    with pytest.raises(ValueError, match="internal child 99 out of bounds"):
        PayerLightGBMModel.load(p, expected_sha256=sha256_bytes(raw))
