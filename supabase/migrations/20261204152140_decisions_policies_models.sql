-- 5. Partitioned payment decisions, refs, events, policies, models, shadow scores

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
  payer_model             text not null,
  payee_model             text,
  policy_version          text not null,
  policy_hash             text not null,
  feature_schema_version  text not null,
  feature_snapshot        jsonb not null,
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
create trigger payment_events_append_only before update or delete on prahari.payment_events
  for each row execute function prahari.forbid_mutation();

create table prahari.policies (
  tenant_id     uuid not null references prahari.tenants(id),
  version       text not null check (version ~ '^[0-9]{4}\.[0-9]{2}\.[0-9]+$'),
  content       jsonb not null,
  content_hash  text not null,
  status        text not null check (status in ('DRAFT','PENDING_APPROVAL','SHADOW','ACTIVE','RETIRED')),
  simulation    jsonb,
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
  artifact_uri            text,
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
