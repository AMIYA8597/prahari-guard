-- 8. SOP holds, append-only hold events, explanations, LEA instructions, notices, breaches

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
  proposed_by               text not null,
  proposed_at               timestamptz not null,
  approved_by               uuid,
  approved_at               timestamptz,
  second_approved_by        uuid,
  second_approved_at        timestamptz,
  placed_at                 timestamptz,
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
  check ((scope = 'AMOUNT' and amount_paise is not null and amount_paise > 0) or (scope = 'ACCOUNT' and amount_paise is null)),
  check (second_approved_by is null or second_approved_by <> approved_by)
);
create index on prahari.holds (tenant_id, state, placed_at desc);
create index on prahari.holds (next_deadline_at) where next_deadline_at is not null;
create index on prahari.holds (tenant_id, account_id);
create trigger holds_touch_updated_at before update on prahari.holds
  for each row execute function prahari.touch_updated_at();

create table prahari.hold_events (
  id           uuid primary key,
  tenant_id    uuid not null references prahari.tenants(id),
  hold_id      uuid not null references prahari.holds(id),
  from_state   text,
  to_state     text not null,
  event        text not null,
  actor_type   text not null check (actor_type in ('USER','API_CLIENT','SYSTEM','AGENT')),
  actor_id     text not null,
  effective_at timestamptz not null,
  recorded_at  timestamptz not null default now(),
  details      jsonb not null default '{}'::jsonb
);
create index on prahari.hold_events (tenant_id, hold_id, effective_at);
create trigger hold_events_append_only before update or delete on prahari.hold_events
  for each row execute function prahari.forbid_mutation();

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
