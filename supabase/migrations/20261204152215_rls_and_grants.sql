-- 12. RLS enablement, policies, grants, security-definer lookup functions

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

-- Tenants: a tenant sees itself; platform/network/consortium scopes see all; platform writes
alter table prahari.tenants enable row level security;
alter table prahari.tenants force row level security;
create policy tenant_self on prahari.tenants for select to prahari_api, prahari_worker
  using (id = prahari.current_tenant() or prahari.current_scope() in ('platform','network','consortium'));
create policy tenant_admin on prahari.tenants for all to prahari_api
  using (prahari.current_scope() = 'platform')
  with check (prahari.current_scope() = 'platform');

-- Traces: requester sees its traces; network/consortium scope sees all
alter table prahari.traces enable row level security;
alter table prahari.traces force row level security;
create policy traces_access on prahari.traces for all to prahari_api, prahari_worker
  using (requested_by_tenant_id = prahari.current_tenant() or prahari.current_scope() in ('network','consortium'))
  with check (requested_by_tenant_id = prahari.current_tenant() or prahari.current_scope() in ('network','consortium'));

-- Consortium & feeds: only hub/network/platform scope reads tables directly; banks use security-definer lookups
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
alter table prahari.jobs   enable row level security;
alter table prahari.jobs   force row level security;
alter table prahari.outbox enable row level security;
alter table prahari.outbox force row level security;
create policy worker_all on prahari.jobs   for all to prahari_worker using (true) with check (true);
create policy worker_all on prahari.outbox for all to prahari_worker using (true) with check (true);
create policy api_enqueue on prahari.jobs   for insert to prahari_api with check (tenant_id is not distinct from prahari.current_tenant());
create policy api_emit    on prahari.outbox for insert to prahari_api with check (tenant_id is not distinct from prahari.current_tenant());

alter table prahari.audit_log enable row level security;
alter table prahari.audit_log force row level security;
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
