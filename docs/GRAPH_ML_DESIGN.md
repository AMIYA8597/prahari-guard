# PRAHARI — Heterogeneous Transaction Graph ML Design

> **Milestone 0 Deliverable** | Heterogeneous `HeteroData` Construction, `GraphSAGE`, `GAT`, & Analyst Graph Explanations

---

## 1. Graph Schema (PyTorch Geometric `HeteroData`)

### Node Types (Pseudonymous / Synthetic IDs Only — Zero Raw PII)
- `ACCOUNT`: Account metadata & account-level tabular/temporal node features (age, profile class, recent credit/debit aggregates before cutoff).
- `DEVICE`: Pseudonymous device fingerprint (`device_net_id` / synthetic `dev_id`); degree and distinct-account linkage features.
- `MOBILE_IDENTIFIER`: Pseudonymous mobile identifier (`mobile_net_id` / synthetic `mob_id`); historical risk-tier prior (strictly prior to cutoff).
- `INSTITUTION`: Bank/PSP node (`PRBA`, `PRBB`, `PRBC`, etc.).

### Edge Types & Attributes
- `(ACCOUNT, TRANSFERRED_TO, ACCOUNT)`: `amount_log`, `rail_id`, `timestamp_epoch`, `time_since_prev_related`, `cross_institution_flag`.
- `(ACCOUNT, USED_DEVICE, DEVICE)` & reverse `(DEVICE, USED_BY_ACCOUNT, ACCOUNT)`: `first_seen_ts`, `last_seen_ts`, `usage_count`.
- `(ACCOUNT, SHARED_MOBILE_IDENTIFIER, MOBILE_IDENTIFIER)` & reverse: `first_seen_ts`, `last_seen_ts`, `confidence`.
- `(ACCOUNT, BELONGS_TO_INSTITUTION, INSTITUTION)` & reverse.
- `(ACCOUNT, RELATED_TO_ACCOUNT, ACCOUNT)`: explicit shared-entity or sequential pass-through links with provenance and confidence.

---

## 2. Temporal Cutoff & Anti-Leakage Guarantees

1. **Snapshot Cutoff (`cutoff_ts`):** Every graph build accepts a mandatory `cutoff_ts`. All transactions and relationship edges with `timestamp > cutoff_ts` are strictly excluded (`assert max_edge_ts <= cutoff_ts`).
2. **Label Separation:** Training node labels are only used on training split nodes; validation/test node labels are never visible in 1-hop/2-hop suspicious-neighbour features or message-passing targets.
3. **One graph per split (2026-12-13 retrain):** the hybrid pipeline builds a separate
   `HeteroData` at each split cutoff (train 0.65·T, val 0.80·T, cal 0.90·T, test T). GraphSAGE/GAT
   are trained only on the *train-cutoff* graph, for a fixed number of epochs and without reading
   val labels. Previously a single full-horizon graph was used, so edges after the train cutoff
   shaped the encoders.
4. **Out-of-fold stacking:** the hybrid XGBoost now stacks a single GNN *score*
   (`gnn_sage_score` / `gnn_gat_score`) instead of 32 embedding dimensions. Train rows receive
   out-of-fold scores (stratified K-fold over train accounts, K ≤ 5). Val/cal/test rows are scored
   by the full-train encoder on their own cutoff graph. Embedding axes are not comparable across
   fold models, which is why a scalar score is stacked. Embeddings are still extracted, with
   provenance, from the full-train encoder.
5. **Graph statistics:** neighbour status counts read every account's status but only where
   `observed_at <= cutoff`, so neighbours outside the split are no longer silently missing.
   Neighbour truncation sorts before taking the first 50 (no `PYTHONHASHSEED` dependence).
6. **Graph Manifest:** Every built graph stores `graph_version`, `dataset_version`, `cutoff_ts`, node/edge counts per type, feature schema version, and SHA-256 checksum.

---

## 3. Graph Neural Network Models

### 3.1 Heterogeneous GraphSAGE (`HeteroGraphSAGE`)
- **Architecture:** `HeteroConv` over `SAGEConv` layers (2 layers, `mean` aggregation, dropout 0.2): 64 hidden channels, then a 32-dim output embedding per node type (`ai/config/graph_model.yaml`, `ai/models/graph/graphsage.py`).
- **Training Objective:** Supervised binary cross-entropy (with `pos_weight` for class imbalance) on `ACCOUNT` training nodes, plus optional self-supervised link-prediction regularization on `TRANSFERRED_TO` edges.
- **Sampling:** Bounded neighbour fanout (`[15, 10]`) to keep CPU memory and runtime deterministic.

### 3.2 Heterogeneous GAT (`HeteroGAT`)
- **Architecture:** per-node-type input projection, then `HeteroConv` with `GATConv` (layer 1: 4 heads concatenated + LayerNorm; layer 2: 1 head, 32-dim output), `add_self_loops=False`, attention dropout. Edge attributes are not used (`ai/models/graph/gat.py`).
- **Selection:** the A3–A6 variant is chosen on **validation** PR-AUC (ties: lower calibrated val
  Brier, then fewer features). Test is scored once per variant, after selection, for reporting only.
- **Comparison Protocol:** Trained and evaluated on the **exact same** `HeteroData` snapshots, temporal cutoffs, and node splits as GraphSAGE, logging wall-clock training time, embedding extraction time, peak RSS memory, and downstream XGBoost hybrid PR-AUC.

### 3.3 Embedding Extraction & Versioning
- Embeddings are persisted with full provenance (`account_ref`, `embedding[0..D-1]`, `graph_version`, `model_version`, `feature_schema_version`, `cutoff_ts`, `generated_at`) and **never** consumed as unexplained raw vectors without metadata.

---

## 4. Analyst-Facing Graph Explainability

- **Deterministic Neighbourhood Evidence Extractor (v1):** Extracts bounded 1–2 hop subgraphs around flagged accounts before `cutoff_ts`, identifying:
  - `ELEVATED_FAN_IN_DIVERSITY` (distinct incoming senders & institutions)
  - `RAPID_PASS_THROUGH_CHAIN` (incoming -> outgoing pairs with short dwell time)
  - `SHARED_DEVICE_CLUSTER` (accounts linked via common `DEVICE` node)
  - `SHARED_MOBILE_CLUSTER` (accounts linked via common `MOBILE_IDENTIFIER` node)
  - `MULTI_HOP_SUSPICIOUS_NEIGHBOURS` (1-hop/2-hop flagged counterparties)
- **Strict Epistemic Guard:** Shared device/mobile links are explicitly labelled as **investigative signals requiring verification**, never as proof that two accounts share a controller.
