# PRAHARI — AI/ML Limitations & Responsible Disclosure

> **Milestone 0 Deliverable** | Living register updated across Milestones 1–15

---

## 1. Synthetic Data & Dataset Mismatch Limitations

- **No Real Customer or Bank Data:** All datasets used in Layer 2 — **AMLworld**, **PaySim**, and **ScamWorld** — are synthetic or public benchmark simulations. Zero real bank accounts, IFSCs, phone numbers, or customer records are used.
- **No Production Accuracy Claims:** Metrics measured on ScamWorld, PaySim, or AMLworld validate engineering pipelines, temporal leakage resistance, calibration behaviour, and relative model ablations (e.g., tabular vs GraphSAGE/GAT). They **do not** prove real-world bank fraud detection rates.
- **Rail & Cultural Mismatch:** AMLworld models generic multi-bank laundering transfers and PaySim models mobile-money flows, neither of which captures Indian UPI/IMPS/NEFT/RTGS rails or Indian APP coercion typologies natively. ScamWorld bridges this gap synthetically, which introduces simulator assumptions documented in `docs/DATA_STRATEGY.md` and `docs/SCAMWORLD_SPECIFICATION.md`.

## 2. Label Delay & Incomplete Observation

- Real APP scams and mule accounts suffer from **delayed and incomplete reporting** (victims report hours or days later; some fraud goes unreported).
- ScamWorld separates `ground_truth_label` from `observed_label` so delayed-label degradation can be measured honestly rather than assuming instant ground-truth feedback.

## 3. Contextual Signal Constraints

- Signals such as `on_active_call`, `screen_share_active`, `remote_access_app_present`, and `liquidity_event_72h` represent **authorised or simulated telemetry inputs**. PRAHARI does not wiretap calls, read private messages, or claim psychological coercion detection from raw devices.
- Missing contextual signals are represented explicitly so models degrade cleanly when telemetry is absent.

## 4. Graph & GNN Limitations

- **Graph Leakage Risk:** If historical graph snapshots include future edges or test-period labels in neighbour features, metrics become artificially inflated. Strict `cutoff_ts` enforcement and automated leakage tests mitigate this.
- **Shared Identifier Ambiguity:** A shared `DEVICE` or `MOBILE_IDENTIFIER` edge indicates co-occurrence in synthetic/pseudonymous records; it is **not** proof of common beneficial ownership or fraud.
- **Inductive Cold-Start:** Newly opened accounts with zero transaction edges fall back primarily to tabular/attribute features until activity accumulates.

## 5. Calibration, Fairness & Customer Harm

- **Calibration Shift:** Probability calibration (Isotonic/Platt) assumes stationary class priors and feature distributions; under concept or prior shift, calibrated probabilities degrade and require monitoring via `ai/monitoring/`.
- **Demographic / Persona Fairness:** Personas (including `senior_citizen_70_plus`, `kirana_merchant`, `gig_worker`) influence ScamWorld behaviour parameters, **never** deterministic fraud rules. Subgroup false-positive and friction rates are evaluated explicitly to guard against disproportionate friction on seniors or small merchants.

## 6. LLM Investigator & RAG Limitations

- **Hallucination & Over-claiming:** LLMs can overstate risk scores as guilt or extrapolate ungrounded links. Strict evidence-ID validation, claim-category verification, and mandatory human approval gate every draft.
- **Multilingual Legal Precision:** Hindi (`hi`) and Bengali (`bn`) drafts use structured templates preserving amounts/references verbatim, but automated drafts are **not** certified legal translations and always require native human review.
- **Regulatory Status:** Draft RBI SOPs and discussion papers are clearly tagged `DRAFT_REGULATION` / `CONSULTATION_DOCUMENT` and must never be presented as binding statutory law.
