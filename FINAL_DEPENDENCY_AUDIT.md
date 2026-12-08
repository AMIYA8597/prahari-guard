# PRAHARI — Final Dependency Vulnerability Audit (`Milestone 6`)

**Audit Date**: 2026-12-05 (Asia/Kolkata)

---

## 1. Summary Across All Three Stacks

| Component | Audit Command | Production / Runtime Findings | Dev / Offline Experiment Findings | Classification |
| --- | --- | --- | --- | --- |
| **Backend (`backend/`)** | `uv run pip-audit` (in `backend/`) | **0** vulnerabilities across all PyPI packages (local editable `prahari 0.1.0.dev0` skipped as expected) | **0** | **PASS** |
| **Frontend (`web/`) — Prod** | `npm audit --omit=dev` | **0** vulnerabilities (`next@16.5.0`, `zod@4.6.7`, `eslint-config-next@16.5.0` remediated in M3) | — | **PASS** |
| **Frontend (`web/`) — Dev** | `npm audit` | — | **3** dev-only advisories (`1 moderate`, `2 critical`) in `vitest@3.2.7` transitive deps (`@vitest/mocker`, `tinypool`), requiring breaking `vitest@5.1.2` | **WARN (Dev-Only)** |
| **AI/ML (`ai/.venv`)** | `pip-audit -r scratch/ai_reqs.txt --no-deps --disable-pip` (`196` dists) | Unused by `backend/.venv` runtime (M5 proved `backend` fails over to YAML/template unless `ai/.venv` is explicitly added) | **75** known CVE entries (including alias duplicates) across **6 packages** (`mlflow 3.2.0`, `langchain-core 1.1.0`, `langgraph-checkpoint 3.0.1`, `langgraph-sdk 0.3.15`, `langsmith 0.4.52`, `pyarrow 21.0.0`) | **FAIL (Unaudited in Part 5 — New Finding `SEC-OPEN-06`)** |

---

## 2. Critical Part 5 Gap Identified: `ai/.venv` Was Never Audited by `pip-audit`

Part 5's `FINAL_PROJECT_REPORT.md` reported `pip-audit: zero reported vulnerabilities`, which accurately reflected **`backend/` only** (`uv run poe sec`). Independent Part 6 auditing of `ai/.venv` (`196` installed packages) via `pip-audit` surfaced **6 vulnerable packages**:

| Package | Installed Version | CVE Count (incl. aliases) | Fix Version(s) Available | Exposure Analysis |
| --- | --- | --- | --- | --- |
| **`mlflow`** | `3.2.0` | **53** entries (e.g., `PYSEC-2026-93/94/195/419/421/423-425/1639/1656/1660/2219-2222/2654-2661/3686-3687`, `GHSA-gqvg-gmmx-x4hm`, `CVE-2026-53995`, `CVE-2026-116691`) | `3.17.0` / `3.18.0` (partial; several unfixed/upstream tracking server CVEs) | Used only for offline experiment logging/training scripts; **MLflow tracking UI/server is NOT deployed or exposed in PRAHARI API/web runtime**. However, opening untrusted artifacts/URIs on developer hosts remains risky. |
| **`langchain-core`** | `1.1.0` | **9** entries (`PYSEC-2026-373/2193/2562/2563/2564`) | `1.3.3` | Imported by `ai/investigator/` LangGraph workflows; serialization/injection CVEs require staged upgrade + compatibility re-test (`41/41` AI tests) if `ai/` is enabled in shared runtimes. |
| **`langsmith`** | `0.4.52` | **7** entries (`PYSEC-2026-2555/2582/2583/2584`, `CVE-2026-59152`) | `0.8.18` | Tracing SDK (not active when external LangSmith disabled). |
| **`langgraph-checkpoint`** | `3.0.1` | **4** entries (`PYSEC-2026-2573`, `PYSEC-2026-2574`) | `4.1.1` | Checkpointer dependency; upgradeable in staged AI lockfile refresh. |
| **`pyarrow`** | `21.0.0` | **2** entries (`PYSEC-2026-113`) | `23.0.1` | Transitive data-frame binary dependency. |
| **`langgraph-sdk`** | `0.3.15` | **1** entry (`PYSEC-2026-4240`) | `0.4.4` | LangGraph client SDK. |

Per Part 6 non-negotiable rules (*"Do not blindly upgrade dependencies"*), these were **not** auto-upgraded without a dedicated AI compatibility test cycle; they are formally logged under **`SEC-OPEN-06`** in `OPEN_SECURITY_RISKS.md`.

---

## 3. Frontend Dependency Audit Details

- **Production advisories closed (`3 -> 0`)**: Upgrading `next` `15.5.29 -> 16.5.0`, `eslint-config-next` `15.5.29 -> 16.5.0`, and `zod` `3.25.76 -> 4.6.7` in Milestone 3 eliminated the transitive `postcss@8.4.31` SSRF/line-parsing advisories and `zod` DoS advisory. `npm audit --omit=dev` exits `0` with `0 vulnerabilities`.
- **Remaining dev-only advisories (`3`)**: `vitest@3.2.7` pulls `@vitest/mocker <=4.1.11` (`GHSA-82fw-gwwq-j7x9`, `GHSA-qxg6-89mg-rqv8`) and `tinypool <=2.1.1` (`GHSA-5gmw-xhrv-c9v3`, `GHSA-85c8-ppgw-ccpr`). Neither package enters the Next.js production build or runtime container. Upgrading requires breaking-major `vitest@5.1.2`.
