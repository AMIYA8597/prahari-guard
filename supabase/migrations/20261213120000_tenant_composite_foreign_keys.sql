-- Same-tenant referential integrity (defence in depth behind RLS, R8/R15).
--
-- Child tables referenced their parents by `id` alone, so a row in tenant A could point at a
-- customer, account, case or hold owned by tenant B; only application code prevented it.
-- This migration adds composite (tenant_id, <fk>) foreign keys so Postgres itself rejects
-- cross-tenant links. It only ADDS constraints: no data is changed or dropped. The original
-- single-column foreign keys are kept.
--
-- Constraints are created NOT VALID (no long lock on creation) and then validated. If
-- validation fails, existing data already contains a cross-tenant link and needs
-- investigation; the migration then aborts without changing anything.
--
-- Not covered here: `traces.complaint_id` (network-scoped table without tenant_id) and
-- partitioned tables, whose parent keys are already tenant-qualified.

-- Parent keys: (tenant_id, id) must be unique to be referenced.
alter table prahari.customers add constraint customers_tenant_id_id_key unique (tenant_id, id);
alter table prahari.accounts  add constraint accounts_tenant_id_id_key  unique (tenant_id, id);
alter table prahari.cases     add constraint cases_tenant_id_id_key     unique (tenant_id, id);
alter table prahari.holds     add constraint holds_tenant_id_id_key     unique (tenant_id, id);

-- customer references
alter table prahari.accounts add constraint accounts_customer_same_tenant_fk
  foreign key (tenant_id, customer_id) references prahari.customers (tenant_id, id) not valid;
alter table prahari.trusted_contacts add constraint trusted_contacts_customer_same_tenant_fk
  foreign key (tenant_id, customer_id) references prahari.customers (tenant_id, id) not valid;
alter table prahari.liquidity_events add constraint liquidity_events_customer_same_tenant_fk
  foreign key (tenant_id, customer_id) references prahari.customers (tenant_id, id) not valid;
alter table prahari.notices add constraint notices_customer_same_tenant_fk
  foreign key (tenant_id, customer_id) references prahari.customers (tenant_id, id) not valid;
alter table prahari.complaints add constraint complaints_customer_same_tenant_fk
  foreign key (tenant_id, customer_id) references prahari.customers (tenant_id, id) not valid;

-- account references
alter table prahari.account_vpas add constraint account_vpas_account_same_tenant_fk
  foreign key (tenant_id, account_id) references prahari.accounts (tenant_id, id) not valid;
alter table prahari.liquidity_events add constraint liquidity_events_account_same_tenant_fk
  foreign key (tenant_id, account_id) references prahari.accounts (tenant_id, id) not valid;
alter table prahari.payee_edges add constraint payee_edges_payer_account_same_tenant_fk
  foreign key (tenant_id, payer_account_id) references prahari.accounts (tenant_id, id) not valid;
alter table prahari.mule_features add constraint mule_features_account_same_tenant_fk
  foreign key (tenant_id, account_id) references prahari.accounts (tenant_id, id) not valid;
alter table prahari.mule_scores add constraint mule_scores_account_same_tenant_fk
  foreign key (tenant_id, account_id) references prahari.accounts (tenant_id, id) not valid;
alter table prahari.alerts add constraint alerts_subject_account_same_tenant_fk
  foreign key (tenant_id, subject_account_id) references prahari.accounts (tenant_id, id) not valid;
alter table prahari.cases add constraint cases_subject_account_same_tenant_fk
  foreign key (tenant_id, subject_account_id) references prahari.accounts (tenant_id, id) not valid;
alter table prahari.holds add constraint holds_account_same_tenant_fk
  foreign key (tenant_id, account_id) references prahari.accounts (tenant_id, id) not valid;
alter table prahari.lea_instructions add constraint lea_instructions_account_same_tenant_fk
  foreign key (tenant_id, account_id) references prahari.accounts (tenant_id, id) not valid;
-- A trace recommendation is stored under the tenant that holds the account.
alter table prahari.trace_recommendations add constraint trace_recommendations_account_same_tenant_fk
  foreign key (tenant_id, account_id) references prahari.accounts (tenant_id, id) not valid;

-- case references
alter table prahari.case_notes add constraint case_notes_case_same_tenant_fk
  foreign key (tenant_id, case_id) references prahari.cases (tenant_id, id) not valid;
alter table prahari.case_events add constraint case_events_case_same_tenant_fk
  foreign key (tenant_id, case_id) references prahari.cases (tenant_id, id) not valid;
alter table prahari.holds add constraint holds_case_same_tenant_fk
  foreign key (tenant_id, case_id) references prahari.cases (tenant_id, id) not valid;
alter table prahari.ai_drafts add constraint ai_drafts_case_same_tenant_fk
  foreign key (tenant_id, case_id) references prahari.cases (tenant_id, id) not valid;
alter table prahari.str_reports add constraint str_reports_case_same_tenant_fk
  foreign key (tenant_id, case_id) references prahari.cases (tenant_id, id) not valid;
alter table prahari.evidence_files add constraint evidence_files_case_same_tenant_fk
  foreign key (tenant_id, case_id) references prahari.cases (tenant_id, id) not valid;

-- hold references
alter table prahari.hold_events add constraint hold_events_hold_same_tenant_fk
  foreign key (tenant_id, hold_id) references prahari.holds (tenant_id, id) not valid;
alter table prahari.hold_explanations add constraint hold_explanations_hold_same_tenant_fk
  foreign key (tenant_id, hold_id) references prahari.holds (tenant_id, id) not valid;
alter table prahari.lea_instructions add constraint lea_instructions_hold_same_tenant_fk
  foreign key (tenant_id, hold_id) references prahari.holds (tenant_id, id) not valid;
alter table prahari.notices add constraint notices_hold_same_tenant_fk
  foreign key (tenant_id, hold_id) references prahari.holds (tenant_id, id) not valid;
alter table prahari.sop_breaches add constraint sop_breaches_hold_same_tenant_fk
  foreign key (tenant_id, hold_id) references prahari.holds (tenant_id, id) not valid;
alter table prahari.trace_recommendations add constraint trace_recommendations_hold_same_tenant_fk
  foreign key (tenant_id, hold_id) references prahari.holds (tenant_id, id) not valid;
alter table prahari.ncrp_reports add constraint ncrp_reports_hold_same_tenant_fk
  foreign key (tenant_id, hold_id) references prahari.holds (tenant_id, id) not valid;

-- Validate everything (fails, and rolls the migration back, on any existing cross-tenant link).
do $$
declare
  r record;
begin
  for r in
    select conrelid::regclass as tbl, conname
    from pg_constraint
    where connamespace = 'prahari'::regnamespace
      and contype = 'f'
      and conname like '%\_same\_tenant\_fk' escape '\'
      and not convalidated
  loop
    execute format('alter table %s validate constraint %I', r.tbl, r.conname);
  end loop;
end
$$;
