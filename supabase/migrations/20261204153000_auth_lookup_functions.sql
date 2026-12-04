-- 14. Security-definer pre-tenant auth lookup functions (Phase B3)

create or replace function prahari.memberships_for_user(p_user uuid)
returns table (
  tenant_id uuid,
  tenant_code text,
  tenant_kind text,
  role text,
  display_name text
)
language sql stable security definer set search_path = '' as $$
  select m.tenant_id, t.code, t.kind, m.role, m.display_name
  from prahari.memberships m
  join prahari.tenants t on t.id = m.tenant_id
  where m.user_id = p_user
    and m.active = true
$$;
revoke all on function prahari.memberships_for_user(uuid) from public;
grant execute on function prahari.memberships_for_user(uuid) to prahari_api;

create or replace function prahari.api_client_by_prefix(p_prefix text)
returns table (
  id uuid,
  tenant_id uuid,
  tenant_code text,
  tenant_kind text,
  key_hash bytea,
  signing_secret_enc bytea,
  scopes text[],
  allowed_ips cidr[],
  status text
)
language sql stable security definer set search_path = '' as $$
  select c.id, c.tenant_id, t.code, t.kind, c.key_hash, c.signing_secret_enc,
         c.scopes, c.allowed_ips, c.status
  from prahari.api_clients c
  join prahari.tenants t on t.id = c.tenant_id
  where c.key_prefix = p_prefix
$$;
revoke all on function prahari.api_client_by_prefix(text) from public;
grant execute on function prahari.api_client_by_prefix(text) to prahari_api;
