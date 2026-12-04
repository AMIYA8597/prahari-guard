-- 1. Schema, extensions, roles, helper functions

create schema if not exists prahari;
create extension if not exists pgcrypto with schema extensions;
create extension if not exists pg_cron with schema pg_catalog;
create extension if not exists pg_net;

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'prahari_api')      then create role prahari_api nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'prahari_worker')   then create role prahari_worker nologin; end if;
  if not exists (select 1 from pg_roles where rolname = 'prahari_readonly') then create role prahari_readonly nologin; end if;
end $$;

-- Allow postgres to SET ROLE to app roles during migrations and test harness execution.
grant prahari_api, prahari_worker, prahari_readonly to postgres;

revoke all on schema prahari from public;
revoke all on schema prahari from anon, authenticated;
grant usage on schema prahari to prahari_api, prahari_worker, prahari_readonly;

create or replace function prahari.current_tenant() returns uuid
  language sql stable as $$ select nullif(current_setting('app.tenant_id', true), '')::uuid $$;

create or replace function prahari.current_scope() returns text
  language sql stable as $$ select coalesce(nullif(current_setting('app.scope', true), ''), 'tenant') $$;

create or replace function prahari.touch_updated_at() returns trigger language plpgsql as $$
begin new.updated_at := now(); return new; end $$;

create or replace function prahari.forbid_mutation() returns trigger language plpgsql as $$
begin raise exception 'append-only table %: % is not allowed', tg_table_name, tg_op using errcode = '42501'; end $$;
