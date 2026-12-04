-- 2. Identity, memberships, API clients, nonces, counters, app_config

create table prahari.tenants (
  id                    uuid primary key,
  code                  text not null unique check (code ~ '^[A-Z0-9_]{3,16}$'),
  name                  text not null check (length(name) between 2 and 120),
  kind                  text not null check (kind in ('BANK','CONSORTIUM_HUB','PLATFORM')),
  bank_code             text unique check (bank_code ~ '^[A-Z]{4}$'),
  demo_mode             boolean not null default false,
  clock_offset_seconds  bigint  not null default 0 check (clock_offset_seconds >= 0),
  nodal_officer         jsonb   not null default '{}'::jsonb,
  settings              jsonb   not null default '{}'::jsonb,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);
create trigger tenants_touch_updated_at before update on prahari.tenants
  for each row execute function prahari.touch_updated_at();

create table prahari.memberships (
  tenant_id     uuid not null references prahari.tenants(id),
  user_id       uuid not null,
  role          text not null check (role in ('ANALYST','NODAL_OFFICER','COMPLIANCE_OFFICER','BANK_ADMIN','AUDITOR','CONSORTIUM_OPERATOR','PLATFORM_ADMIN')),
  display_name  text not null check (length(display_name) between 1 and 80),
  active        boolean not null default true,
  created_at    timestamptz not null default now(),
  primary key (tenant_id, user_id, role)
);
create index on prahari.memberships (user_id) where active;

create table prahari.api_clients (
  id                  uuid primary key,
  tenant_id           uuid not null references prahari.tenants(id),
  name                text not null check (length(name) between 2 and 80),
  key_prefix          text not null unique check (key_prefix ~ '^prk_(live|test)_[a-z0-9]{8}$'),
  key_hash            bytea not null,
  signing_secret_enc  bytea not null,
  scopes              text[] not null check (cardinality(scopes) > 0),
  allowed_ips         cidr[],
  status              text not null check (status in ('ACTIVE','REVOKED')),
  last_used_at        timestamptz,
  created_by          uuid not null,
  created_at          timestamptz not null default now(),
  revoked_at          timestamptz
);

create table prahari.request_nonces (
  api_client_id uuid not null,
  nonce         text not null check (length(nonce) between 16 and 64),
  seen_at       timestamptz not null,
  primary key (api_client_id, nonce)
);

create table prahari.tenant_counters (
  tenant_id uuid not null references prahari.tenants(id),
  name      text not null,
  value     bigint not null default 0,
  primary key (tenant_id, name)
);

create table prahari.app_config (
  key        text primary key,
  value      jsonb not null,
  updated_at timestamptz not null default now()
);
create trigger app_config_touch_updated_at before update on prahari.app_config
  for each row execute function prahari.touch_updated_at();
