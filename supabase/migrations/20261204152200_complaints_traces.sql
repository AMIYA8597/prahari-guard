-- 9. Complaints, golden-hour traces, trace recommendations

create table prahari.complaints (
  id                 uuid primary key,
  tenant_id          uuid not null references prahari.tenants(id),
  complaint_ref      text not null,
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
  tenant_id          uuid not null references prahari.tenants(id),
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
