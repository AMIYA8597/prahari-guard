# PRAHARI — System Limitations & Operational Constraints

**Audit Date**: 2026-12-05 (Milestone 0 Baseline)

---

## 1. Domain & Regulatory Simulation Boundaries

1. **No Live Payment Rail Integration**: PRAHARI does not connect to NPCI UPI, IMPS, NEFT, or RTGS switches. All transactions ingested via `/v1/payments/score` or `/v1/ingest/*` are synthetic payloads representing fictional banks (`PRBA`, `PRBB`, `PRBC`).
2. **No Real Account Freezing or Reversal**: Approved hold records (`/v1/holds/*`) record maker-checker state transitions and emit simulated outbox webhook/notice events; they do not execute CBS liens, freezes, or chargebacks.
3. **No Live Interbank Consortium or Government Portals**: Consortium indicator sharing (`/v1/consortium/*`) and NCRP/STR payloads operate solely inside PRAHARI's synthetic database tables. Exported regulatory artifacts are marked `[DRAFT — NON-BINDING]` and are never submitted to FIU-IND, I4C, or RBI portals.
4. **Draft SOP & Legal Disclaimers**: Built-in SOP rules (`backend/config/sop/rbi_draft_2026_09_11.yaml`) model draft regulatory timelines and thresholds for research evaluation and must be reviewed by qualified bank compliance officers before any regulated deployment.
5. **Non-Binding AI Assistance**: `GroundedInvestigatorAgent` outputs are strictly analytical drafts requiring mandatory human review (`requires_human_review=True`). No model automatically freezes accounts or closes complaints.

---

## 2. Technical & Environment Limitations (Observed at Baseline)

1. **Local Docker / Postgres / Redis Offline on Current Host**:
   - Host `com.docker.service` (Docker Desktop Service) is `Stopped` and requires local Windows administrator privileges to start.
   - As a result, live Postgres RLS tests (`uv run poe test-int` — **24 collected integration/Redis tests**) and `docker build` cannot execute on this unprivileged shell unless Docker Desktop is started by the user.
   - All Part 1 backend unit, property, E2E scenario, security, schema-metadata, and performance tests run cleanly against fake/SQLAlchemy metadata harnesses, **not live Postgres 16 RLS policies** during Docker downtime.
2. **Synthetic Training & Evaluation Data (`ai/`)**:
   - All ML metrics in `ai/artifacts/reports/full_evaluation_summary.json` (LightGBM payer AUC, hybrid mule AUC, GNN metrics) are measured on the synthetic **ScamWorld** simulator, not real retail banking fraud datasets.
3. **LLM Runtime Dependency**:
   - `GroundedInvestigatorAgent` supports deterministic/local grounded summarization when no external LLM API key is configured, and external LLM synthesis requires configured credentials; prompt-injection sanitization and strict citation verification remain enforced in both modes.
4. **Notice Localization Status**:
   - Hindi (`hi`) and Bengali (`bn`) Jinja2 notice templates in `backend/config/notices/` carry `NEEDS_NATIVE_REVIEW` status per `KNOWN_LIMITATIONS.md`.
5. **Artifact Archive CLI**:
   - `prahari archive` executes safely in `--dry-run` mode without live cold object storage integration.
6. **Frontend Dependency Advisories**:
   - `docs/SECURITY_IMPLEMENTATION_STATUS.md` records upstream major-version npm advisories (`next`, `playwright`, `vitest`) requiring scheduled major upgrades with regression testing.
7. **Baseline Integration & E2E Gaps (Targeted by Part 5 Milestones 2–7)**:
   - Prior to Part 5 fixes: 2 of 5 `web` Playwright E2E tests fail (revoked static JWT reuse in `run_e2e_backend.py`; WCAG `label-content-name-mismatch` on `NotificationBell`), `web/src/types/api/openapi.d.ts` lags behind `docs/openapi.json`, `PaymentScoringService` defaults to YAML baseline instead of optional Part 2 ONNX inference, and several frontend detail/evidence pages lack direct backend endpoints.
