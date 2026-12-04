-- 3. Customers, trusted contacts, accounts, VPAs, liquidity events, payee edges

create table prahari.customers (
  id                         uuid primary key,
  tenant_id                  uuid not null references prahari.tenants(id),
  external_ref               text not null check (length(external_ref) between 1 and 64),
  customer_type              text not null check (customer_type in ('INDIVIDUAL','BUSINESS')),
  full_name_enc              bytea not null,
  mobile_enc                 bytea,
  mobile_bidx                bytea,
  email_enc                  bytea,
  birth_year                 smallint check (birth_year between 1900 and 2100),
  is_person_with_disability  boolean not null default false,
  preferred_language         text not null default 'en' check (preferred_language in ('en','hi','bn')),
  kyc_risk_category          text not null default 'LOW' check (kyc_risk_category in ('LOW','MEDIUM','HIGH')),
  kill_switch_on             boolean not null default false,
  kill_switch_changed_at     timestamptz,
  created_at                 timestamptz not null default now(),
  updated_at                 timestamptz not null default now(),
  unique (tenant_id, external_ref)
);
create index on prahari.customers (tenant_id, mobile_bidx);
create trigger customers_touch_updated_at before update on prahari.customers
  for each row execute function prahari.touch_updated_at();

create table prahari.trusted_contacts (
  id                    uuid primary key,
  tenant_id             uuid not null references prahari.tenants(id),
  customer_id           uuid not null references prahari.customers(id),
  contact_name_enc      bytea not null,
  contact_mobile_enc    bytea not null,
  contact_mobile_bidx   bytea not null,
  set_at                timestamptz not null,
  effective_from        timestamptz not null,
  revoked_at            timestamptz,
  check (effective_from >= set_at)
);
create unique index trusted_contacts_one_active on prahari.trusted_contacts (customer_id) where revoked_at is null;

create table prahari.accounts (
  id                    uuid primary key,
  tenant_id             uuid not null references prahari.tenants(id),
  customer_id           uuid not null references prahari.customers(id),
  account_number_enc    bytea not null,
  account_bidx          bytea not null,
  ifsc                  text  not null check (ifsc ~ '^[A-Z]{4}0[A-Z0-9]{6}$'),
  account_type          text  not null check (account_type in ('INDIVIDUAL','SOLE_PROPRIETORSHIP','PARTNERSHIP','COMPANY','TRUST','NODAL','POOL','ESCROW','SPECIAL_PURPOSE')),
  status                text  not null check (status in ('ACTIVE','DORMANT','CLOSED')),
  opened_at             timestamptz not null,
  closed_at             timestamptz,
  declared_profile      jsonb not null check (declared_profile ? 'expected_monthly_credit_paise' and declared_profile ? 'occupation'),
  balance_paise         bigint not null default 0,
  balance_as_of         timestamptz,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  unique (tenant_id, account_bidx)
);
create index on prahari.accounts (tenant_id, customer_id);
create trigger accounts_touch_updated_at before update on prahari.accounts
  for each row execute function prahari.touch_updated_at();

create table prahari.account_vpas (
  tenant_id   uuid not null references prahari.tenants(id),
  vpa_bidx    bytea not null,
  account_id  uuid not null references prahari.accounts(id),
  net_id      bytea not null,
  created_at  timestamptz not null default now(),
  primary key (tenant_id, vpa_bidx)
);

create table prahari.liquidity_events (
  id            uuid primary key,
  tenant_id     uuid not null references prahari.tenants(id),
  customer_id   uuid not null references prahari.customers(id),
  account_id    uuid references prahari.accounts(id),
  kind          text not null check (kind in ('FD_PREMATURE_CLOSURE','RD_PREMATURE_CLOSURE','LOAN_TOPUP','OVERDRAFT_DRAWDOWN','INSURANCE_SURRENDER','MF_REDEMPTION')),
  amount_paise  bigint not null check (amount_paise > 0),
  occurred_at   timestamptz not null,
  created_at    timestamptz not null default now()
);
create index on prahari.liquidity_events (tenant_id, customer_id, occurred_at desc);

create table prahari.payee_edges (
  tenant_id               uuid not null references prahari.tenants(id),
  payer_account_id        uuid not null references prahari.accounts(id),
  payee_bidx              bytea not null,
  first_seen_at           timestamptz not null,
  last_paid_at            timestamptz,
  payment_count           integer not null default 0,
  total_paise             bigint  not null default 0,
  whitelisted_at          timestamptz,
  whitelist_effective_at  timestamptz,
  primary key (tenant_id, payer_account_id, payee_bidx)
);
