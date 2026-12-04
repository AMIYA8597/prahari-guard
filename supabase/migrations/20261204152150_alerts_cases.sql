-- 7. Alerts, cases, case notes, append-only case events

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
  case_number         text not null,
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
create trigger case_events_append_only before update or delete on prahari.case_events
  for each row execute function prahari.forbid_mutation();
