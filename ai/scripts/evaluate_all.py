"""Comprehensive Milestone 15 evaluation & CPU latency benchmark script."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

import numpy as np

from ai.inference.provider import LocalPayerRiskProvider, PaymentRiskContext
from ai.investigator import run_investigator_benchmark
from ai.rag import (
    DEFAULT_RAG_EVAL_CASES,
    InMemoryHybridRagStore,
    evaluate_rag_pipeline,
    load_prahari_policy_corpus,
)
from ai.reproducibility import AI_ROOT, portable_artifact_ref
from ai.scripts.generate_drift_report import run_drift_monitoring_demo
from prahari.domain.features.schema import FeatureSchemaFs1
from prahari.domain.scoring import SessionSignals


def benchmark_payer_inference_latency(*, n_iters: int = 250) -> dict[str, float]:
    """Measure end-to-end single-transaction ONNX + calibration + SHAP latency on CPU."""
    manifest_path = AI_ROOT / "artifacts" / "manifests" / "payer-lgbm-v1.manifest.json"
    provider = LocalPayerRiskProvider(
        manifest_path=manifest_path,
        prefer_onnx=True,
        require_approved=False,
        timeout_ms=250.0,
    )
    now = datetime(2026, 11, 25, 16, 0, tzinfo=UTC)
    ctx = PaymentRiskContext(
        tenant_id=uuid4(),
        payer_account_id=uuid4(),
        features=FeatureSchemaFs1(
            out_count_1h=4,
            out_count_24h=7,
            out_sum_24h_paise=2_000_000,
            new_payees_7d=3,
            payer_amount_stats_n=12,
            payer_amount_mean_log=6.6,
            payer_amount_m2_log=1.3,
            first_time_payee=True,
            payee_account_age_days=5,
            payee_local_mule_score=0.75,
        ),
        amount_paise=1_500_000,
        customer_age_years=62,
        hour_ist=20,
        session=SessionSignals(on_active_call=True, call_duration_seconds=360, screen_share_active=True),
        event_ts=now,
    )
    if provider._loaded is None:  # never time the YAML fallback and report it as ONNX latency
        msg = f"Payer model failed to load; refusing to benchmark the fallback: {provider._load_error}"
        raise RuntimeError(msg)
    # Warm-up
    for _ in range(10):
        provider.score_payment_sync(ctx)

    times_ms: list[float] = []
    for _ in range(n_iters):
        t0 = perf_counter()
        res = provider.score_payment_sync(ctx)
        times_ms.append((perf_counter() - t0) * 1000.0)
        if res.status != "AVAILABLE":
            msg = f"Benchmark iteration used {res.status}; latency would not describe the model"
            raise RuntimeError(msg)

    arr = np.asarray(times_ms, dtype=float)
    return {
        "iterations": float(n_iters),
        "p50_ms": round(float(np.percentile(arr, 50)), 4),
        "p95_ms": round(float(np.percentile(arr, 95)), 4),
        "p99_ms": round(float(np.percentile(arr, 99)), 4),
        "mean_ms": round(float(np.mean(arr)), 4),
        "meets_100ms_budget": float(np.percentile(arr, 99) < 100.0),
    }


def _load_json_if_exists(name: str) -> object:
    p = AI_ROOT / "artifacts" / "reports" / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


async def run_all_evaluations() -> dict[str, object]:
    latency = benchmark_payer_inference_latency(n_iters=250)

    rag_store = InMemoryHybridRagStore()
    rag_store.index_documents(load_prahari_policy_corpus())
    rag_eval = evaluate_rag_pipeline(rag_store, DEFAULT_RAG_EVAL_CASES)
    inv_eval = await run_investigator_benchmark()
    drift_json, drift_md = run_drift_monitoring_demo(preset="amount_smurfing", export_html=False)

    summary = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "payer_latency_cpu": latency,
        "payer_ablation": _load_json_if_exists("payer_baseline_ladder.json"),
        "mule_ablation": _load_json_if_exists("mule_tabular_baseline.json"),
        "graph_and_hybrid_ablation": _load_json_if_exists("graph_and_hybrid_ablation.json"),
        "onnx_export_verification": _load_json_if_exists("onnx_export_verification.json"),
        "rag_evaluation": rag_eval.model_dump(mode="json"),
        "investigator_benchmark": inv_eval.model_dump(mode="json"),
        "drift_report_paths": {
            "json": portable_artifact_ref(drift_json),
            "md": portable_artifact_ref(drift_md),
        },
    }
    out = AI_ROOT / "artifacts" / "reports" / "full_evaluation_summary.json"
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    summary = asyncio.run(run_all_evaluations())
    print(json.dumps(summary["payer_latency_cpu"], indent=2))
    print(json.dumps(summary["rag_evaluation"], indent=2))
    print(json.dumps(summary["investigator_benchmark"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
