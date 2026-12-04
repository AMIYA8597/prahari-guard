-- 10. Investigator drafts, STR reports, NCRP reports

create table prahari.ai_drafts (
  id              uuid primary key,
  tenant_id       uuid not null references prahari.tenants(id),
  case_id         uuid not null references prahari.cases(id),
  kind            text not null check (kind in ('CASE_NARRATIVE','CUSTOMER_NOTICE','STR_DRAFT','NCRP_SUMMARY')),
  language        text not null check (language in ('en','hi','bn')),
  content         jsonb not null,
  model           text not null,
  prompt_version  text not null,
  status          text not null check (status in ('DRAFT','APPROVED','REJECTED','SUPERSEDED')),
  created_by      text not null,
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
