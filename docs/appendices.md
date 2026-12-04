# Prahari Backend — Appendices 2–4 (Question Bank, Glossary, References)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Appendices 2–4.

# APPENDIX 2 — INTERVIEW QUESTION BANK (answers grounded in Prahari)

**Fintech domain**
1. *What is APP fraud and why do bank controls miss it?* The victim authorises the payment, so authentication succeeds; the signal is behavioural (coaching, coercion, unusual payee, liquidity events) and must be caught before an instant, irrevocable transfer. RBI now says account takeover is negligible and most digital-payment fraud is APP fraud.
2. *What is a mule account; what kinds exist?* An account used, knowingly or unknowingly, to receive and layer fraud proceeds. Types: rented/recruited (witting), deceived (unwitting, e.g. "job" offers), opened with stolen or synthetic identities, reactivated dormant accounts, and complicit insiders.
3. *Walk me through a UPI payment.* Payer app (PSP) → payer's bank / PSP bank → NPCI UPI switch → beneficiary bank credits → confirmation; both legs share a 12-digit reference (RRN/UTR), which Prahari uses to follow money across banks.
4. *Explain RBI's draft mule-hold SOP.* ₹1,000+ suspicious transactions flagged by monitoring; amount-level temporary debit hold by default, account-level as last resort; immediate notice (or next day); 20 days to explain; decide in 10 days (with explanation) or 30 (without); remove, continue-and-report to NCRP, or follow LEA; auto-remove on day 31 without a statutory instruction; 60-day maximum; MIS, retention, nodal officers, STR obligations.
5. *Why amount-level holds by default?* Freezing an entire account harms livelihoods (gig workers, small merchants) and many flags are false positives; the SOP calls account-level holds a last resort — Prahari enforces it with maker-checker and justification, and measures the release-after-explanation rate as a customer-harm metric.
6. *What is DPIP and how does Prahari relate?* RBI/RBIH's planned Digital Payment Intelligence Platform giving the paying bank a real-time beneficiary risk score; Prahari simulates the idea with a consortium hub sharing keyed-hash identifiers and signals.
7. *STR vs NCRP?* STRs go to FIU-IND under anti-money-laundering law; NCRP/CFCFRMS (1930) is the cyber-fraud reporting and fund-freeze coordination channel. Prahari produces ready drafts for both and flags confirmed mules without STRs as a breach.
8. *What does RBI's FREE-AI framework ask of a system like this?* Trustworthy, fair, accountable, explainable AI with governance and incident reporting — hence reason codes, immutable decision evidence, shadow evaluation, human approval for AI drafts and harm metrics.

**System design and backend**
9. *How do you meet < 100 ms p95?* One Redis Lua round trip for all features, in-process cached policy and model, no graph work on the hot path (cached mule scores), single DB transaction for persistence, stage timers to find regressions; degraded mode when dependencies are slow.
10. *Why persist the decision before responding?* Auditability and reproducibility: a decision that changed money flow must be explainable later; trade-off is latency — configurable `async` mode would use a durable log at scale.
11. *How do you make scoring idempotent?* Unique `(tenant, txn_ref)` with request hash; replay returns the stored response; different payload → 409.
12. *Why a Postgres queue instead of Kafka?* Free tier and transactional simplicity: enqueue in the same transaction as the business change; `FOR UPDATE SKIP LOCKED` gives concurrent workers without double processing; the outbox keeps events consistent. At scale, swap the relay target for Kafka.
13. *How do timers work when the free host sleeps?* Deadlines are data (`next_deadline_at`); sweepers apply overdue transitions with the deadline as the effective time; pg_cron + pg_net and a GitHub ticker wake the API; lag is measured and SLA breaches recorded.
14. *How is multi-tenancy enforced?* Application scoping plus Postgres RLS with dedicated roles and `set_config('app.tenant_id', …, true)` per transaction; fails closed when unset; cross-tenant access returns 404; tested table by table.
15. *Why integer paise?* Floats cannot represent decimal currency exactly; integer paise make sums exact; allocations use largest-remainder rounding so totals are conserved.
16. *How do you prevent double decisions on a hold?* Optimistic locking with a `version` column (`UPDATE … WHERE version = :v`), plus state guards in a pure state machine; the loser gets 409.
17. *How is the audit log tamper-evident?* Per-tenant hash chain (SHA-256 over previous hash + canonical JSON), append-only triggers and grants, advisory lock for linear ordering, and a verification job/CLI that pinpoints the first broken sequence number.
18. *Explain your request signing.* Canonical string of method, path, query, timestamp, nonce and body hash; HMAC-SHA256 with a per-client secret; ±5-minute window and nonce cache stop replays; constant-time comparison.
19. *Why keyed HMAC for shared identifiers?* Mobile numbers are low-entropy; unkeyed hashes are reversible by brute force. Production would use an oblivious PRF so the hub never sees raw identifiers.
20. *How do you avoid training/serving skew?* Feature definitions live once in `prahari.domain.features` with a schema version stamped on every decision; Layer 2 imports the same code for offline features.

**Algorithms**
21. *Explain your sliding-window features.* Sorted sets for exact 1 h/24 h windows on low-frequency payer streams, hourly buckets for 7 days, HyperLogLog for distinct payers, Welford for running mean/variance of log-amounts — O(1) or O(log n) updates.
22. *How does the golden-hour trace work?* Event-driven simulation ordered by time: credits add taint lots, debits allocate taint by strategy (haircut/FIFO/LIFO), money follows RRN-linked legs across banks; conservation and temporal invariants are property-tested; recoverable = min(remaining taint, current balance); O(E log E).
23. *Haircut vs FIFO vs LIFO?* Haircut spreads taint by tainted share (neutral); FIFO lets clean older money leave first (lenient); LIFO assumes newest money leaves first (aggressive, fits fast-forwarding mules). Showing all three exposes assumption sensitivity.
24. *How do you find mule rings?* Union-find over links (shared device, same account, strong fund flow) with path compression and union by size — near-constant amortised time; stable cluster ids across runs.
25. *How does your rate limiter work?* GCRA: track a theoretical arrival time; allow if it is within the burst tolerance; one Redis Lua call per request; fallback in memory.
26. *How do you compute "end of next day" deadlines correctly?* Convert to IST date, add days, take 23:59:59.999 IST, convert to UTC; tests cover IST midnight boundaries; configurable to elapsed-24h mode.

**Testing and quality**
27. *How do you test a 60-day workflow?* Injected clocks and a Hypothesis `RuleBasedStateMachine` that fires random events and clock jumps while checking invariants (no hold beyond 60 days without LEA, exactly one notice, terminal states immutable).
28. *How do you test RLS?* Integration tests switch to the application role inside a transaction, set a different tenant, and assert zero visibility and failed writes for every tenant table.
29. *What are differential tests in your project?* Memory, Redis and Postgres feature stores receive identical random event streams and must return the same features.
30. *What would you change for production?* Separate scoring service, Kafka, Redis Cluster, KMS/HSM keys, OPRF identity matching, multi-AZ deployment in Indian regions, Temporal for long-running workflows, columnar analytics for MIS, formal model-risk governance.

---

# APPENDIX 3 — GLOSSARY

| Term | Meaning |
| --- | --- |
| APP fraud | Authorised push payment fraud: the victim is deceived into sending money themselves |
| Mule account | Account used to receive and layer proceeds of fraud |
| Layering | Moving money through many accounts to obscure its origin |
| RRN / UTR | Reference number shared by both legs of an interbank payment |
| PSP | Payment service provider (UPI app's sponsor bank / app provider) |
| VPA | Virtual payment address (UPI ID), e.g. `name@bank` |
| IFSC | Indian Financial System Code identifying a bank branch (first four letters = bank) |
| NPCI | National Payments Corporation of India, operator of UPI |
| DPIP | RBI's planned Digital Payment Intelligence Platform |
| MuleHunter.AI | RBIH's AI/ML mule-detection model used by banks |
| FRI | DoT's Financial Fraud Risk Indicator classifying mobile numbers by fraud risk |
| MNRL | DoT's Mobile Number Revocation List |
| NCRP / CFCFRMS | National Cyber Crime Reporting Portal / Citizen Financial Cyber Fraud Reporting and Management System (helpline 1930) |
| FIU-IND / STR | Financial Intelligence Unit–India / Suspicious Transaction Report |
| LEA | Law enforcement agency |
| Nodal officer | Bank officer responsible for SOP handling and grievances |
| Maker-checker | Two distinct people must create and approve a sensitive action |
| RLS | Postgres row-level security |
| Outbox pattern | Write events in the same DB transaction as the state change; publish them later |
| GCRA | Generic cell rate algorithm for rate limiting |
| Welford | Numerically stable online mean/variance algorithm |
| HyperLogLog | Probabilistic distinct-count sketch |
| Union-find (DSU) | Disjoint-set structure for connected components |
| Taint analysis | Tracking how much of a tainted amount flows through each account |
| OPRF | Oblivious pseudo-random function: matching identifiers without revealing them |
| FREE-AI | RBI's Framework for Responsible and Ethical Enablement of AI |
| DPDP | India's Digital Personal Data Protection Act 2023 and Rules 2025 |

---

# APPENDIX 4 — REFERENCES

Regulatory and market (verify the latest versions before relying on them; the SOP is a draft):
- RBI, Draft KYC Amendment Directions 2026 — SOP on Suspected Money Mule Accounts (11 Sep 2026): https://www.rbi.org.in/scripts/bs_viewcontent.aspx?Id=5170
- RBI press release on the draft (comments closed 2 Oct 2026): https://rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=63587
- RBI Discussion Paper, Exploring safeguards in digital payments to curb frauds (9 Apr 2026): https://rbi.org.in/Scripts/PublicationsView.aspx?id=23810
- Supreme Court directions on digital-arrest scams (4 Aug 2026), LiveLaw report: https://www.livelaw.in/top-stories/digital-arrest-scams-supreme-court-issues-directions-for-prevention-compensation-greivance-redressal-544292
- RBI FREE-AI Committee Report (13 Aug 2025): https://rbi.org.in/Scripts/PublicationReportDetails.aspx?ID=1306
- DPDP Rules 2025 phase dates (Grant Thornton guide): https://www.grantthornton.in/globalassets/1.-member-firms/india/assets/pdfs/flyers/privacy-compliance-guide-2025-3.pdf
- UPI November 2026 volumes (Business Today): https://www.businesstoday.in/latest/trends/photo/upi-in-november-about-9500-payments-every-second-and-a-record-824-million-a-day-570538-2026-12-01

Technical:
- AMLworld synthetic AML datasets, Altman et al., NeurIPS 2023: https://arxiv.org/abs/2306.16424
- RFC 9457 Problem Details for HTTP APIs: https://www.rfc-editor.org/rfc/rfc9457
- Supabase CLI, local development, migrations, pg_cron, pg_net, Vault, Supavisor and Auth JWT/JWKS: https://supabase.com/docs (read the current pages for each feature before implementing; behaviour changes between CLI versions)
- uv: https://docs.astral.sh/uv/ · Ruff: https://docs.astral.sh/ruff/ · Hypothesis stateful testing: https://hypothesis.readthedocs.io/ · Schemathesis: https://schemathesis.readthedocs.io/
