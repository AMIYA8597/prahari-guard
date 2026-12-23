-- 18. Retention purge from the worker (P2 item 19).
--
-- The pg_cron 'prahari-purge' job only covers request_nonces and idempotency_keys, and it
-- does not exist where pg_cron is unavailable (local stack, GitHub-ticker fallback). The
-- worker's retention sweeper (prahari.adapters.db.repositories.retention_repo) also removes
-- finished jobs, published outbox rows and expired revoked tokens. It already holds DELETE on
-- jobs, idempotency_keys, request_nonces and revoked_tokens; this grants the one missing
-- privilege. Only rows already published (published_at set) are ever deleted by that code.

grant delete on prahari.outbox to prahari_worker;
