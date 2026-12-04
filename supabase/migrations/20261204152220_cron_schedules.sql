-- 13. pg_cron schedules and signed pg_net tick ping

create or replace function prahari.ping_api_tick() returns void
language plpgsql security definer set search_path = '' as $$
declare v_url text; v_secret text; v_ts text := extract(epoch from now())::bigint::text;
begin
  select value->>'url' into v_url from prahari.app_config where key = 'tick';
  select decrypted_secret into v_secret from vault.decrypted_secrets where name = 'prahari_tick_secret';
  if v_url is null or v_secret is null then return; end if;
  perform net.http_post(
    url     := v_url,
    headers := jsonb_build_object(
                 'Content-Type', 'application/json',
                 'X-Tick-Timestamp', v_ts,
                 'X-Tick-Signature', encode(extensions.hmac(v_ts, v_secret, 'sha256'), 'hex')),
    body    := '{}'::jsonb);
end $$;

select cron.schedule('prahari-tick',       '* * * * *',  $$select prahari.ping_api_tick()$$);
select cron.schedule('prahari-partitions', '15 0 * * *', $$select prahari.ensure_monthly_partitions('transactions'); select prahari.ensure_monthly_partitions('payment_decisions')$$);
select cron.schedule('prahari-purge',      '30 0 * * *', $$delete from prahari.request_nonces where seen_at < now() - interval '1 day'; delete from prahari.idempotency_keys where expires_at < now()$$);
