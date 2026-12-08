# PRAHARI Deterministic Demo Scenarios

All three multi-bank fraud scenarios below execute reproducibly via CLI (`uv --directory backend run prahari scenario run <name>`), pytest (`uv --directory backend run poe test-e2e`), and dev/demo REST API (`POST /v1/dev/scenarios/<name>:run`).

---

## 1. Executed CLI Verification Output (2026-12-05)

```text
scenario=digital_arrest passed=True metrics={'effective_hold_b_paise': 15000000, 'trace_recoverable_paise': 25000000, 'reasons_count': 6}
scenario=mule_ring passed=True metrics={'cluster_size': 2, 'payee_score': 0.97}
scenario=kirana_fp_guard passed=True metrics={'mule_score': 0.1545, 'hold_triggered': False}
```

---

## 2. Scenario Catalogue

| Scenario ID | Clinical / Scam Typology | Workflow Steps Verified | Measured Result |
| --- | --- | --- | --- |
| `digital_arrest` (`T-E2E-01`) | Senior citizen coercion / active call + 3-bank downstream layering (`PRBA` -> `PRBB` -> `PRBC`) | 1. Payer scored -> `TRUSTED_CONFIRM` required (`payer_scored:TRUSTED_CONFIRM`).<br>2. Downstream trace computes recoverable split (`25,000,000` paise).<br>3. Maker-checker holds placed (`effective_hold_b_paise=15,000,000` across ₹1.5L synthetic Tier-1).<br>4. Case progression + `CONTINUE_AND_REPORT`. | **PASSED** (`reasons_count=6`) |
| `mule_ring` (`T-E2E-02`) | Cross-bank mule network linkage & consortium intel escalation | 1. Disjoint-Set Union (`DSU`) ring resolution (`cluster_size=2`).<br>2. Consortium signal escalates confirmed mule (`dsu_cluster_confirmed_mule`, `payee_score=0.97`).<br>3. Subsequent victim transfer held (`victim_payment:HOLD_FOR_REVIEW`). | **PASSED** (`payee_score=0.97`) |
| `kirana_fp_guard` (`T-E2E-03`) | False-positive prevention on genuine high-fan-in kirana small merchant | 1. High small-ticket inbound volume evaluated by mule heuristic + policy.<br>2. Score stays low (`mule_score=0.1545`).<br>3. `hold_triggered=False` — benign merchant avoids disruption. | **PASSED** (`hold_triggered=False`) |

---

## 3. Interactive Browser Journeys (`web/e2e/journeys.spec.ts`)

Complementing backend scenarios, **6 Playwright full-stack E2E journeys (A, B, C, D/E, F, G)** exercise the Next.js UI + BFF proxy + FastAPI scoring/cases/holds/evidence/tracing/AI drafts/reporting/admin lifecycle end-to-end with zero console/page/network errors and zero serious/critical Axe accessibility violations.
