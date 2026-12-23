# Prahari Backend — Data Model (v1.0)

> Source: PRAHARI Layer 1 Backend Master Prompt Pack — Block S, Section S7.

## S7. Data model (Supabase Postgres, schema `prahari`)

### S7.1 Conventions

- All business tables live in schema **`prahari`**, which is **not** exposed through Supabase's Data API (PostgREST). The UI and all clients go through the FastAPI backend.
- Primary keys: `uuid` (UUIDv7 from the app). Money: `bigint` paise with `check (… >= 0)` or `> 0`. Times: `timestamptz` (UTC).
- Enumerations: `text` + `check (col in (…))`, mirrored by Python `StrEnum`s; a test asserts parity (enums in Postgres are painful to evolve).
- PII columns end in `_enc` (AES-256-GCM ciphertext `bytea`, format `kid(1 byte) || nonce(12) || ciphertext+tag`) and `_bidx` (blind index `bytea` = HMAC-SHA256(blind_index_key, normalised value)).
- Consortium identifiers: `net_id bytea` = HMAC-SHA256(consortium_key[kid], `"<ID_TYPE>:<normalised>"`), key id stored alongside.
- Partitioned tables (`transactions`, `payment_decisions`) have **no foreign keys pointing into them**; integrity is enforced by the application and a nightly consistency check.
- `updated_at` columns use the trigger `prahari.touch_updated_at()` (database clock is acceptable for metadata; business times always come from the app `Clock`).
- Migrations are split as listed in S7.2; B1 creates all of them. Code must work on Postgres 15 and 17 (avoid features only in 18, such as native `uuidv7()`).

### S7.2 Migration files

| # | File (created with `supabase migration new <name>`) | Contents |
| --- | --- | --- |
| 1 | `init_schema_roles_extensions` | schema, extensions, roles, helper functions |
| 2 | `identity` | tenants, memberships, api_clients, request_nonces, tenant_counters, app_config |
| 3 | `customers_accounts` | customers, trusted_contacts, accounts, account_vpas, liquidity_events, payee_edges |
| 4 | `transactions` | partitioned transactions, transaction_refs, partition management function |
| 5 | `decisions_policies_models` | payment_decisions (partitioned), payment_decision_refs, payment_events, policies, models, shadow_scores |
| 6 | `risk_consortium_mule` | mobile_risk, revoked_mobiles, consortium_*, mule_features, mule_scores |
| 7 | `alerts_cases` | alerts, cases, case_notes, case_events |
| 8 | `holds_sop` | holds, hold_events, hold_explanations, lea_instructions, notices, sop_breaches |
| 9 | `complaints_traces` | complaints, traces, trace_recommendations |
| 10 | `investigator_reporting` | ai_drafts, str_reports, ncrp_reports |
| 11 | `system_tables` | jobs, outbox, idempotency_keys, audit_log + append-only triggers |
| 12 | `rls_and_grants` | RLS enablement, policies, grants, security-definer lookup functions |
| 13 | `cron_schedules` | pg_cron schedules, tick ping function (reads Vault) |
| 14 | `auth_lookup_functions` (20261204153000) | Security-definer pre-tenant auth lookups (API-key prefix, memberships for a user) |
| 15 | `security_rls_hardening` (20261205120000) | `FORCE ROW LEVEL SECURITY` + policies on `models` (platform-scope writes only), `request_nonces`, `app_config`, `consortium_signals` |
| 16 | `evidence_files` (20261205130000) | Quarantined case-evidence metadata with tenant RLS |
| 17 | `token_revocations` (20261205140000) | `revoked_tokens`, `revoked_user_sessions` (FORCE RLS; worker may delete for retention) |
| 18 | `worker_retention_purge` (20261212120000) | `prahari_worker` may delete from `outbox` (retention purge) |
| 19 | `case_notes_encrypted_body` (20261212130000) | `case_notes.body_enc` (encrypted), `body` nullable legacy, exactly-one check |
| 20 | `partition_rls_decision_immutability` (20261213090000) | Partitions of `transactions`/`payment_decisions` locked down (no app-role grants, RLS forced with no policy: access only through the parent's tenant policy); `ensure_monthly_partitions(parent, months_ahead)` SECURITY DEFINER (worker-executable, parent allow-list, locks every new partition); `protect_decision_snapshot` makes every decision column except the state-machine columns immutable; `ping_api_tick()` executable by the owner only and `app_config` read-only for app roles; unique partial index `holds_one_open_account_hold` (SOP I-09) |

### S7.3 DDL

> The agent must turn this into the migrations above, keeping names, types and constraints. Where Supabase's current CLI requires a different extension schema placement, follow the CLI error/docs and record it in an ADR.

```sql
-- ============ 1. init ============
create schema if not exists prahari;
create extension if not exists pgcrypto with schema extensions;
create extension if not exists pg_cron;      -- Supabase: may require `with schema pg_catalog`; follow current docs
create extension if not exists pg_net;       -- creates schema `net`
-- (vector reserved for Layer 2 RAG)

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'prahari_api')      then create role prahari_api nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'prahari_worker')   then create role prahari_worker nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'prahari_readonly') then create role prahari_readonly nologin; end if;
end $$;
-- LOGIN + PASSWORD are set outside migrations by backend/scripts/set_db_role_passwords.py (local) or manually (remote).

revoke all on schema prahari from public;
revoke all on schema prahari from anon, authenticated;
grant usage on schema prahari to prahari_api, prahari_worker, prahari_readonly;

create or replace function prahari.current_tenant() returns uuid
  language sql stable as $$ select nullif(current_setting('app.tenant_id', true), '')::uuid $$;

create or replace function prahari.current_scope() returns text      -- 'tenant' | 'network' | 'consortium' | 'platform'
  language sql stable as $$ select coalesce(nullif(current_setting('app.scope', true), ''), 'tenant') $$;

create or replace function prahari.touch_updated_at() returns trigger language plpgsql as $$
begin new.updated_at := now(); return new; end $$;

create or replace function prahari.forbid_mutation() returns trigger language plpgsql as $$
begin raise exception 'append-only table %: % is not allowed', tg_table_name, tg_op using errcode = '42501'; end $$;

-- ============ 2. identity ============
create table prahari.tenants (
  id                    uuid primary key,
  code                  text not null unique check (code ~ '^[A-Z0-9_]{3,16}$'),
  name                  text not null check (length(name) between 2 and 120),
  kind                  text not null check (kind in ('BANK','CONSORTIUM_HUB','PLATFORM')),
  bank_code             text unique check (bank_code ~ '^[A-Z]{4}$'),        -- fictional, e.g. PRBA
  demo_mode             boolean not null default false,
  clock_offset_seconds  bigint  not null default 0 check (clock_offset_seconds >= 0),
  nodal_officer         jsonb   not null default '{}'::jsonb,                 -- {name,email,phone,address} synthetic; printed on notices
  settings              jsonb   not null default '{}'::jsonb,                 -- thresholds overrides, webhook config ref
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

create table prahari.memberships (
  tenant_id     uuid not null references prahari.tenants(id),
  user_id       uuid not null,                                               -- auth.users.id (no FK across schemas on purpose)
  role          text not null check (role in ('ANALYST','NODAL_OFFICER','COMPLIANCE_OFFICER','BANK_ADMIN','AUDITOR','CONSORTIUM_OPERATOR','PLATFORM_ADMIN')),
  display_name  text not null check (length(display_name) between 1 and 80),
  active        boolean not null default true,
  created_at    timestamptz not null default now(),
  primary key (tenant_id, user_id, role)
);
create index on prahari.memberships (user_id) where active;

create table prahari.api_clients (
  id                  uuid primary key,
  tenant_id           uuid not null references prahari.tenants(id),
  name                text not null check (length(name) between 2 and 80),
  key_prefix          text not null unique check (key_prefix ~ '^prk_(live|test)_[a-z0-9]{8}$'),
  key_hash            bytea not null,               -- HMAC-SHA256(API_KEY_PEPPER, full key)
  signing_secret_enc  bytea not null,               -- AES-GCM; used to verify request signatures
  scopes              text[] not null check (cardinality(scopes) > 0),
  allowed_ips         cidr[],                       -- optional allowlist
  status              text not null check (status in ('ACTIVE','REVOKED')),
  last_used_at        timestamptz,
  created_by          uuid not null,
  created_at          timestamptz not null default now(),
  revoked_at          timestamptz
);

create table prahari.request_nonces (                 -- fallback when Redis is unavailable
  api_client_id uuid not null,
  nonce         text not null check (length(nonce) between 16 and 64),
  seen_at       timestamptz not null,
  primary key (api_client_id, nonce)
);

create table prahari.tenant_counters (
  tenant_id uuid not null references prahari.tenants(id),
  name      text not null,                            -- e.g. 'case_number:2026'
  value     bigint not null default 0,
  primary key (tenant_id, name)
);

create table prahari.app_config (                     -- non-secret runtime config (e.g. tick URL)
  key        text primary key,
  value      jsonb not null,
  updated_at timestamptz not null default now()
);

-- ============ 3. customers & accounts ============
create table prahari.customers (
  id                         uuid primary key,
  tenant_id                  uuid not null references prahari.tenants(id),
  external_ref               text not null check (length(external_ref) between 1 and 64),   -- bank CIF (synthetic)
  customer_type              text not null check (customer_type in ('INDIVIDUAL','BUSINESS')),
  full_name_enc              bytea not null,
  mobile_enc                 bytea,
  mobile_bidx                bytea,
  email_enc                  bytea,
  birth_year                 smallint check (birth_year between 1900 and 2100),
  is_person_with_disability  boolean not null default false,
  preferred_language         text not null default 'en' check (preferred_language in ('en','hi','bn')),
  kyc_risk_category          text not null default 'LOW' check (kyc_risk_category in ('LOW','MEDIUM','HIGH')),
  kill_switch_on             boolean not null default false,
  kill_switch_changed_at     timestamptz,
  created_at                 timestamptz not null default now(),
  updated_at                 timestamptz not null default now(),
  unique (tenant_id, external_ref)
);
create index on prahari.customers (tenant_id, mobile_bidx);

create table prahari.trusted_contacts (
  id                    uuid primary key,
  tenant_id             uuid not null references prahari.tenants(id),
  customer_id           uuid not null references prahari.customers(id),
  contact_name_enc      bytea not null,
  contact_mobile_enc    bytea not null,
  contact_mobile_bidx   bytea not null,
  set_at                timestamptz not null,
  effective_from        timestamptz not null,           -- set_at + cooling period (24 h per RBI DP option 2)
  revoked_at            timestamptz,
  check (effective_from >= set_at)
);
create unique index trusted_contacts_one_active on prahari.trusted_contacts (customer_id) where revoked_at is null;

create table prahari.accounts (
  id                    uuid primary key,
  tenant_id             uuid not null references prahari.tenants(id),
  customer_id           uuid not null references prahari.customers(id),
  account_number_enc    bytea not null,
  account_bidx          bytea not null,
  ifsc                  text  not null check (ifsc ~ '^[A-Z]{4}0[A-Z0-9]{6}$'),
  account_type          text  not null check (account_type in ('INDIVIDUAL','SOLE_PROPRIETORSHIP','PARTNERSHIP','COMPANY','TRUST','NODAL','POOL','ESCROW','SPECIAL_PURPOSE')),
  status                text  not null check (status in ('ACTIVE','DORMANT','CLOSED')),
  opened_at             timestamptz not null,
  closed_at             timestamptz,
  declared_profile      jsonb not null check (declared_profile ? 'expected_monthly_credit_paise' and declared_profile ? 'occupation'),
  balance_paise         bigint not null default 0,
  balance_as_of         timestamptz,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  unique (tenant_id, account_bidx)
);
create index on prahari.accounts (tenant_id, customer_id);

create table prahari.account_vpas (
  tenant_id   uuid not null references prahari.tenants(id),
  vpa_bidx    bytea not null,
  account_id  uuid not null references prahari.accounts(id),
  net_id      bytea not null,                             -- consortium id of the VPA
  created_at  timestamptz not null default now(),
  primary key (tenant_id, vpa_bidx)
);

create table prahari.liquidity_events (
  id            uuid primary key,
  tenant_id     uuid not null references prahari.tenants(id),
  customer_id   uuid not null references prahari.customers(id),
  account_id    uuid references prahari.accounts(id),
  kind          text not null check (kind in ('FD_PREMATURE_CLOSURE','RD_PREMATURE_CLOSURE','LOAN_TOPUP','OVERDRAFT_DRAWDOWN','INSURANCE_SURRENDER','MF_REDEMPTION')),
  amount_paise  bigint not null check (amount_paise > 0),
  occurred_at   timestamptz not null,
  created_at    timestamptz not null default now()
);
create index on prahari.liquidity_events (tenant_id, customer_id, occurred_at desc);

create table prahari.payee_edges (
  tenant_id               uuid not null references prahari.tenants(id),
  payer_account_id        uuid not null references prahari.accounts(id),
  payee_bidx              bytea not null,
  first_seen_at           timestamptz not null,
  last_paid_at            timestamptz,
  payment_count           integer not null default 0,
  total_paise             bigint  not null default 0,
  whitelisted_at          timestamptz,
  whitelist_effective_at  timestamptz,                    -- whitelisted_at + cooling (config)
  primary key (tenant_id, payer_account_id, payee_bidx)
);

-- ============ 4. transactions (partitioned by month) ============
create table prahari.transactions (
  id                      uuid not null,
  tenant_id               uuid not null,
  occurred_at             timestamptz not null,
  txn_ref                 text not null check (length(txn_ref) between 1 and 64),
  rrn                     text check (rrn ~ '^[0-9]{12}$'),          -- network reference shared by both legs (synthetic)
  rail                    text not null check (rail in ('UPI','IMPS','NEFT','RTGS','INTRA','ATM_CASH','CARD_POS','CARD_ECOM')),
  direction               text not null check (direction in ('DEBIT','CREDIT')),
  account_id              uuid not null,
  counterparty_kind       text check (counterparty_kind in ('VPA','ACCOUNT','MERCHANT','CASH','CARD_NETWORK')),
  counterparty_bidx       bytea,
  counterparty_net_id     bytea,
  counterparty_bank_code  text check (counterparty_bank_code ~ '^[A-Z]{4}$'),
  amount_paise            bigint not null check (amount_paise > 0),
  balance_after_paise     bigint,
  channel                 text check (channel in ('MOBILE_APP','NET_BANKING','BRANCH','ATM','POS','API')),
  device_bidx             bytea,
  device_net_id           bytea,                                       -- consortium id of the device (for SHARED_DEVICE links)
  status                  text not null check (status in ('COMPLETED','REVERSED','FAILED')),
  decision_id             uuid,
  created_at              timestamptz not null default now(),
  primary key (id, occurred_at)
) partition by range (occurred_at);
create index on prahari.transactions (tenant_id, account_id, occurred_at desc);
create index on prahari.transactions (rrn, direction);
create index on prahari.transactions (counterparty_net_id, occurred_at desc);

create table prahari.transaction_refs (                -- global idempotency for txn_ref across partitions
  tenant_id    uuid not null references prahari.tenants(id),
  txn_ref      text not null,
  txn_id       uuid not null,
  occurred_at  timestamptz not null,
  payload_hash bytea not null,
  primary key (tenant_id, txn_ref)
);

create or replace function prahari.ensure_monthly_partitions(p_parent text, p_months_ahead int default 2)
returns void language plpgsql as $$
declare m date := date_trunc('month', now())::date - interval '1 month'; i int;
begin
  for i in 0..(p_months_ahead + 1) loop
    execute format(
      'create table if not exists prahari.%I partition of prahari.%I for values from (%L) to (%L)',
      p_parent || '_' || to_char(m + (i || ' month')::interval, 'YYYY_MM'), p_parent,
      (m + (i || ' month')::interval)::date, (m + ((i + 1) || ' month')::interval)::date);
  end loop;
end $$;
select prahari.ensure_monthly_partitions('transactions');

-- ============ 5. decisions, policies, models ============
create table prahari.payment_decisions (
  id                      uuid not null,
  tenant_id               uuid not null,
  created_at              timestamptz not null,
  txn_ref                 text not null,
  payer_account_id        uuid not null,
  payer_customer_id       uuid not null,
  payee_bidx              bytea not null,
  payee_net_id            bytea,
  amount_paise            bigint not null check (amount_paise > 0),
  rail                    text not null,
  action                  text not null check (action in ('ALLOW','WARN','DELAY','TRUSTED_CONFIRM','HOLD_FOR_REVIEW','DECLINE')),
  obligations             text[] not null default '{}',
  delay_seconds           integer check (delay_seconds is null or delay_seconds between 1 and 86400),
  reason_codes            text[] not null,
  payer_score             numeric(5,4) not null check (payer_score between 0 and 1),
  payee_score             numeric(5,4) check (payee_score between 0 and 1),
  payer_model             text not null,                -- name@version
  payee_model             text,
  policy_version          text not null,
  policy_hash             text not null,
  feature_schema_version  text not null,
  feature_snapshot        jsonb not null,               -- immutable (trigger)
  degraded                boolean not null default false,
  server_latency_ms       numeric(8,2) not null,
  state                   text not null check (state in ('APPROVED','DELAYED','AWAITING_TRUSTED_CONFIRMATION','UNDER_REVIEW','DECLINED','CANCELLED','EXPIRED','EXECUTED','FAILED')),
  state_changed_at        timestamptz not null,
  release_at              timestamptz,
  confirm_expires_at      timestamptz,
  next_deadline_at        timestamptz,
  version                 integer not null default 1,
  primary key (id, created_at)
) partition by range (created_at);
create index on prahari.payment_decisions (tenant_id, created_at desc);
create index on prahari.payment_decisions (tenant_id, payer_account_id, created_at desc);
create index on prahari.payment_decisions (next_deadline_at) where next_deadline_at is not null;
select prahari.ensure_monthly_partitions('payment_decisions');

create or replace function prahari.protect_decision_snapshot() returns trigger language plpgsql as $$
begin
  if new.feature_snapshot is distinct from old.feature_snapshot
     or new.payer_score is distinct from old.payer_score
     or new.reason_codes is distinct from old.reason_codes
     or new.policy_hash is distinct from old.policy_hash then
    raise exception 'decision evidence is immutable' using errcode = '42501';
  end if;
  return new;
end $$;
create trigger payment_decisions_immutable before update on prahari.payment_decisions
  for each row execute function prahari.protect_decision_snapshot();

create table prahari.payment_decision_refs (
  tenant_id     uuid not null references prahari.tenants(id),
  txn_ref       text not null,
  decision_id   uuid not null,
  created_at    timestamptz not null,
  request_hash  bytea not null,
  response_body jsonb not null,
  primary key (tenant_id, txn_ref)
);

create table prahari.payment_events (
  id           uuid primary key,
  tenant_id    uuid not null references prahari.tenants(id),
  decision_id  uuid not null,
  from_state   text,
  to_state     text not null,
  event        text not null,
  actor_type   text not null check (actor_type in ('USER','API_CLIENT','SYSTEM','AGENT')),
  actor_id     text not null,
  effective_at timestamptz not null,
  recorded_at  timestamptz not null default now(),
  details      jsonb not null default '{}'::jsonb
);
create index on prahari.payment_events (tenant_id, decision_id, effective_at);

create table prahari.policies (
  tenant_id     uuid not null references prahari.tenants(id),
  version       text not null check (version ~ '^[0-9]{4}\.[0-9]{2}\.[0-9]+$'),
  content       jsonb not null,
  content_hash  text not null,                              -- sha256 of canonical JSON
  status        text not null check (status in ('DRAFT','PENDING_APPROVAL','SHADOW','ACTIVE','RETIRED')),
  simulation    jsonb,                                      -- evidence of replay before activation
  created_by    uuid not null,
  approved_by   uuid,
  created_at    timestamptz not null default now(),
  activated_at  timestamptz,
  primary key (tenant_id, version),
  check (approved_by is null or approved_by <> created_by)
);
create unique index policies_one_active on prahari.policies (tenant_id) where status = 'ACTIVE';

create table prahari.models (
  id                      uuid primary key,
  name                    text not null,
  version                 text not null,
  kind                    text not null check (kind in ('PAYER_APP','PAYEE_MULE')),
  format                  text not null check (format in ('BUILTIN','ONNX')),
  artifact_uri            text,                             -- Supabase Storage path for ONNX (Layer 2)
  artifact_sha256         text,
  feature_schema_version  text not null,
  metrics                 jsonb not null default '{}'::jsonb,
  status                  text not null check (status in ('REGISTERED','SHADOW','CHAMPION','RETIRED')),
  created_at              timestamptz not null default now(),
  promoted_at             timestamptz,
  unique (name, version)
);
create unique index models_one_champion on prahari.models (kind) where status = 'CHAMPION';

create table prahari.shadow_scores (
  decision_id  uuid not null,
  model_id     uuid not null references prahari.models(id),
  tenant_id    uuid not null,
  score        numeric(5,4) not null,
  created_at   timestamptz not null default now(),
  primary key (decision_id, model_id)
);

-- ============ 6. risk feeds, consortium, mule ============
create table prahari.mobile_risk (                     -- DoT-FRI-like synthetic feed, network-level
  net_id      bytea primary key,
  level       text not null check (level in ('MEDIUM','HIGH','VERY_HIGH')),
  source      text not null,
  listed_at   timestamptz not null,
  expires_at  timestamptz
);
create table prahari.revoked_mobiles (                 -- MNRL-like synthetic feed
  net_id      bytea primary key,
  revoked_at  timestamptz not null
);

create table prahari.consortium_identifiers (
  net_id            bytea primary key,
  key_id            text  not null,
  id_type           text  not null check (id_type in ('MOBILE','VPA','ACCOUNT','DEVICE')),
  risk_level        text  not null check (risk_level in ('WATCH','SUSPECT','CONFIRMED_MULE','CLEARED')),
  score             numeric(5,4) not null default 0,
  reporting_banks   integer not null default 0,
  first_reported_at timestamptz not null,
  last_signal_at    timestamptz not null,
  cluster_id        uuid
);
create table prahari.consortium_signals (
  id                   uuid primary key,
  reporting_tenant_id  uuid not null references prahari.tenants(id),
  net_id               bytea not null,
  id_type              text  not null,
  signal               text  not null check (signal in ('MULE_SUSPECT','MULE_CONFIRMED','RELEASED_GENUINE','FRAUD_VICTIM_PAYEE')),
  score                numeric(5,4),
  evidence_ref         text,                               -- opaque reference in the reporting bank
  created_at           timestamptz not null
);
create index on prahari.consortium_signals (net_id, created_at desc);
create table prahari.consortium_links (
  net_id_a    bytea not null,
  net_id_b    bytea not null,
  link_type   text  not null check (link_type in ('SAME_ACCOUNT','SHARED_DEVICE','FUND_FLOW')),
  weight      numeric not null default 1,
  first_seen  timestamptz not null,
  last_seen   timestamptz not null,
  primary key (net_id_a, net_id_b, link_type),
  check (net_id_a < net_id_b)                             -- canonical ordering
);
create table prahari.consortium_clusters (
  cluster_id      uuid primary key,
  size            integer not null,
  confirmed_count integer not null,
  risk_level      text not null check (risk_level in ('WATCH','SUSPECT','CONFIRMED_MULE')),
  computed_at     timestamptz not null
);

create table prahari.mule_features (
  tenant_id                 uuid not null references prahari.tenants(id),
  account_id                uuid not null references prahari.accounts(id),
  as_of                     timestamptz not null,
  account_age_days          integer not null,
  credits_24h_count         integer not null,
  credits_24h_paise         bigint  not null,
  distinct_payers_24h       integer not null,
  distinct_payer_banks_24h  integer not null,
  pass_through_ratio_1h     numeric(6,4),
  median_dwell_minutes      numeric(10,2),
  credits_30d_paise         bigint  not null,
  declared_ratio_30d        numeric(10,4),
  dormant_reactivated       boolean not null,
  new_device_before_burst   boolean not null,
  primary key (tenant_id, account_id)
);
create table prahari.mule_scores (
  tenant_id     uuid not null references prahari.tenants(id),
  account_id    uuid not null references prahari.accounts(id),
  score         numeric(5,4) not null check (score between 0 and 1),
  model         text not null,
  top_reasons   text[] not null,
  computed_at   timestamptz not null,
  primary key (tenant_id, account_id)
);

-- ============ 7. alerts & cases ============
create table prahari.alerts (
  id                  uuid primary key,
  tenant_id           uuid not null references prahari.tenants(id),
  kind                text not null check (kind in ('PAYER_APP_RISK','PAYEE_MULE_RISK','CONSORTIUM_MATCH','COMPLAINT_TRACE','SOP_BREACH')),
  severity            text not null check (severity in ('LOW','MEDIUM','HIGH','CRITICAL')),
  subject_account_id  uuid references prahari.accounts(id),
  decision_id         uuid,
  score               numeric(5,4),
  reason_codes        text[] not null default '{}',
  dedupe_key          text not null,
  status              text not null check (status in ('OPEN','LINKED','DISMISSED')),
  case_id             uuid,
  created_at          timestamptz not null,
  unique (tenant_id, dedupe_key)
);
create index on prahari.alerts (tenant_id, status, created_at desc);

create table prahari.cases (
  id                  uuid primary key,
  tenant_id           uuid not null references prahari.tenants(id),
  case_number         text not null,                      -- e.g. PRBA-2026-000123
  kind                text not null check (kind in ('APP_VICTIM','MULE_SUSPECT','COMPLAINT_TRACE')),
  status              text not null check (status in ('NEW','IN_REVIEW','ACTION_PENDING_APPROVAL','ACTIONED','CLOSED_CONFIRMED','CLOSED_FALSE_POSITIVE','CLOSED_NO_ACTION')),
  priority            smallint not null check (priority between 1 and 4),
  assignee_user_id    uuid,
  subject_account_id  uuid references prahari.accounts(id),
  opened_at           timestamptz not null,
  sla_due_at          timestamptz not null,
  closed_at           timestamptz,
  closure_reason      text,
  version             integer not null default 1,
  unique (tenant_id, case_number)
);
alter table prahari.alerts add constraint alerts_case_fk foreign key (case_id) references prahari.cases(id);
create index on prahari.cases (tenant_id, status, priority, opened_at desc);

create table prahari.case_notes (
  id              uuid primary key,
  tenant_id       uuid not null references prahari.tenants(id),
  case_id         uuid not null references prahari.cases(id),
  author_user_id  uuid not null,
  body            text not null check (length(body) between 1 and 5000),
  created_at      timestamptz not null
);
-- 20261212130000_case_notes_encrypted_body: notes are PII-bearing free text (R13).
-- body_enc bytea = AES-256-GCM (kid-prefixed, AAD tenant_id); body becomes nullable legacy
-- plaintext cleared by `prahari encrypt-case-notes`; check: exactly one of body/body_enc.
create table prahari.case_events (
  id          uuid primary key,
  tenant_id   uuid not null references prahari.tenants(id),
  case_id     uuid not null references prahari.cases(id),
  event       text not null,
  actor_type  text not null,
  actor_id    text not null,
  at          timestamptz not null,
  details     jsonb not null default '{}'::jsonb
);

-- ============ 8. SOP holds ============
create table prahari.holds (
  id                        uuid primary key,
  tenant_id                 uuid not null references prahari.tenants(id),
  case_id                   uuid references prahari.cases(id),
  account_id                uuid not null references prahari.accounts(id),
  scope                     text not null check (scope in ('AMOUNT','ACCOUNT')),
  amount_paise              bigint,
  basis                     text not null check (basis in ('SUSPECTED_MULE_TRANSACTION','SUSPECTED_MULE_ACCOUNT','LEA_INSTRUCTION')),
  linked_txn_refs           text[] not null default '{}',
  reason_codes              text[] not null,
  justification             text check (justification is null or length(justification) <= 4000),
  state                     text not null check (state in ('PROPOSED','PENDING_SECOND_APPROVAL','REJECTED_PROPOSAL','ACTIVE_AWAITING_EXPLANATION','UNDER_REVIEW','CONTINUED_REPORTED','LEA_DIRECTED','RELEASED','AUTO_RELEASED')),
  sop_version               text not null,
  proposed_by               text not null,                -- user id or 'SYSTEM'
  proposed_at               timestamptz not null,
  approved_by               uuid,
  approved_at               timestamptz,
  second_approved_by        uuid,
  second_approved_at        timestamptz,
  placed_at                 timestamptz,                  -- t0 (hold date)
  notify_due_at             timestamptz,
  notified_at               timestamptz,
  explanation_due_at        timestamptz,
  explanation_received_at   timestamptz,
  decision_due_at           timestamptz,
  decided_at                timestamptz,
  decision                  text check (decision in ('REMOVE','CONTINUE_AND_REPORT','COMPLY_LEA')),
  decided_by                uuid,
  decision_reason           text,
  decision_notify_due_at    timestamptz,
  decision_notified_at      timestamptz,
  reference_date            timestamptz,
  ncrp_reported_at          timestamptz,
  ncrp_ack_ref              text,
  auto_release_at           timestamptz,
  max_expiry_at             timestamptz,
  released_at               timestamptz,
  release_reason            text,
  lea_instruction_id        uuid,
  next_deadline_at          timestamptz,
  next_deadline_kind        text,
  retention_until           date,
  version                   integer not null default 1,
  created_at                timestamptz not null default now(),
  updated_at                timestamptz not null default now(),
  check ((scope = 'AMOUNT' and amount_paise is not null and amount_paise > 0) or (scope = 'ACCOUNT' and amount_paise is null)),  -- ₹1,000 minimum enforced from SOP config, not hardcoded here
  check (second_approved_by is null or second_approved_by <> approved_by)
);
create index on prahari.holds (tenant_id, state, placed_at desc);
create index on prahari.holds (next_deadline_at) where next_deadline_at is not null;
create index on prahari.holds (tenant_id, account_id);

create table prahari.hold_events (
  id          uuid primary key,
  tenant_id   uuid not null references prahari.tenants(id),
  hold_id     uuid not null references prahari.holds(id),
  from_state  text,
  to_state    text not null,
  event       text not null,
  actor_type  text not null check (actor_type in ('USER','API_CLIENT','SYSTEM','AGENT')),
  actor_id    text not null,
  effective_at timestamptz not null,                      -- may be the deadline time when the sweeper is late
  recorded_at timestamptz not null default now(),
  details     jsonb not null default '{}'::jsonb
);
create index on prahari.hold_events (tenant_id, hold_id, effective_at);

create table prahari.hold_explanations (
  id               uuid primary key,
  tenant_id        uuid not null references prahari.tenants(id),
  hold_id          uuid not null references prahari.holds(id),
  received_at      timestamptz not null,
  channel          text not null check (channel in ('BRANCH','EMAIL','IN_APP','LETTER')),
  text_enc         bytea not null,
  document_refs    text[] not null default '{}',
  late             boolean not null
);

create table prahari.lea_instructions (
  id            uuid primary key,
  tenant_id     uuid not null references prahari.tenants(id),
  hold_id       uuid references prahari.holds(id),
  account_id    uuid not null references prahari.accounts(id),
  authority     text not null,
  reference_no  text not null,
  instruction   text not null check (instruction in ('CONTINUE_HOLD','RELEASE','HOLD_ACCOUNT')),
  valid_until   timestamptz,
  received_at   timestamptz not null,
  document_ref  text
);

create table prahari.notices (
  id                uuid primary key,
  tenant_id         uuid not null references prahari.tenants(id),
  customer_id       uuid not null references prahari.customers(id),
  hold_id           uuid references prahari.holds(id),
  decision_id       uuid,
  template_id       text not null,
  template_version  text not null,
  template_sha256   text not null,
  language          text not null check (language in ('en','hi','bn')),
  channel           text not null check (channel in ('SMS','EMAIL','IN_APP','LETTER')),
  rendered_body_enc bytea not null,
  due_at            timestamptz not null,
  sent_at           timestamptz,
  delivery_status   text not null check (delivery_status in ('QUEUED','SENT','DELIVERED','FAILED','SIMULATED')),
  created_at        timestamptz not null
);
create index on prahari.notices (tenant_id, customer_id, created_at desc);

create table prahari.sop_breaches (
  id          uuid primary key,
  tenant_id   uuid not null references prahari.tenants(id),
  hold_id     uuid references prahari.holds(id),
  kind        text not null check (kind in ('NOTICE_LATE','DECISION_LATE','DECISION_NOTICE_LATE','HOLD_EXCEEDED_MAX','ACCOUNT_LEVEL_WITHOUT_SECOND_APPROVAL','STR_MISSING_FOR_CONFIRMED_MULE','NCRP_REPORT_MISSING','GRIEVANCE_LATE')),
  due_at      timestamptz not null,
  detected_at timestamptz not null,
  lag_seconds bigint not null,
  details     jsonb not null default '{}'::jsonb,
  resolved_at timestamptz
);

-- ============ 9. complaints & traces ============
create table prahari.complaints (
  id                 uuid primary key,
  tenant_id          uuid not null references prahari.tenants(id),          -- victim's bank
  complaint_ref      text not null,                                          -- NCRP-style acknowledgement (synthetic)
  customer_id        uuid not null references prahari.customers(id),
  reported_at        timestamptz not null,
  total_amount_paise bigint not null check (total_amount_paise > 0),
  txn_rrns           text[] not null check (cardinality(txn_rrns) between 1 and 50),
  narrative_enc      bytea,
  status             text not null check (status in ('RECEIVED','TRACING','TRACED','ACTIONED','CLOSED')),
  created_at         timestamptz not null,
  unique (tenant_id, complaint_ref)
);

create table prahari.traces (
  id                      uuid primary key,
  complaint_id            uuid not null references prahari.complaints(id),
  requested_by_tenant_id  uuid not null references prahari.tenants(id),
  strategy                text not null check (strategy in ('HAIRCUT','FIFO','LIFO')),
  params                  jsonb not null,
  status                  text not null check (status in ('QUEUED','RUNNING','DONE','FAILED')),
  started_at              timestamptz,
  finished_at             timestamptz,
  truncated               boolean not null default false,
  total_seed_paise        bigint,
  total_recoverable_paise bigint,
  total_exited_paise      bigint,
  total_untraceable_paise bigint,
  summary                 jsonb
);

create table prahari.trace_recommendations (
  id                 uuid primary key,
  trace_id           uuid not null references prahari.traces(id),
  tenant_id          uuid not null references prahari.tenants(id),           -- bank that holds the account
  account_id         uuid not null references prahari.accounts(id),
  hop                integer not null check (hop >= 1),
  tainted_paise      bigint not null check (tainted_paise >= 0),
  recoverable_paise  bigint not null check (recoverable_paise >= 0),
  first_arrival_at   timestamptz not null,
  rank               integer not null,
  status             text not null check (status in ('PENDING','ACCEPTED','REJECTED','EXPIRED')),
  hold_id            uuid references prahari.holds(id),
  created_at         timestamptz not null
);

-- ============ 10. investigator & reporting ============
create table prahari.ai_drafts (
  id              uuid primary key,
  tenant_id       uuid not null references prahari.tenants(id),
  case_id         uuid not null references prahari.cases(id),
  kind            text not null check (kind in ('CASE_NARRATIVE','CUSTOMER_NOTICE','STR_DRAFT','NCRP_SUMMARY')),
  language        text not null check (language in ('en','hi','bn')),
  content         jsonb not null,                -- {claims:[{text, evidence_ids:[...]}], body:...}
  model           text not null,
  prompt_version  text not null,
  status          text not null check (status in ('DRAFT','APPROVED','REJECTED','SUPERSEDED')),
  created_by      text not null,                 -- api client id of the agent service
  reviewed_by     uuid,
  reviewed_at     timestamptz,
  review_comment  text,
  created_at      timestamptz not null
);

create table prahari.str_reports (
  id           uuid primary key,
  tenant_id    uuid not null references prahari.tenants(id),
  case_id      uuid not null references prahari.cases(id),
  status       text not null check (status in ('DRAFT','READY','FILED_SIMULATED')),
  payload      jsonb not null,
  created_by   uuid not null,
  approved_by  uuid,
  filed_at     timestamptz,
  created_at   timestamptz not null,
  check (approved_by is null or approved_by <> created_by)
);

create table prahari.ncrp_reports (
  id            uuid primary key,
  tenant_id     uuid not null references prahari.tenants(id),
  hold_id       uuid not null references prahari.holds(id),
  payload       jsonb not null,
  status        text not null check (status in ('DRAFT','SUBMITTED_SIMULATED')),
  submitted_at  timestamptz,
  created_at    timestamptz not null
);

-- ============ 11. system tables ============
create table prahari.jobs (
  id             uuid primary key,
  tenant_id      uuid,
  kind           text not null,
  payload        jsonb not null default '{}'::jsonb,
  status         text not null default 'QUEUED' check (status in ('QUEUED','RUNNING','SUCCEEDED','FAILED','DEAD')),
  priority       smallint not null default 100,
  run_at         timestamptz not null,
  attempts       integer not null default 0,
  max_attempts   integer not null default 8,
  locked_by      text,
  locked_until   timestamptz,
  last_error     text,
  dedupe_key     text,
  created_at     timestamptz not null default now(),
  finished_at    timestamptz
);
create unique index jobs_dedupe_active on prahari.jobs (dedupe_key) where dedupe_key is not null and status in ('QUEUED','RUNNING');
create index jobs_due   on prahari.jobs (priority, run_at) where status = 'QUEUED';
create index jobs_lease on prahari.jobs (locked_until)   where status = 'RUNNING';

create table prahari.outbox (
  id            uuid primary key,
  tenant_id     uuid,
  topic         text not null,
  payload       jsonb not null,
  occurred_at   timestamptz not null,
  published_at  timestamptz,
  attempts      integer not null default 0
);
create index outbox_unpublished on prahari.outbox (occurred_at) where published_at is null;

create table prahari.idempotency_keys (
  tenant_id        uuid not null references prahari.tenants(id),
  principal_id     text not null,
  key              text not null check (length(key) between 8 and 128),
  method           text not null,
  path             text not null,
  request_hash     bytea not null,
  status           text not null check (status in ('IN_PROGRESS','COMPLETED')),
  response_status  integer,
  response_body    jsonb,
  created_at       timestamptz not null default now(),
  expires_at       timestamptz not null,
  primary key (tenant_id, principal_id, key)
);

create table prahari.audit_log (
  id           bigint generated always as identity primary key,
  tenant_id    uuid,                                       -- null = platform-level
  seq          bigint not null,
  occurred_at  timestamptz not null,
  actor_type   text not null check (actor_type in ('USER','API_CLIENT','SYSTEM','AGENT')),
  actor_id     text not null,
  action       text not null,
  entity_type  text not null,
  entity_id    text not null,
  request_id   text,
  payload      jsonb not null,                             -- PII-free
  prev_hash    bytea not null,
  hash         bytea not null,
  unique nulls not distinct (tenant_id, seq)
);
create trigger audit_log_append_only before update or delete on prahari.audit_log
  for each row execute function prahari.forbid_mutation();
-- same append-only trigger on payment_events, hold_events, case_events
```

### S7.4 RLS, grants and lookup functions (migration 12)

```sql
-- Tenant isolation for every tenant-scoped table
do $$
declare t text;
begin
  foreach t in array array[
    'memberships','api_clients','tenant_counters','customers','trusted_contacts','accounts','account_vpas',
    'liquidity_events','payee_edges','transactions','transaction_refs','payment_decisions','payment_decision_refs',
    'payment_events','policies','shadow_scores','mule_features','mule_scores','alerts','cases','case_notes','case_events',
    'holds','hold_events','hold_explanations','lea_instructions','notices','sop_breaches','complaints',
    'trace_recommendations','ai_drafts','str_reports','ncrp_reports','idempotency_keys']
  loop
    execute format('alter table prahari.%I enable row level security', t);
    execute format('alter table prahari.%I force row level security', t);
    execute format($p$create policy tenant_isolation on prahari.%I for all to prahari_api, prahari_worker
                     using (tenant_id = prahari.current_tenant())
                     with check (tenant_id = prahari.current_tenant())$p$, t);
  end loop;
end $$;

-- Network scope (simulated DPIP/NCRP view) for the trace job only
create policy network_read_txn  on prahari.transactions for select to prahari_worker using (prahari.current_scope() = 'network');
create policy network_read_acct on prahari.accounts     for select to prahari_worker using (prahari.current_scope() = 'network');
create policy network_write_rec on prahari.trace_recommendations for insert to prahari_worker with check (prahari.current_scope() = 'network');

-- Tenants: a tenant sees itself; platform scope sees all
alter table prahari.tenants enable row level security; alter table prahari.tenants force row level security;
create policy tenant_self on prahari.tenants for select to prahari_api, prahari_worker
  using (id = prahari.current_tenant() or prahari.current_scope() in ('platform','network','consortium'));
create policy tenant_admin on prahari.tenants for all to prahari_api using (prahari.current_scope() = 'platform') with check (prahari.current_scope() = 'platform');

-- Traces: requester sees its traces; network/consortium scope sees all
alter table prahari.traces enable row level security; alter table prahari.traces force row level security;
create policy traces_access on prahari.traces for all to prahari_api, prahari_worker
  using (requested_by_tenant_id = prahari.current_tenant() or prahari.current_scope() in ('network','consortium'))
  with check (requested_by_tenant_id = prahari.current_tenant() or prahari.current_scope() in ('network','consortium'));

-- Consortium & feeds: only hub/network scope reads tables directly; banks use security-definer lookups
do $$
declare t text;
begin
  foreach t in array array['consortium_identifiers','consortium_signals','consortium_links','consortium_clusters','mobile_risk','revoked_mobiles']
  loop
    execute format('alter table prahari.%I enable row level security', t);
    execute format('alter table prahari.%I force row level security', t);
    execute format($p$create policy hub_access on prahari.%I for all to prahari_api, prahari_worker
                     using (prahari.current_scope() in ('consortium','network','platform'))
                     with check (prahari.current_scope() in ('consortium','network','platform'))$p$, t);
  end loop;
end $$;

create or replace function prahari.consortium_lookup(p_net_ids bytea[])
returns table (net_id bytea, risk_level text, score numeric, reporting_banks int, cluster_id uuid,
               mobile_risk_level text, revoked boolean)
language sql stable security definer set search_path = '' as $$
  select i.net_id, ci.risk_level, ci.score, ci.reporting_banks, ci.cluster_id, mr.level, (rm.net_id is not null)
  from unnest(p_net_ids) as i(net_id)
  left join prahari.consortium_identifiers ci on ci.net_id = i.net_id
  left join prahari.mobile_risk mr on mr.net_id = i.net_id and (mr.expires_at is null or mr.expires_at > now())
  left join prahari.revoked_mobiles rm on rm.net_id = i.net_id
  where cardinality(p_net_ids) <= 500
$$;
revoke all on function prahari.consortium_lookup(bytea[]) from public;
grant execute on function prahari.consortium_lookup(bytea[]) to prahari_api, prahari_worker;

-- System tables
alter table prahari.jobs   enable row level security; alter table prahari.jobs   force row level security;
alter table prahari.outbox enable row level security; alter table prahari.outbox force row level security;
create policy worker_all on prahari.jobs   for all to prahari_worker using (true) with check (true);
create policy worker_all on prahari.outbox for all to prahari_worker using (true) with check (true);
create policy api_enqueue on prahari.jobs   for insert to prahari_api with check (tenant_id is not distinct from prahari.current_tenant());
create policy api_emit    on prahari.outbox for insert to prahari_api with check (tenant_id is not distinct from prahari.current_tenant());

alter table prahari.audit_log enable row level security; alter table prahari.audit_log force row level security;
create policy audit_rw on prahari.audit_log for all to prahari_api, prahari_worker
  using ((tenant_id = prahari.current_tenant()) or (tenant_id is null and prahari.current_scope() = 'platform'))
  with check ((tenant_id = prahari.current_tenant()) or (tenant_id is null and prahari.current_scope() = 'platform'));

-- Grants (least privilege)
grant select, insert, update on all tables in schema prahari to prahari_api, prahari_worker;
revoke update on prahari.audit_log, prahari.payment_events, prahari.hold_events, prahari.case_events from prahari_api, prahari_worker;
grant delete on prahari.jobs, prahari.idempotency_keys, prahari.request_nonces to prahari_worker;
grant select on all tables in schema prahari to prahari_readonly;
grant usage, select on all sequences in schema prahari to prahari_api, prahari_worker;
grant execute on function prahari.current_tenant(), prahari.current_scope() to prahari_api, prahari_worker, prahari_readonly;
alter default privileges in schema prahari grant select, insert, update on tables to prahari_api, prahari_worker;
-- Partitions are created by ensure_monthly_partitions; app roles get NO direct grants on partitions (access only via parent).
```

### S7.5 Scheduler objects (migration 13)

```sql
-- Signed ping that wakes the API and drives sweepers. Secret lives in Supabase Vault (name: prahari_tick_secret).
create or replace function prahari.ping_api_tick() returns void
language plpgsql security definer set search_path = '' as $$
declare v_url text; v_secret text; v_ts text := extract(epoch from now())::bigint::text;
begin
  select value->>'url' into v_url from prahari.app_config where key = 'tick';
  select decrypted_secret into v_secret from vault.decrypted_secrets where name = 'prahari_tick_secret';
  if v_url is null or v_secret is null then return; end if;
  perform net.http_post(
    url     := v_url,
    headers := jsonb_build_object(
                 'Content-Type', 'application/json',
                 'X-Tick-Timestamp', v_ts,
                 'X-Tick-Signature', encode(extensions.hmac(v_ts, v_secret, 'sha256'), 'hex')),
    body    := '{}'::jsonb);
end $$;

select cron.schedule('prahari-tick',        '* * * * *',  $$select prahari.ping_api_tick()$$);
select cron.schedule('prahari-partitions',  '15 0 * * *', $$select prahari.ensure_monthly_partitions('transactions'); select prahari.ensure_monthly_partitions('payment_decisions')$$);
select cron.schedule('prahari-purge',       '30 0 * * *', $$delete from prahari.request_nonces where seen_at < now() - interval '1 day'; delete from prahari.idempotency_keys where expires_at < now()$$);
```

Local development: insert `app_config('tick', '{"url":"http://host.docker.internal:8000/internal/jobs/tick"}')` from `supabase/seed.sql`; create the Vault secret with `select vault.create_secret('<value>', 'prahari_tick_secret');` from a local-only script that reads the value from `.env` (never commit the value).


---

## Target Postgres Version & Architecture Notes (Phase B1)

- **Target Supabase Postgres major version:** `17` (configured in `supabase/config.jsonc` `db.major_version`).
- **Pre-tenant auth RPCs (Phase B3):** Migration `20261204153000_auth_lookup_functions.sql` adds `SECURITY DEFINER` (`search_path = ''`, granted only to `prahari_api`) functions `prahari.memberships_for_user(uuid)` and `prahari.api_client_by_prefix(text)` for pre-tenant JWT and API-key resolution.
- **Extension placement:** `pgcrypto` and `pg_net` in `extensions` / `net` schema; `pg_cron` in `pg_catalog` (creating `cron` schema).

### Entity Relationship Diagram (Core Entities)

```mermaid
erDiagram
    TENANTS ||--o{ MEMBERSHIPS : has
    TENANTS ||--o{ API_CLIENTS : owns
    TENANTS ||--o{ CUSTOMERS : owns
    CUSTOMERS ||--o{ TRUSTED_CONTACTS : designates
    CUSTOMERS ||--o{ ACCOUNTS : holds
    CUSTOMERS ||--o{ LIQUIDITY_EVENTS : triggers
    CUSTOMERS ||--o{ COMPLAINTS : files
    ACCOUNTS ||--o{ ACCOUNT_VPAS : binds
    ACCOUNTS ||--o{ PAYEE_EDGES : tracks
    ACCOUNTS ||--o{ MULE_FEATURES : aggregates
    ACCOUNTS ||--o{ MULE_SCORES : scores
    ACCOUNTS ||--o{ ALERTS : subjects
    ACCOUNTS ||--o{ CASES : subjects
    ACCOUNTS ||--o{ HOLDS : freezes
    CASES ||--o{ ALERTS : groups
    CASES ||--o{ CASE_NOTES : records
    CASES ||--o{ CASE_EVENTS : audits
    CASES ||--o{ HOLDS : initiates
    CASES ||--o{ AI_DRAFTS : drafts
    CASES ||--o{ STR_REPORTS : files
    HOLDS ||--o{ HOLD_EVENTS : audits
    HOLDS ||--o{ HOLD_EXPLANATIONS : receives
    HOLDS ||--o{ LEA_INSTRUCTIONS : follows
    HOLDS ||--o{ NOTICES : dispatches
    HOLDS ||--o{ SOP_BREACHES : flags
    HOLDS ||--o{ NCRP_REPORTS : escalates
    COMPLAINTS ||--o{ TRACES : starts
    TRACES ||--o{ TRACE_RECOMMENDATIONS : produces
    TRACE_RECOMMENDATIONS }o--o| HOLDS : proposes
```

### RLS Model (Roles × Scopes)

| Role | `tenant` (`app.tenant_id = <uuid>`) | `tenant` (`app.tenant_id` unset) | `network` | `consortium` | `platform` |
| --- | --- | --- | --- | --- | --- |
| `prahari_api` | Read/write own tenant across 34 tenant tables + `audit_log`; `consortium_lookup()` RPC only | Fail-closed (0 rows across all tenant tables & `audit_log`); pre-tenant auth via `SECURITY DEFINER` RPCs (B3) | Blocked from network tables | Blocked unless scoped by hub handler | Read/write `tenants` + platform `audit_log` + consortium/feed tables |
| `prahari_worker` | Same tenant isolation as `prahari_api` | Fail-closed on tenant tables; full access to `jobs` & `outbox` | Read `transactions` & `accounts`, insert `trace_recommendations`, read/write `traces` | Read/write consortium & risk feed tables | Full `tenants` read + platform `audit_log` |
| `prahari_readonly` | `SELECT` only (reporting / audit inspection) | `SELECT` only | `SELECT` only | `SELECT` only | `SELECT` only |

### Partitioning & Retention

- **Monthly range partitions:** `prahari.transactions` (partitioned by `occurred_at`) and `prahari.payment_decisions` (partitioned by `created_at`). `prahari.ensure_monthly_partitions()` maintains previous, current, and 2 future months; the worker calls it on its first tick and then at most every 6 hours (the `prahari-partitions` pg_cron job also runs it where pg_cron exists). Every partition is locked down by `prahari.lock_down_partition` (no app-role grants, RLS forced). No default partition exists so missing partitions fail loudly. App roles receive no direct grants on child partition tables; all access goes through the parent tables.
- **Append-only guarantees:** `audit_log`, `payment_events`, `hold_events`, and `case_events` revoke `UPDATE` from `prahari_api`/`prahari_worker` and attach `BEFORE UPDATE OR DELETE` trigger `prahari.forbid_mutation()`. `payment_decisions` enforces immutability of every column except the state-machine columns (`state`, `state_changed_at`, `release_at`, `confirm_expires_at`, `next_deadline_at`, `version`) via `prahari.protect_decision_snapshot()` (migration 20261213090000).
- **SOP retention:** `holds.retention_until` enforces `max(date_ist(placed_at) + 5 years, account.closed_at + 10 years)` per SOP interpretation I-07.
