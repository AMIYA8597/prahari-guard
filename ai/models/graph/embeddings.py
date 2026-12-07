"""Versioned node embedding extraction service with provenance metadata."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import pandas as pd
import torch
from torch_geometric.data import HeteroData

from ai.features.versioning import MULE_FEATURE_SCHEMA_VERSION
from ai.reproducibility import sha256_file


@dataclass(slots=True)
class ExtractedEmbeddings:
    embeddings_df: pd.DataFrame
    extraction_seconds: float
    embedding_dim: int
    manifest: dict[str, Any]


def extract_account_embeddings(
    *,
    encoder_model: Any,
    data: HeteroData,
    account_node_map: dict[str, int],
    graph_version: str,
    model_version: str,
    cutoff_ts: datetime,
    feature_schema_version: str = MULE_FEATURE_SCHEMA_VERSION,
    save_dir: str | Path | None = None,
) -> ExtractedEmbeddings:
    """Extract ACCOUNT embeddings and attach mandatory provenance metadata."""
    t0 = perf_counter()
    encoder_model.eval()
    with torch.no_grad():
        emb_tensor = encoder_model.encode(data)["ACCOUNT"].cpu().numpy()
    dur_s = perf_counter() - t0

    dim = int(emb_tensor.shape[1])
    inv_map = {idx: ref for ref, idx in account_node_map.items()}
    ordered_refs = [inv_map[i] for i in range(len(inv_map))]
    gen_at = datetime.now(UTC)

    emb_cols = {f"emb_{j}": emb_tensor[:, j].astype(float) for j in range(dim)}
    df = pd.DataFrame(
        {
            "account_ref": ordered_refs,
            "graph_version": graph_version,
            "model_version": model_version,
            "feature_schema_version": feature_schema_version,
            "cutoff_ts": cutoff_ts.isoformat(),
            "generated_at": gen_at.isoformat(),
            **emb_cols,
        }
    )

    manifest: dict[str, Any] = {
        "graph_version": graph_version,
        "model_version": model_version,
        "feature_schema_version": feature_schema_version,
        "cutoff_ts": cutoff_ts.isoformat(),
        "generated_at": gen_at.isoformat(),
        "num_accounts": len(df),
        "embedding_dim": dim,
        "extraction_seconds": round(dur_s, 4),
    }

    if save_dir is not None:
        out = Path(save_dir)
        out.mkdir(parents=True, exist_ok=True)
        pq_path = out / f"{model_version}_embeddings.parquet"
        df.to_parquet(pq_path, index=False)
        manifest["artifact_path"] = str(pq_path)
        manifest["artifact_sha256"] = sha256_file(pq_path)
        (out / f"{model_version}_embeddings.manifest.json").write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )

    return ExtractedEmbeddings(
        embeddings_df=df,
        extraction_seconds=round(dur_s, 4),
        embedding_dim=dim,
        manifest=manifest,
    )
