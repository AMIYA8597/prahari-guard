-- Security hardening found by the full-repo review (R8, R11, R20). Additive: no data is
-- rewritten or dropped. A duplicate non-terminal ACCOUNT hold would make the new unique
-- index fail to build; that is intended (it would already violate SOP I-09).

-- 1. Partitions of `transactions` and `payment_decisions`.
-- Postgres does not apply a partitioned parent's RLS when a partition is queried directly,
-- and the blanket grants reached every partition. App roles must go through the parent
-- (which carries the tenant_isolation policy); privileges are only checked on the parent.
create or replace function prahari.lock_down_partition(p_partition text)
returns void language plpgsql security definer set search_path = '' as $$
begin
  execute format('revoke all on prahari.%I from prahari_api, prahari_worker, prahari_readonly', p_partition);
  -- RLS on with no policy: denies every non-owner even if a grant is added back later.
  execute format('alter table prahari.%I enable row level security', p_partition);
  execute format('alter table prahari.%I force row level security', p_partition);
end $$;
revoke all on function prahari.lock_down_partition(text) from public;

do $$
declare r record;
begin
  for r in
    select c.relname
    from pg_inherits i
    join pg_class c on c.oid = i.inhrelid
    join pg_class p on p.oid = i.inhparent
    join pg_namespace n on n.oid = p.relnamespace
    where n.nspname = 'prahari' and p.relname in ('transactions', 'payment_decisions')
  loop
    perform prahari.lock_down_partition(r.relname);
  end loop;
end $$;

-- 2. Partition maintenance that works without pg_cron and without owner rights.
-- Runs with owner rights behind a parent allow-list, so the worker (or the CLI) can roll
-- months forward; every new partition is locked down the same way as above.
create or replace function prahari.ensure_monthly_partitions(p_parent text, p_months_ahead int default 2)
returns void language plpgsql security definer set search_path = '' as $$
declare
  m date := (date_trunc('month', now()) - interval '1 month')::date;
  i int;
  v_name text;
begin
  if p_parent not in ('transactions', 'payment_decisions') then
    raise exception 'unsupported partitioned table %', p_parent using errcode = '22023';
  end if;
  if p_months_ahead < 0 or p_months_ahead > 24 then
    raise exception 'p_months_ahead out of range' using errcode = '22023';
  end if;
  for i in 0..(p_months_ahead + 1) loop
    v_name := p_parent || '_' || to_char(m + make_interval(months => i), 'YYYY_MM');
    execute format(
      'create table if not exists prahari.%I partition of prahari.%I for values from (%L) to (%L)',
      v_name, p_parent,
      (m + make_interval(months => i))::date, (m + make_interval(months => i + 1))::date);
    perform prahari.lock_down_partition(v_name);
  end loop;
end $$;
revoke all on function prahari.ensure_monthly_partitions(text, int) from public;
grant execute on function prahari.ensure_monthly_partitions(text, int) to prahari_worker;

-- 3. A recorded payment decision is evidence: only the state-machine columns may change.
create or replace function prahari.protect_decision_snapshot() returns trigger language plpgsql as $$
begin
  if (to_jsonb(new) - array['state','state_changed_at','release_at','confirm_expires_at',
                            'next_deadline_at','version'])
     is distinct from
     (to_jsonb(old) - array['state','state_changed_at','release_at','confirm_expires_at',
                            'next_deadline_at','version']) then
    raise exception 'decision evidence is immutable' using errcode = '42501';
  end if;
  return new;
end $$;

-- 4. The pg_net tick signs with a vault secret: only the scheduler (owner) may run it,
-- and app roles may no longer repoint its URL through app_config.
revoke all on function prahari.ping_api_tick() from public, prahari_api, prahari_worker, prahari_readonly;
drop policy if exists app_config_insert on prahari.app_config;
drop policy if exists app_config_update on prahari.app_config;
revoke insert, update, delete on prahari.app_config from prahari_api, prahari_worker;

-- 5. SOP I-09: at most one non-terminal ACCOUNT-level hold per account, enforced by the
-- database so two concurrent proposals cannot both pass the application check.
create unique index holds_one_open_account_hold
  on prahari.holds (tenant_id, account_id)
  where scope = 'ACCOUNT' and state not in ('REJECTED_PROPOSAL', 'RELEASED', 'AUTO_RELEASED');
