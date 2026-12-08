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
3. **Graph Manifest:** Every built graph stores `graph_version`, `dataset_version`, `cutoff_ts`, node/edge counts per type, feature schema version, and SHA-256 checksum.

---

## 3. Graph Neural Network Models

### 3.1 Heterogeneous GraphSAGE (`HeteroGraphSAGE`)
- **Architecture:** `to_hetero` / `HeteroConv` over `SAGEConv` layers (2 layers, mean/max aggregation, ReLU/GELU, LayerNorm, dropout) mapping heterogeneous node types into a shared `64`-dim embedding space.
- **Training Objective:** Supervised binary cross-entropy (with `pos_weight` for class imbalance) on `ACCOUNT` training nodes, plus optional self-supervised link-prediction regularization on `TRANSFERRED_TO` edges.
- **Sampling:** Bounded neighbour fanout (`[15, 10]`) to keep CPU memory and runtime deterministic.

### 3.2 Heterogeneous GAT (`HeteroGAT`)
- **Architecture:** `HeteroConv` with `GATv2Conv` / `GATConv` (4 attention heads, `add_self_loops=False` for bipartite edge types, edge-attribute projection where applicable, attention dropout).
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
