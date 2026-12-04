-- 4. Partitioned transactions, transaction_refs, partition management

create table prahari.transactions (
  id                      uuid not null,
  tenant_id               uuid not null,
  occurred_at             timestamptz not null,
  txn_ref                 text not null check (length(txn_ref) between 1 and 64),
  rrn                     text check (rrn ~ '^[0-9]{12}$'),
  rail                    text not null check (rail in ('UPI','IMPS','NEFT','RTGS','INTRA','ATM_CASH','CARD_POS','CARD_ECOM')),
  direction               text not null check (direction in ('DEBIT','CREDIT')),
  account_id              uuid not null,
  counterparty_kind       text check (counterparty_kind in ('VPA','ACCOUNT','MERCHANT','CASH','CARD_NETWORK')),
  counterparty_bidx       bytea,
  counterparty_net_id     bytea,
  counterparty_bank_code  text check (counterparty_bank_code ~ '^[A-Z]{4}$'),
  amount_paise            bigint not null check (amount_paise > 0),
  balance_after_paise     bigint,
  channel                 text check (channel in ('MOBILE_APP','NET_BANKING','BRANCH','ATM','POS','API')),
  device_bidx             bytea,
  device_net_id           bytea,
  status                  text not null check (status in ('COMPLETED','REVERSED','FAILED')),
  decision_id             uuid,
  created_at              timestamptz not null default now(),
  primary key (id, occurred_at)
) partition by range (occurred_at);
create index on prahari.transactions (tenant_id, account_id, occurred_at desc);
create index on prahari.transactions (rrn, direction);
create index on prahari.transactions (counterparty_net_id, occurred_at desc);

create table prahari.transaction_refs (
  tenant_id    uuid not null references prahari.tenants(id),
  txn_ref      text not null,
  txn_id       uuid not null,
  occurred_at  timestamptz not null,
  payload_hash bytea not null,
  primary key (tenant_id, txn_ref)
);

create or replace function prahari.ensure_monthly_partitions(p_parent text, p_months_ahead int default 2)
returns void language plpgsql as $$
declare m date := date_trunc('month', now())::date - interval '1 month'; i int;
begin
  for i in 0..(p_months_ahead + 1) loop
    execute format(
      'create table if not exists prahari.%I partition of prahari.%I for values from (%L) to (%L)',
      p_parent || '_' || to_char(m + (i || ' month')::interval, 'YYYY_MM'), p_parent,
      (m + (i || ' month')::interval)::date, (m + ((i + 1) || ' month')::interval)::date);
  end loop;
end $$;
select prahari.ensure_monthly_partitions('transactions');
