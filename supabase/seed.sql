-- Minimal, synthetic, idempotent seed data (no users, no PII).
-- Fixed deterministic UUIDs allow integration tests to reference seed tenants directly.

insert into prahari.tenants (id, code, name, kind, bank_code, demo_mode, nodal_officer, settings)
values
  (
    '01930000-0000-7000-8000-000000000001',
    'PLATFORM',
    'Prahari Platform Operator',
    'PLATFORM',
    null,
    true,
    '{}'::jsonb,
    '{}'::jsonb
  ),
  (
    '01930000-0000-7000-8000-000000000002',
    'PRHUB',
    'Prahari Consortium Hub',
    'CONSORTIUM_HUB',
    null,
    true,
    '{}'::jsonb,
    '{}'::jsonb
  ),
  (
    '01930000-0000-7000-8000-000000000011',
    'PRBA',
    'Pragati Rashtriya Bank (Synthetic)',
    'BANK',
    'PRBA',
    true,
    '{
      "name": "Nodal Officer PRBA (synthetic)",
      "email": "nodal.prba@example.test",
      "phone": "+910000000011",
      "address": "Synthetic Nodal Desk, Mumbai"
    }'::jsonb,
    '{}'::jsonb
  ),
  (
    '01930000-0000-7000-8000-000000000012',
    'PRBB',
    'Prabhat Bharatiya Bank (Synthetic)',
    'BANK',
    'PRBB',
    true,
    '{
      "name": "Nodal Officer PRBB (synthetic)",
      "email": "nodal.prbb@example.test",
      "phone": "+910000000012",
      "address": "Synthetic Nodal Desk, Bengaluru"
    }'::jsonb,
    '{}'::jsonb
  ),
  (
    '01930000-0000-7000-8000-000000000013',
    'PRBC',
    'Pravah Cooperative Bank (Synthetic)',
    'BANK',
    'PRBC',
    true,
    '{
      "name": "Nodal Officer PRBC (synthetic)",
      "email": "nodal.prbc@example.test",
      "phone": "+910000000013",
      "address": "Synthetic Nodal Desk, Kolkata"
    }'::jsonb,
    '{}'::jsonb
  )
on conflict (id) do update
set
  code = excluded.code,
  name = excluded.name,
  kind = excluded.kind,
  bank_code = excluded.bank_code,
  demo_mode = excluded.demo_mode,
  nodal_officer = excluded.nodal_officer;

insert into prahari.app_config (key, value)
values
  ('tick', '{"url": "http://host.docker.internal:8000/internal/jobs/tick"}'::jsonb)
on conflict (key) do update
set value = excluded.value;
