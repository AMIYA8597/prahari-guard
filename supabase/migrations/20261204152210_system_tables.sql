-- 11. System tables: jobs, outbox, idempotency_keys, append-only audit_log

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
  tenant_id    uuid,
  seq          bigint not null,
  occurred_at  timestamptz not null,
  actor_type   text not null check (actor_type in ('USER','API_CLIENT','SYSTEM','AGENT')),
  actor_id     text not null,
  action       text not null,
  entity_type  text not null,
  entity_id    text not null,
  request_id   text,
  payload      jsonb not null,
  prev_hash    bytea not null,
  hash         bytea not null,
  unique nulls not distinct (tenant_id, seq)
);
create trigger audit_log_append_only before update or delete on prahari.audit_log
  for each row execute function prahari.forbid_mutation();
