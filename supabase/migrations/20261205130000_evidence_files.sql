-- 16. Part 4 Milestone 4: Quarantined case evidence storage metadata with strict tenant RLS

create table prahari.evidence_files (
  id                    uuid primary key,
  tenant_id             uuid not null references prahari.tenants(id),
  case_id               uuid not null references prahari.cases(id),
  original_filename     text not null check (length(original_filename) between 1 and 128),
  sanitized_filename    text not null check (length(sanitized_filename) between 1 and 128),
  declared_content_type text not null,
  detected_mime_type    text not null check (detected_mime_type in ('application/pdf','image/png','image/jpeg','text/plain')),
  size_bytes            bigint not null check (size_bytes between 1 and 10485760),
  sha256_hex            text not null check (length(sha256_hex) = 64),
  storage_key           text not null unique,
  quarantine_status     text not null check (quarantine_status in ('UPLOADED','QUARANTINED','SCANNING','APPROVED','REJECTED')),
  scan_engine           text null,
  scan_verdict          text null,
  rejection_reason      text null,
  uploaded_by           text not null,
  uploaded_at           timestamptz not null,
  scanned_at            timestamptz null,
  reviewed_by           text null,
  reviewed_at           timestamptz null
);

create index on prahari.evidence_files (tenant_id, case_id, uploaded_at desc);

alter table prahari.evidence_files enable row level security;
alter table prahari.evidence_files force row level security;

create policy tenant_isolation on prahari.evidence_files
  for all to prahari_api, prahari_worker
  using (tenant_id = prahari.current_tenant())
  with check (tenant_id = prahari.current_tenant());

grant select, insert, update on prahari.evidence_files to prahari_api, prahari_worker;
grant select on prahari.evidence_files to prahari_readonly;
