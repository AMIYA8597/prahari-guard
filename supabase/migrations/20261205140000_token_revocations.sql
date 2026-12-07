-- 17. Part 7 Milestone 2: Durable JWT & user session revocation tables with FORCE RLS

create table prahari.revoked_tokens (
  token_id    text primary key check (length(token_id) between 1 and 256),
  expires_at  timestamptz not null,
  revoked_at  timestamptz not null default now()
);
create index on prahari.revoked_tokens (expires_at);

create table prahari.revoked_user_sessions (
  user_id         uuid primary key,
  revoked_before  timestamptz not null,
  updated_at      timestamptz not null default now()
);

alter table prahari.revoked_tokens enable row level security;
alter table prahari.revoked_tokens force row level security;
create policy revoked_tokens_backend on prahari.revoked_tokens
  for all to prahari_api, prahari_worker
  using (true)
  with check (true);

alter table prahari.revoked_user_sessions enable row level security;
alter table prahari.revoked_user_sessions force row level security;
create policy revoked_user_sessions_backend on prahari.revoked_user_sessions
  for all to prahari_api, prahari_worker
  using (true)
  with check (true);

grant select, insert, update on prahari.revoked_tokens, prahari.revoked_user_sessions to prahari_api, prahari_worker;
grant delete on prahari.revoked_tokens, prahari.revoked_user_sessions to prahari_worker;
grant select on prahari.revoked_tokens, prahari.revoked_user_sessions to prahari_readonly;
