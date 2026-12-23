-- Encrypt analyst case notes at rest (R13). Notes are free text that can carry customer
-- names, mobiles or account numbers, so they get the same AES-256-GCM (key-id prefixed,
-- tenant-id AAD) treatment as other PII columns.
--
-- Additive and non-destructive: nothing is dropped or rewritten here. Existing plaintext
-- rows stay readable until `prahari encrypt-case-notes` moves each one into `body_enc` and
-- clears `body` (idempotent, audited). Exactly one of the two columns is set per row.
-- Dropping `body` is a later migration, once every environment has been backfilled.

alter table prahari.case_notes add column body_enc bytea;
alter table prahari.case_notes alter column body drop not null;
alter table prahari.case_notes
  add constraint case_notes_body_exactly_one check ((body is null) <> (body_enc is null));

comment on column prahari.case_notes.body is
  'LEGACY plaintext note body; NULL once encrypted. New writes use body_enc only.';
comment on column prahari.case_notes.body_enc is
  'AES-256-GCM ciphertext (kid-prefixed, AAD = tenant_id) of the note body.';
