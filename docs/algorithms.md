# Prahari Backend — Algorithms (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S9.

## S9. Algorithms (implement exactly; each has unit + property tests)

### S9.1 Identifier normalisation and keyed hashing

```python
def normalise(id_type: IdType, raw: str) -> str:
    if id_type is IdType.MOBILE:      # Indian mobile → E.164
        digits = re.sub(r"\D", "", raw)
        if len(digits) == 12 and digits.startswith("91"): digits = digits[2:]
        if len(digits) == 11 and digits.startswith("0"):  digits = digits[1:]
        if not re.fullmatch(r"[6-9]\d{9}", digits): raise InvalidIdentifier
        return "+91" + digits
    if id_type is IdType.VPA:         # handle@psp, case-insensitive
        v = raw.strip().lower()
        if not re.fullmatch(r"[a-z0-9.\-_]{2,256}@[a-z][a-z0-9]{1,63}", v): raise InvalidIdentifier
        return v
    if id_type is IdType.ACCOUNT:     # "IFSC:accountnumber" — keep leading zeros
        ifsc, acct = raw.split(":", 1)
        return f"{ifsc.strip().upper()}:{re.sub(r'\s', '', acct)}"
    if id_type is IdType.DEVICE:
        return raw.strip().lower()

def blind_index(key: bytes, id_type: IdType, value: str) -> bytes:        # bank-local lookup
    return hmac.new(key, f"{id_type}:{normalise(id_type, value)}".encode(), "sha256").digest()

def net_id(consortium_key: bytes, id_type: IdType, value: str) -> bytes:  # cross-bank matching
    return hmac.new(consortium_key, f"{id_type}:{normalise(id_type, value)}".encode(), "sha256").digest()
```

**Why keyed HMAC and not plain SHA-256:** Indian mobile numbers have about 4 × 10⁹ possibilities, so an unkeyed hash can be reversed by brute force in minutes. A secret key makes dictionary attacks infeasible without the key. Production upgrade (Layer 4): an oblivious PRF so the hub never sees raw identifiers and banks never hold the key.

### S9.2 Sliding-window velocity (payer side)

- Recent outgoing attempts per payer: Redis sorted set `vel:{tenant}:{payer}` with score = epoch ms, member = `{decision_id}:{amount_paise}`. On write: `ZADD`, then `ZREMRANGEBYSCORE` older than 24 h, `EXPIRE` 25 h.
- 1-hour and 24-hour count/sum: `ZRANGEBYSCORE` over the window, summing amounts parsed from members (payers make few payments a day, so this is exact and cheap).
- 7-day aggregates: hourly buckets `vel7:{tenant}:{payer}:{yyyymmddhh}` as hashes `{c, s}` with `HINCRBY`, TTL 8 days; read 168 buckets in the Lua script only when the 7-day feature is requested (otherwise use a daily rollup hash).
- Memory and Postgres implementations compute the same values from in-process structures and SQL aggregates respectively; differential tests assert equality on random sequences.

### S9.3 Running statistics on log-amount (Welford)

```python
@dataclass(frozen=True)
class Welford:
    n: int = 0; mean: float = 0.0; m2: float = 0.0
    def push(self, x: float) -> "Welford":
        n = self.n + 1; d = x - self.mean; mean = self.mean + d / n
        return Welford(n, mean, self.m2 + d * (x - mean))
    def std(self) -> float | None:
        return math.sqrt(self.m2 / (self.n - 1)) if self.n >= 2 else None

def amount_z(stats: Welford, amount_paise: int) -> float | None:
    x = math.log1p(amount_paise / 100)                 # rupees, log scale tames heavy tails
    s = stats.std()
    return None if stats.n < 5 or not s or s < 1e-6 else (x - stats.mean) / s
```
Floats are allowed **only** for statistics, never for money. Stats update on `EXECUTED` outcomes (not attempts), so scams being attempted do not poison the baseline.

### S9.4 Distinct counts

Redis: `PFADD dp:{tenant}:{account}:{yyyymmdd} <payer_net_id>` (TTL 3 days); 24-hour distinct ≈ `PFCOUNT` of today and yesterday keys (documented approximation, standard error about 0.81%). Memory/Postgres implementations are exact (`COUNT(DISTINCT …)` over the window). Tests allow a tolerance only for the Redis implementation.

### S9.5 Dwell time and pass-through ratio (mule features, FIFO matching)

```python
def update_dwell(state: InflowQueue, event: Txn, window=timedelta(hours=1)) -> DwellUpdate:
    # state.lots: deque of [arrived_at, remaining_paise] for recent credits (≤ 200 lots, ≤ 72 h)
    if event.direction is CREDIT:
        state.lots.append([event.at, event.amount]); return DwellUpdate.none()
    remaining = event.amount; matched = []
    while remaining > 0 and state.lots:
        lot = state.lots[0]; take = min(remaining, lot[1])
        matched.append((event.at - lot[0], take)); lot[1] -= take; remaining -= take
        if lot[1] == 0: state.lots.popleft()
    # dwell samples weighted by amount; keep the last 50 samples for a running median
    return DwellUpdate(samples=matched,
                       fast_out_paise=sum(t for d, t in matched if d <= window))

pass_through_ratio_1h = fast_out_paise_24h / max(inflow_paise_24h, 1)
median_dwell_minutes  = weighted_median(last_50_samples)
```

### S9.6 Baseline payer model (heuristic, labelled as such)

`backend/config/models/baseline_payer_v1.yaml`:
```yaml
name: baseline_payer
version: 1.0.0
kind: PAYER_APP
feature_schema_version: fs-1
note: "Hand-set heuristic prior for the demo. NOT learned. Replaced by the Layer 2 champion."
intercept: -3.2
weights:
  first_time_payee: 0.9
  amount_z_ge_3: 1.1
  liquidity_event_72h: 1.4
  on_active_call: 1.6
  screen_share_active: 1.2
  remote_access_app: 1.0
  new_device: 0.6
  night_time: 0.4
  senior_high_value: 0.8
  high_velocity_1h: 0.7
  many_new_payees_7d: 0.6
  cumulative_outflow_24h_high: 0.8
indicator_thresholds:
  high_velocity_1h_count: 4
  many_new_payees_7d: 3
  cumulative_outflow_24h_multiple: 5      # × payer's 30-day median daily outflow
  senior_age: 70
  senior_high_value_paise: 5000000
```
`score = sigmoid(intercept + Σ wᵢ·xᵢ)`; reasons = indicators that fired, ordered by `wᵢ·xᵢ` (top 5). Example: on a call + broken FD + first-time payee + amount spike → z = −3.2 + 1.6 + 1.4 + 0.9 + 1.1 = 1.8 → score ≈ 0.86. Unit tests pin these numbers.

### S9.7 Baseline mule model

`baseline_mule_v1.yaml`: intercept −3.5; weights: `account_young_30d` 0.9, `fan_in_ge_5_24h` 1.0, `multi_bank_ge_3_24h` 0.8, `pass_through_ge_0_8` 1.5, `median_dwell_le_30m` 1.0, `declared_ratio_ge_5` 1.2, `dormant_reactivated` 0.9, `new_device_before_burst` 0.6. Same scoring and reason method.

### S9.8 Payee risk fusion

```python
CONSORTIUM_PRIOR = {"CLEARED": 0.05, "WATCH": 0.40, "SUSPECT": 0.75, "CONFIRMED_MULE": 0.97}
MOBILE_PRIOR     = {"MEDIUM": 0.50, "HIGH": 0.75, "VERY_HIGH": 0.90}

def payee_score(local: float | None, consortium: str | None, mobile: str | None, revoked: bool) -> Fused:
    parts = [("local", local),
             ("consortium", CONSORTIUM_PRIOR.get(consortium)),
             ("mobile", MOBILE_PRIOR.get(mobile)),
             ("revoked", 0.95 if revoked else None)]
    parts = [(k, v) for k, v in parts if v is not None]
    if not parts: return Fused(score=0.0, reasons=[], basis="NO_SIGNAL")
    if consortium == "CLEARED" and local is not None:           # cleared overrides stale suspicion
        parts = [p for p in parts if p[0] != "consortium"]
    k, v = max(parts, key=lambda p: p[1])
    return Fused(score=v, reasons=reasons_for(parts), basis=k)
```
Priors live in config. `local` exists only when the payee banks with the same tenant; for other banks the consortium fills the gap (the DPIP idea).

### S9.9 Policy evaluation

```python
def evaluate(policy: CompiledPolicy, facts: Facts) -> PolicyResult:
    fired = [r for r in policy.rules if r.condition.holds(facts)]      # evaluate all rules
    actions = {r.then.action for r in fired if r.then.action}
    obligations = {r.then.obligation for r in fired if r.then.obligation}
    if Obligation.TRUSTED_CONFIRM in obligations and not facts["customer.has_effective_trusted_contact"]:
        obligations -= {Obligation.TRUSTED_CONFIRM}; obligations |= {Obligation.DELAY, Obligation.WARN}
        extra_reasons = ["TRUSTED_CONTACT_UNAVAILABLE"]
    implied = {OBLIGATION_TO_ACTION[o] for o in obligations}
    action = max(actions | implied | {Action.ALLOW}, key=PRECEDENCE.__getitem__)
    delay = max((r.then.delay_seconds for r in fired if r.then.delay_seconds), default=None)
    return PolicyResult(action, sorted(obligations), delay, ordered_reasons(fired, extra_reasons, facts))
```
`Condition.holds` is a small recursive interpreter over the validated tree. Compile once per policy version (thresholds resolved, facts type-checked) and cache by `content_hash`.

### S9.10 SOP deadline calculator (pure)

```python
IST = ZoneInfo("Asia/Kolkata")
def date_ist(t: datetime) -> date: return t.astimezone(IST).date()
def eod_ist(d: date) -> datetime: return datetime.combine(d, time(23, 59, 59, 999000), IST).astimezone(UTC)
def sod_ist(d: date) -> datetime: return datetime.combine(d, time(0, 0), IST).astimezone(UTC)

def deadline(start: datetime, days: int, mode: DayCounting) -> datetime:
    return eod_ist(date_ist(start) + timedelta(days=days)) if mode is DayCounting.CALENDAR_DAYS_IST \
           else start + timedelta(days=days)

def notice_due(at: datetime, has_digital_contact: bool, cfg: SopConfig) -> datetime:
    return at + timedelta(minutes=cfg.notify.digital_sla_minutes) if has_digital_contact \
           else eod_ist(date_ist(at) + timedelta(days=1))

def next_deadline(h: HoldView, cfg: SopConfig) -> tuple[datetime, DeadlineKind] | None:
    candidates = [...]   # only deadlines relevant to h.state that are not yet satisfied
    return min(candidates, default=None)
```
Tests include IST midnight boundaries (e.g. hold placed at 23:59 IST, at 00:01 IST, and at 18:29:59 UTC which is 23:59:59 IST).

### S9.11 Golden-hour trace (event-driven taint propagation)

```python
@dataclass
class Lot: arrived_at: datetime; remaining: int; hop: int; origin_path: tuple[str, ...]

def trace(seeds: list[Credit], strategy: Strategy, p: TraceParams, src: NetworkLedger) -> TraceResult:
    events = []                                   # heap of (time, kind_order, seq, event); CREDIT=0 < DEBIT=1
    for s in seeds: heappush(events, (s.at, 0, next(seq), CreditEvt(s.account, s.amount, hop=1, path=())))
    nodes: dict[AccountKey, NodeState] = {}; exited = untraceable = dropped = 0; truncated = False
    while events:
        t, _, _, ev = heappop(events)
        if isinstance(ev, CreditEvt):
            node = nodes.get(ev.account)
            if node is None:
                if len(nodes) >= p.max_nodes: truncated = True; untraceable += ev.amount; continue
                node = nodes[ev.account] = NodeState(first_taint_at=t)
                horizon = min(t + p.window, p.now)
                for d in src.debits(ev.account, after=t, until=horizon, limit=p.max_debits_per_node):
                    heappush(events, (d.at, 1, next(seq), DebitEvt(ev.account, d)))
            node.lots.append(Lot(t, ev.amount, ev.hop, ev.path + (ev.account.key,)))
        else:                                       # DebitEvt
            node = nodes[ev.account]; d = ev.debit
            tainted = sum(l.remaining for l in node.lots)
            if tainted == 0: continue
            balance_before = d.balance_after + d.amount if d.balance_after is not None else max(tainted, d.amount)
            if strategy is Strategy.LIFO:    moved = min(d.amount, tainted)
            elif strategy is Strategy.FIFO:  moved = min(tainted, max(0, d.amount - max(0, balance_before - tainted)))
            else:                            moved = min(tainted, d.amount * tainted // max(balance_before, 1))  # HAIRCUT
            take_from_lots(node.lots, moved, strategy)          # newest-first / oldest-first / largest-remainder pro-rata
            hop = max(l.hop for l in node.lots) if node.lots else 1
            if moved < p.min_follow_paise:          dropped += moved
            elif d.rail in EXIT_RAILS:              exited += moved; node.exits.append((d, moved))
            elif (cp := src.resolve_counterparty(d)) is None: untraceable += moved
            elif hop + 1 > p.max_hops:              untraceable += moved
            else: heappush(events, (d.at, 0, next(seq), CreditEvt(cp, moved, hop + 1, ())))
    recs = []
    for key, node in nodes.items():
        remaining = sum(l.remaining for l in node.lots)
        recoverable = min(remaining, max(0, src.current_balance(key)))
        if recoverable >= p.min_hold_paise:          # SOP threshold ₹1,000
            recs.append(Rec(key, hop=min(l.hop for l in node.lots), tainted=remaining,
                            recoverable=recoverable, first_arrival=node.first_taint_at))
    recs.sort(key=lambda r: (-r.recoverable, r.hop, r.first_arrival))
    return TraceResult(recs, exited, untraceable, dropped, truncated)
```

Parameters (defaults): `window=72h`, `max_hops=6`, `max_nodes=500`, `max_debits_per_node=200`, `min_follow_paise=10000` (₹100), `min_hold_paise=100000` (₹1,000). `EXIT_RAILS = {ATM_CASH, CARD_POS, CARD_ECOM}` plus counterparties outside the consortium. `resolve_counterparty` joins the debit leg to the credit leg through the shared `rrn` in network scope.

**Conservation invariant (property test):** `Σ seeds = Σ remaining taint + exited + untraceable + dropped`, exactly in paise, for every strategy, for random graphs including cycles, self-loops, same-timestamp events and missing balances. **Temporal invariant:** money is never propagated through a debit that happened before the tainted credit arrived. Complexity O(E log E) in events processed.

**Strategy meaning (for interviews):** LIFO assumes the newest money leaves first (aggressive; fits mules who forward immediately). FIFO assumes the oldest money leaves first (lenient to account holders with prior balance). HAIRCUT spreads taint in proportion to the tainted share of the balance (neutral; common in forensic accounting and blockchain tracing).

### S9.12 Consortium clustering (union-find)

```python
class DSU:
    def __init__(self): self.parent: dict[bytes, bytes] = {}; self.size: dict[bytes, int] = {}
    def find(self, x):
        self.parent.setdefault(x, x); self.size.setdefault(x, 1)
        root = x
        while self.parent[root] != root: root = self.parent[root]
        while self.parent[x] != root: self.parent[x], x = root, self.parent[x]   # path compression
        return root
    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra == rb: return
        if self.size[ra] < self.size[rb]: ra, rb = rb, ra                        # union by size
        self.parent[rb] = ra; self.size[ra] += self.size[rb]
```
Union every `consortium_links` row with `link_type in (SAME_ACCOUNT, SHARED_DEVICE)` or `FUND_FLOW` with weight ≥ threshold. Cluster risk: `CONFIRMED_MULE` if ≥ 2 confirmed members, `SUSPECT` if ≥ 1 confirmed or ≥ 3 suspects, else `WATCH`. Cluster ids are stable: reuse the id held by the majority of members from the previous run. Near-constant amortised time per operation.

### S9.13 Hash-chained audit log

```python
def canonical(entry: dict) -> bytes:
    return json.dumps(entry, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()

async def append(conn, tenant_id, entry) -> None:
    await conn.execute(text("select pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                       {"k": f"audit:{tenant_id or 'platform'}"})
    prev = await last_entry(conn, tenant_id)            # (seq, hash) or (0, b"\x00"*32)
    seq = prev.seq + 1
    body = {**entry, "tenant_id": str(tenant_id) if tenant_id else None, "seq": seq}
    h = hashlib.sha256(prev.hash + canonical(body)).digest()
    await insert_audit(conn, body, prev_hash=prev.hash, hash=h)

def verify(rows) -> VerifyResult:                        # CLI: prahari verify-audit --tenant PRBA
    prev = b"\x00" * 32
    for r in rows:                                       # ordered by seq
        if r.prev_hash != prev or sha256(prev + canonical(r.body)).digest() != r.hash:
            return VerifyResult(ok=False, broken_at=r.seq)
        prev = r.hash
    return VerifyResult(ok=True, broken_at=None)
```
Payloads never contain PII (IDs and codes only).

### S9.14 Postgres job queue

```sql
-- claim (worker), n = batch size, lease = 60 s
update prahari.jobs j set status = 'RUNNING', locked_by = :worker, locked_until = :now + interval '60 seconds',
       attempts = j.attempts + 1
where j.id in (select id from prahari.jobs
               where status = 'QUEUED' and run_at <= :now
               order by priority, run_at
               limit :n for update skip locked)
returning j.*;

-- reclaim expired leases
update prahari.jobs set status = 'QUEUED', locked_by = null, locked_until = null
where status = 'RUNNING' and locked_until < :now;
```
On failure: `run_at = now + min(cap, base × 2^attempts) × uniform(0.5, 1.5)` (base 5 s, cap 15 min); after `max_attempts` → `DEAD` + metric + alert. Handlers are idempotent and receive `(job, clock, uow)`. Each handler declares its tenant handling: tenant-scoped (runs inside `tenant_tx(job.tenant_id)`), network-scoped, or platform-scoped.

### S9.15 Transactional outbox relay

Inside the business transaction: insert into `outbox`. Relay (job `outbox.relay`, also run each tick): `select … where published_at is null order by occurred_at limit 200 for update skip locked`; for each event and each subscriber registered for its topic, insert a job with `dedupe_key = f"{event.id}:{handler}"`; set `published_at`. Consumers are idempotent on `(event_id, handler)`.

Topics: `payment.decided`, `payment.state_changed`, `transaction.ingested`, `mule.score_changed`, `alert.raised`, `case.closed`, `hold.state_changed`, `hold.notice_due`, `complaint.received`, `trace.completed`, `consortium.signal`, `policy.activated`, `model.promoted`.

### S9.16 Rate limiting (GCRA)

Per principal (API client or user) and per route class (`score`, `ingest`, `default`). Redis Lua implementing GCRA (`tat = max(tat, now) + emission_interval`; reject if `tat - now > burst_tolerance`), with an in-memory fallback for single-instance demos. Limits from settings (e.g. score: 200 req/s burst 400 locally). Response `429` with `Retry-After` and `RateLimit-*` headers.

### S9.17 Idempotency

```
1. Require Idempotency-Key on all POSTs that create or change state (except /payments/score, which uses txn_ref).
2. hash = sha256(method + path + canonical_json(body)).
3. INSERT idempotency_keys(status=IN_PROGRESS) ON CONFLICT DO NOTHING.
   - Inserted → run the handler, then store status=COMPLETED and the response in a separate transaction (not atomic with the handler's writes; a crash in between leaves an IN_PROGRESS key that is reclaimed after `IDEMPOTENCY_IN_PROGRESS_LEASE_SECONDS`).
   - Conflict and row COMPLETED and hash equal → return stored response, header Idempotent-Replayed: true.
   - Conflict and hash differs → 409 idempotency_conflict.
   - Conflict and IN_PROGRESS → 409 idempotency_in_progress (client retries later).
4. TTL 24 h (expired keys are purged by the worker retention job).
```

### S9.18 Machine request signing

```
canonical = "\n".join([METHOD, PATH, canonical_query, X-Prahari-Timestamp, X-Prahari-Nonce, hex(sha256(raw_body))])
signature = hex(HMAC_SHA256(signing_secret, canonical))
Headers: Authorization: Bearer <api_key> · X-Prahari-Timestamp (unix seconds) · X-Prahari-Nonce (16–64 url-safe chars) · X-Prahari-Signature
Checks: key prefix lookup → constant-time compare of HMAC(pepper, key) → status ACTIVE → optional IP allowlist
        → |now − ts| ≤ 300 s → nonce unseen (Redis SET NX EX 600, Postgres fallback) → constant-time signature compare → scopes.
API key format: prk_<live|test>_<8 lowercase alphanumerics>_<32 base62 chars>; shown once at creation.
```
A tiny Python client `prahari.client.SignedClient` (used by scenarios, tests and Layer 2) implements the same canonicalisation.

### S9.19 Keyset pagination

`ORDER BY created_at DESC, id DESC`; cursor = base64url(json `{"t": iso, "id": uuid}`) signed with HMAC to prevent tampering; next page `WHERE (created_at, id) < (:t, :id)`; `limit` ≤ 200 (default 50); fetch `limit+1` to compute `has_more`.

### S9.20 Feature-store Lua contract

`features_v1.lua` — KEYS: payer velocity zset, payer 7-day rollup hash, payer Welford hash, payee-edge hash, payee mule-score hash, consortium cache hash, mobile-risk cache hash. ARGV: `now_ms`, `payee_bidx_hex`, `payee_net_id_hex`. Returns a JSON object with every feature in `FeatureSchema fs-1` (missing → null). One round trip per scoring request; the script is loaded with `SCRIPT LOAD` and called with `EVALSHA` (reload on `NOSCRIPT`).

### S9.21 Integer allocation (largest remainder)

Used whenever paise are split (HAIRCUT taint across lots, pro-rata allocations): compute floor shares, then distribute the remaining paise one by one to the largest fractional remainders (ties by older lot). The sum is always preserved exactly; property-tested.
