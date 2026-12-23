# PRAHARI Scoped Regulatory & Policy RAG Design

## 1. Source Classification Taxonomy (`ai/rag/ingestion.py`)

Every indexed document is assigned an explicit regulatory/authority classification:
1. `FINAL_OFFICIAL_REGULATION` — binding statutory/regulatory instrument (`is_binding=True`, `is_draft=False`)
2. `OFFICIAL_GUIDANCE` — official regulator/FIU operational guidance (`is_binding=True`)
3. `DRAFT_REGULATION` — proposed/draft regulation (e.g., [rbi_draft_2026_09_11.yaml](../backend/config/sop/rbi_draft_2026_09_11.yaml)) — mandatory **`[DRAFT — NON-BINDING]`** prefix (`is_draft=True`, `is_binding=False`)
4. `CONSULTATION_DOCUMENT` — discussion papers / consultation notes — mandatory **`[DRAFT — NON-BINDING]`** prefix
5. `INTERNAL_POLICY` — bank/Prahari SOPs, Policy DSL YAML, and `sop-interpretation.md` — mandatory **`[INTERNAL POLICY]`** label
6. `RESEARCH_PUBLICATION` / `OTHER_REFERENCE` — **`[REFERENCE ONLY]`** non-statutory material

## 2. Structure-Aware Chunking (`ai/rag/chunking.py`)

- Parses Markdown headings (`#`..`####`) and tables so each `RagChunk` carries `section_path`, `chunk_index`, `sha256`, `authority_warning`, `tenant_scope`, and `approved_for_rag`.
- Prepends `authority_warning` directly into chunk content so downstream synthesis cannot accidentally strip draft status.

## 3. Embeddings & `pgvector` Compatibility (`ai/rag/embeddings.py`)

- Replaceable `TextEmbedder` Protocol (`dimension`, `embed_texts`).
- Default CPU implementation: `DeterministicHashedHybridEmbedder` (`dim=256`, unigram + bigram + char-4gram blake2b sublinear TF projection, L2-normalized). Zero synthetic random vectors, zero external API dependency.
- `pgvector_schema_ddl()` provides matching PostgreSQL `VECTOR(256)` schema with metadata columns (`institution`, `source_classification`, `is_draft`, `approved_for_rag`, `tenant_scope`).

## 4. Metadata Pre-Filtering & Injection Quarantine (`ai/rag/retrieval.py`, `reranking.py`)

- **Strict Pre-Filtering Before Similarity Scoring:** `approved_only=True`, `exclude_drafts`, `institution`, `allowed_classifications`, and `tenant_scope` (`SHARED` vs tenant-private) execute before cosine/lexical scoring, guaranteeing unapproved or foreign-tenant chunks can never be retrieved.
- **Quarantine Guard:** Scans retrieved text for prompt-injection phrases (`ignore previous instructions`, `override policy`, `<system>`, `call approve_hold`) while allowing negative compliance statements (e.g., `"MUST NOT execute account freezes"`).
- **Authority-Aware Reranking:** Reciprocal Rank Fusion + section heading bonus + authority prior (`FINAL_OFFICIAL_REGULATION` > `OFFICIAL_GUIDANCE` > `INTERNAL_POLICY` > `DRAFT_REGULATION`).

## 5. Grounded Retrieval Evaluation (`ai/rag/evaluation.py`)

Measured across 5 curated compliance & filtering test cases (`evaluate_rag_pipeline`):
- **`Hit@k`:** `1.0`
- **`MRR`:** `1.0`
- **`Filter Compliance Rate`:** `1.0` (computed only over the 2 cases that declare forbidden documents; `None` when no case does)
- **`Citation Validity Rate`:** `1.0` (every citation maps to a chunk that exists in the store, `store.chunks_by_id()`, and keeps its non-binding draft warning)

Re-run 2026-12-13. The `pmla-fiu-str-playbook` document is classified `INTERNAL_POLICY` (institution `PRAHARI_COMPLIANCE`): it is PRAHARI's own playbook, not FIU-IND guidance.
