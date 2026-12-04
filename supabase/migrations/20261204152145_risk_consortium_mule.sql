-- 6. Risk feeds, consortium hub, mule features & scores

create table prahari.mobile_risk (
  net_id      bytea primary key,
  level       text not null check (level in ('MEDIUM','HIGH','VERY_HIGH')),
  source      text not null,
  listed_at   timestamptz not null,
  expires_at  timestamptz
);

create table prahari.revoked_mobiles (
  net_id      bytea primary key,
  revoked_at  timestamptz not null
);

create table prahari.consortium_identifiers (
  net_id            bytea primary key,
  key_id            text  not null,
  id_type           text  not null check (id_type in ('MOBILE','VPA','ACCOUNT','DEVICE')),
  risk_level        text  not null check (risk_level in ('WATCH','SUSPECT','CONFIRMED_MULE','CLEARED')),
  score             numeric(5,4) not null default 0,
  reporting_banks   integer not null default 0,
  first_reported_at timestamptz not null,
  last_signal_at    timestamptz not null,
  cluster_id        uuid
);

create table prahari.consortium_signals (
  id                   uuid primary key,
  reporting_tenant_id  uuid not null references prahari.tenants(id),
  net_id               bytea not null,
  id_type              text  not null,
  signal               text  not null check (signal in ('MULE_SUSPECT','MULE_CONFIRMED','RELEASED_GENUINE','FRAUD_VICTIM_PAYEE')),
  score                numeric(5,4),
  evidence_ref         text,
  created_at           timestamptz not null
);
create index on prahari.consortium_signals (net_id, created_at desc);

create table prahari.consortium_links (
  net_id_a    bytea not null,
  net_id_b    bytea not null,
  link_type   text  not null check (link_type in ('SAME_ACCOUNT','SHARED_DEVICE','FUND_FLOW')),
  weight      numeric not null default 1,
  first_seen  timestamptz not null,
  last_seen   timestamptz not null,
  primary key (net_id_a, net_id_b, link_type),
  check (net_id_a < net_id_b)
);

create table prahari.consortium_clusters (
  cluster_id      uuid primary key,
  size            integer not null,
  confirmed_count integer not null,
  risk_level      text not null check (risk_level in ('WATCH','SUSPECT','CONFIRMED_MULE')),
  computed_at     timestamptz not null
);

create table prahari.mule_features (
  tenant_id                 uuid not null references prahari.tenants(id),
  account_id                uuid not null references prahari.accounts(id),
  as_of                     timestamptz not null,
  account_age_days          integer not null,
  credits_24h_count         integer not null,
  credits_24h_paise         bigint  not null,
  distinct_payers_24h       integer not null,
  distinct_payer_banks_24h  integer not null,
  pass_through_ratio_1h     numeric(6,4),
  median_dwell_minutes      numeric(10,2),
  credits_30d_paise         bigint  not null,
  declared_ratio_30d        numeric(10,4),
  dormant_reactivated       boolean not null,
  new_device_before_burst   boolean not null,
  primary key (tenant_id, account_id)
);

create table prahari.mule_scores (
  tenant_id     uuid not null references prahari.tenants(id),
  account_id    uuid not null references prahari.accounts(id),
  score         numeric(5,4) not null check (score between 0 and 1),
  model         text not null,
  top_reasons   text[] not null,
  computed_at   timestamptz not null,
  primary key (tenant_id, account_id)
);
