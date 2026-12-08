# PRAHARI — Data Strategy, Provenance & Ingestion Quality

> **Milestone 2 Deliverable** | Anchored to `ai/data_ingestion/` and `ai/config/datasets.yaml`

---

## 1. Three-Source Data Strategy

PRAHARI separates public benchmark evaluation from Indian UPI-style APP scam & mule-network modelling using three distinct datasets, never conflating their scopes or labels:

| Dataset | Role in PRAHARI | Licence | Primary Limitations |
| --- | --- | --- | --- |
| **AMLworld** (Altman et al., NeurIPS 2023) | Public multi-bank laundering benchmark (fan-in, fan-out, scatter-gather, multi-hop graph) | `CDLA-Sharing-1.0` | Generic synthetic bank rails; no Indian UPI or APP social-engineering signals |
| **PaySim** (Lopez-Rojas et al., EMSS 2016) | Mobile-money amount, type, and velocity experimentation | `CC BY-SA 4.0` | No device/mobile graph structure; `isFraud` is **not** an Indian APP scam label; relative `step` hours |
| **ScamWorld** (`scamworld-v1.0.0`) | Configurable Indian UPI-style APP scam + mule-network + hard-negative ecosystem | MIT (Synthetic Internal) | 100% synthetic personas, fictional banks (`PRBA`..`PRBD`), simulated telemetry |

---

## 2. Provenance, Non-Mutation & Manifests

1. **Raw Immutability:** `ingest_amlworld_csv`, `ingest_paysim_csv`, and `ingest_scamworld_parquet` never edit or overwrite raw input files.
2. **Identifier Pseudonymisation:** Raw entity identifiers from public CSVs are hashed with SHA-256 prefixes (`AML_ACC_*`, `PS_ORIG_*`, `PS_DEST_*`) before writing processed Parquet.
3. **Formal Validation (`dataset_validation.py`):** Checks required columns, unique `txn_id`, strictly positive finite amounts, valid UTC timestamps, consistent currency codes, non-empty entity references, and allowed label sets.
4. **Checksummed Manifests (`manifests.py`):** Every dataset emits a JSON `DatasetManifest` recording `dataset_name`, `version`, `source`, `licence`, `checksum_sha256`, `row_count`, `column_schema`, `label_definition`, `time_range_start`, `time_range_end`, `transformation_version`, `class_distribution`, and `limitations`.
5. **Storage Boundary:** Large raw/processed Parquet datasets live under `ai/data/` (gitignored) and are **never** uploaded into the free-tier Supabase Postgres database. Only model metadata, risk snapshots (`mule_features`, `mule_scores`), and case/decision records reside in Postgres.

---

## 3. Label Semantics

- **AMLworld:** `ground_truth_label` maps `Is Laundering` (`0` / `1`).
- **PaySim:** `ground_truth_label` maps `isFraud` (`0` / `1`), with `observed_flag_label` (`isFlaggedFraud`) kept separate and `is_app_scam_label=False` enforced explicitly.
- **ScamWorld:** Strictly separates `ground_truth_label` (`LEGITIMATE`, `HARD_NEGATIVE`, `APP_SCAM`, `MULE_TRANSFER`) from delayed/incomplete `observed_label` (`UNREPORTED`, `SUSPECTED`, `REPORTED_FRAUD`, `CONFIRMED_MULE`, `CLEARED_GENUINE`).
