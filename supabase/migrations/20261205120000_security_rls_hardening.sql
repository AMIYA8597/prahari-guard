-- 15. Part 4 Milestone 2: RLS hardening on models, request_nonces, app_config, and consortium_signals

-- Global ML model registry: authenticated backend can read; only platform scope can write
alter table prahari.models enable row level security;
alter table prahari.models force row level security;
create policy models_select on prahari.models
  for select to prahari_api, prahari_worker
  using (true);
create policy models_insert on prahari.models
  for insert to prahari_api, prahari_worker
  with check (prahari.current_scope() = 'platform');
create policy models_update on prahari.models
  for update to prahari_api, prahari_worker
  using (prahari.current_scope() = 'platform')
  with check (prahari.current_scope() = 'platform');
create policy models_delete on prahari.models
  for delete to prahari_api, prahari_worker
  using (prahari.current_scope() = 'platform');

-- Request nonces: backend-only anti-replay store (zero anon/authenticated/readonly write access)
alter table prahari.request_nonces enable row level security;
alter table prahari.request_nonces force row level security;
create policy request_nonces_backend on prahari.request_nonces
  for all to prahari_api, prahari_worker
  using (true)
  with check (true);

-- App config: backend can read; only platform scope can mutate
alter table prahari.app_config enable row level security;
alter table prahari.app_config force row level security;
create policy app_config_select on prahari.app_config
  for select to prahari_api, prahari_worker
  using (true);
create policy app_config_insert on prahari.app_config
  for insert to prahari_api, prahari_worker
  with check (prahari.current_scope() = 'platform');
create policy app_config_update on prahari.app_config
  for update to prahari_api, prahari_worker
  using (prahari.current_scope() = 'platform')
  with check (prahari.current_scope() = 'platform');

-- Consortium signals: enforce reporting_tenant_id matches acting tenant on bank writes
drop policy if exists hub_access on prahari.consortium_signals;
create policy consortium_signals_select on prahari.consortium_signals
  for select to prahari_api, prahari_worker
  using (
    prahari.current_scope() in ('consortium', 'network', 'platform')
    or reporting_tenant_id = prahari.current_tenant()
  );
create policy consortium_signals_insert on prahari.consortium_signals
  for insert to prahari_api, prahari_worker
  with check (
    prahari.current_scope() in ('consortium', 'platform')
    and (prahari.current_tenant() is null or reporting_tenant_id = prahari.current_tenant())
  );
