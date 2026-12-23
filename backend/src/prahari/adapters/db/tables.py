"""SQLAlchemy Core table definitions mirroring schema `prahari`."""

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    SmallInteger,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, CIDR, JSONB, UUID

metadata = MetaData(schema="prahari")

# ============ 2. identity ============

tenants = Table(
    "tenants",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("code", Text, nullable=False, unique=True),
    Column("name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("bank_code", Text, nullable=True, unique=True),
    Column("demo_mode", Boolean, nullable=False),
    Column("clock_offset_seconds", BigInteger, nullable=False),
    Column("nodal_officer", JSONB, nullable=False),
    Column("settings", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

memberships = Table(
    "memberships",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("user_id", UUID(as_uuid=True), primary_key=True),
    Column("role", Text, primary_key=True),
    Column("display_name", Text, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

api_clients = Table(
    "api_clients",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("name", Text, nullable=False),
    Column("key_prefix", Text, nullable=False, unique=True),
    Column("key_hash", LargeBinary, nullable=False),
    Column("signing_secret_enc", LargeBinary, nullable=False),
    Column("scopes", ARRAY(Text), nullable=False),
    Column("allowed_ips", ARRAY(CIDR), nullable=True),
    Column("status", Text, nullable=False),
    Column("last_used_at", DateTime(timezone=True), nullable=True),
    Column("created_by", UUID(as_uuid=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
)

request_nonces = Table(
    "request_nonces",
    metadata,
    Column("api_client_id", UUID(as_uuid=True), primary_key=True),
    Column("nonce", Text, primary_key=True),
    Column("seen_at", DateTime(timezone=True), nullable=False),
)

revoked_tokens = Table(
    "revoked_tokens",
    metadata,
    Column("token_id", Text, primary_key=True),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True), nullable=False),
)

revoked_user_sessions = Table(
    "revoked_user_sessions",
    metadata,
    Column("user_id", UUID(as_uuid=True), primary_key=True),
    Column("revoked_before", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

tenant_counters = Table(
    "tenant_counters",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("name", Text, primary_key=True),
    Column("value", BigInteger, nullable=False),
)

app_config = Table(
    "app_config",
    metadata,
    Column("key", Text, primary_key=True),
    Column("value", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

# ============ 3. customers & accounts ============

customers = Table(
    "customers",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("external_ref", Text, nullable=False),
    Column("customer_type", Text, nullable=False),
    Column("full_name_enc", LargeBinary, nullable=False),
    Column("mobile_enc", LargeBinary, nullable=True),
    Column("mobile_bidx", LargeBinary, nullable=True),
    Column("email_enc", LargeBinary, nullable=True),
    Column("birth_year", SmallInteger, nullable=True),
    Column("is_person_with_disability", Boolean, nullable=False),
    Column("preferred_language", Text, nullable=False),
    Column("kyc_risk_category", Text, nullable=False),
    Column("kill_switch_on", Boolean, nullable=False),
    Column("kill_switch_changed_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

trusted_contacts = Table(
    "trusted_contacts",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("customer_id", UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False),
    Column("contact_name_enc", LargeBinary, nullable=False),
    Column("contact_mobile_enc", LargeBinary, nullable=False),
    Column("contact_mobile_bidx", LargeBinary, nullable=False),
    Column("set_at", DateTime(timezone=True), nullable=False),
    Column("effective_from", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True), nullable=True),
)

accounts = Table(
    "accounts",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("customer_id", UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False),
    Column("account_number_enc", LargeBinary, nullable=False),
    Column("account_bidx", LargeBinary, nullable=False),
    Column("ifsc", Text, nullable=False),
    Column("account_type", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("opened_at", DateTime(timezone=True), nullable=False),
    Column("closed_at", DateTime(timezone=True), nullable=True),
    Column("declared_profile", JSONB, nullable=False),
    Column("balance_paise", BigInteger, nullable=False),
    Column("balance_as_of", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

account_vpas = Table(
    "account_vpas",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("vpa_bidx", LargeBinary, primary_key=True),
    Column("account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False),
    Column("net_id", LargeBinary, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

liquidity_events = Table(
    "liquidity_events",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("customer_id", UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False),
    Column("account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=True),
    Column("kind", Text, nullable=False),
    Column("amount_paise", BigInteger, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

payee_edges = Table(
    "payee_edges",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("payer_account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), primary_key=True),
    Column("payee_bidx", LargeBinary, primary_key=True),
    Column("first_seen_at", DateTime(timezone=True), nullable=False),
    Column("last_paid_at", DateTime(timezone=True), nullable=True),
    Column("payment_count", Integer, nullable=False),
    Column("total_paise", BigInteger, nullable=False),
    Column("whitelisted_at", DateTime(timezone=True), nullable=True),
    Column("whitelist_effective_at", DateTime(timezone=True), nullable=True),
)

# ============ 4. transactions ============

transactions = Table(
    "transactions",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), nullable=False),
    Column("occurred_at", DateTime(timezone=True), primary_key=True),
    Column("txn_ref", Text, nullable=False),
    Column("rrn", Text, nullable=True),
    Column("rail", Text, nullable=False),
    Column("direction", Text, nullable=False),
    Column("account_id", UUID(as_uuid=True), nullable=False),
    Column("counterparty_kind", Text, nullable=True),
    Column("counterparty_bidx", LargeBinary, nullable=True),
    Column("counterparty_net_id", LargeBinary, nullable=True),
    Column("counterparty_bank_code", Text, nullable=True),
    Column("amount_paise", BigInteger, nullable=False),
    Column("balance_after_paise", BigInteger, nullable=True),
    Column("channel", Text, nullable=True),
    Column("device_bidx", LargeBinary, nullable=True),
    Column("device_net_id", LargeBinary, nullable=True),
    Column("status", Text, nullable=False),
    Column("decision_id", UUID(as_uuid=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

transaction_refs = Table(
    "transaction_refs",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("txn_ref", Text, primary_key=True),
    Column("txn_id", UUID(as_uuid=True), nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("payload_hash", LargeBinary, nullable=False),
)

# ============ 5. decisions, policies, models ============

payment_decisions = Table(
    "payment_decisions",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), nullable=False),
    Column("created_at", DateTime(timezone=True), primary_key=True),
    Column("txn_ref", Text, nullable=False),
    Column("payer_account_id", UUID(as_uuid=True), nullable=False),
    Column("payer_customer_id", UUID(as_uuid=True), nullable=False),
    Column("payee_bidx", LargeBinary, nullable=False),
    Column("payee_net_id", LargeBinary, nullable=True),
    Column("amount_paise", BigInteger, nullable=False),
    Column("rail", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("obligations", ARRAY(Text), nullable=False),
    Column("delay_seconds", Integer, nullable=True),
    Column("reason_codes", ARRAY(Text), nullable=False),
    Column("payer_score", Numeric(5, 4), nullable=False),
    Column("payee_score", Numeric(5, 4), nullable=True),
    Column("payer_model", Text, nullable=False),
    Column("payee_model", Text, nullable=True),
    Column("policy_version", Text, nullable=False),
    Column("policy_hash", Text, nullable=False),
    Column("feature_schema_version", Text, nullable=False),
    Column("feature_snapshot", JSONB, nullable=False),
    Column("degraded", Boolean, nullable=False),
    Column("server_latency_ms", Numeric(8, 2), nullable=False),
    Column("state", Text, nullable=False),
    Column("state_changed_at", DateTime(timezone=True), nullable=False),
    Column("release_at", DateTime(timezone=True), nullable=True),
    Column("confirm_expires_at", DateTime(timezone=True), nullable=True),
    Column("next_deadline_at", DateTime(timezone=True), nullable=True),
    Column("version", Integer, nullable=False),
)

payment_decision_refs = Table(
    "payment_decision_refs",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("txn_ref", Text, primary_key=True),
    Column("decision_id", UUID(as_uuid=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("request_hash", LargeBinary, nullable=False),
    Column("response_body", JSONB, nullable=False),
)

payment_events = Table(
    "payment_events",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("decision_id", UUID(as_uuid=True), nullable=False),
    Column("from_state", Text, nullable=True),
    Column("to_state", Text, nullable=False),
    Column("event", Text, nullable=False),
    Column("actor_type", Text, nullable=False),
    Column("actor_id", Text, nullable=False),
    Column("effective_at", DateTime(timezone=True), nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("details", JSONB, nullable=False),
)

policies = Table(
    "policies",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("version", Text, primary_key=True),
    Column("content", JSONB, nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("simulation", JSONB, nullable=True),
    Column("created_by", UUID(as_uuid=True), nullable=False),
    Column("approved_by", UUID(as_uuid=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("activated_at", DateTime(timezone=True), nullable=True),
)

models = Table(
    "models",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("name", Text, nullable=False),
    Column("version", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("format", Text, nullable=False),
    Column("artifact_uri", Text, nullable=True),
    Column("artifact_sha256", Text, nullable=True),
    Column("feature_schema_version", Text, nullable=False),
    Column("metrics", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("promoted_at", DateTime(timezone=True), nullable=True),
)

shadow_scores = Table(
    "shadow_scores",
    metadata,
    Column("decision_id", UUID(as_uuid=True), primary_key=True),
    Column("model_id", UUID(as_uuid=True), ForeignKey("models.id"), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), nullable=False),
    Column("score", Numeric(5, 4), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

# ============ 6. risk feeds, consortium, mule ============

mobile_risk = Table(
    "mobile_risk",
    metadata,
    Column("net_id", LargeBinary, primary_key=True),
    Column("level", Text, nullable=False),
    Column("source", Text, nullable=False),
    Column("listed_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=True),
)

revoked_mobiles = Table(
    "revoked_mobiles",
    metadata,
    Column("net_id", LargeBinary, primary_key=True),
    Column("revoked_at", DateTime(timezone=True), nullable=False),
)

consortium_identifiers = Table(
    "consortium_identifiers",
    metadata,
    Column("net_id", LargeBinary, primary_key=True),
    Column("key_id", Text, nullable=False),
    Column("id_type", Text, nullable=False),
    Column("risk_level", Text, nullable=False),
    Column("score", Numeric(5, 4), nullable=False),
    Column("reporting_banks", Integer, nullable=False),
    Column("first_reported_at", DateTime(timezone=True), nullable=False),
    Column("last_signal_at", DateTime(timezone=True), nullable=False),
    Column("cluster_id", UUID(as_uuid=True), nullable=True),
)

consortium_signals = Table(
    "consortium_signals",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("reporting_tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("net_id", LargeBinary, nullable=False),
    Column("id_type", Text, nullable=False),
    Column("signal", Text, nullable=False),
    Column("score", Numeric(5, 4), nullable=True),
    Column("evidence_ref", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

consortium_links = Table(
    "consortium_links",
    metadata,
    Column("net_id_a", LargeBinary, primary_key=True),
    Column("net_id_b", LargeBinary, primary_key=True),
    Column("link_type", Text, primary_key=True),
    Column("weight", Numeric, nullable=False),
    Column("first_seen", DateTime(timezone=True), nullable=False),
    Column("last_seen", DateTime(timezone=True), nullable=False),
)

consortium_clusters = Table(
    "consortium_clusters",
    metadata,
    Column("cluster_id", UUID(as_uuid=True), primary_key=True),
    Column("size", Integer, nullable=False),
    Column("confirmed_count", Integer, nullable=False),
    Column("risk_level", Text, nullable=False),
    Column("computed_at", DateTime(timezone=True), nullable=False),
)

mule_features = Table(
    "mule_features",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), primary_key=True),
    Column("as_of", DateTime(timezone=True), nullable=False),
    Column("account_age_days", Integer, nullable=False),
    Column("credits_24h_count", Integer, nullable=False),
    Column("credits_24h_paise", BigInteger, nullable=False),
    Column("distinct_payers_24h", Integer, nullable=False),
    Column("distinct_payer_banks_24h", Integer, nullable=False),
    Column("pass_through_ratio_1h", Numeric(6, 4), nullable=True),
    Column("median_dwell_minutes", Numeric(10, 2), nullable=True),
    Column("credits_30d_paise", BigInteger, nullable=False),
    Column("declared_ratio_30d", Numeric(10, 4), nullable=True),
    Column("dormant_reactivated", Boolean, nullable=False),
    Column("new_device_before_burst", Boolean, nullable=False),
)

mule_scores = Table(
    "mule_scores",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), primary_key=True),
    Column("score", Numeric(5, 4), nullable=False),
    Column("model", Text, nullable=False),
    Column("top_reasons", ARRAY(Text), nullable=False),
    Column("computed_at", DateTime(timezone=True), nullable=False),
)

# ============ 7. alerts & cases ============

alerts = Table(
    "alerts",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("severity", Text, nullable=False),
    Column("subject_account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=True),
    Column("decision_id", UUID(as_uuid=True), nullable=True),
    Column("score", Numeric(5, 4), nullable=True),
    Column("reason_codes", ARRAY(Text), nullable=False),
    Column("dedupe_key", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("case_id", UUID(as_uuid=True), ForeignKey("cases.id"), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

cases = Table(
    "cases",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("case_number", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("priority", SmallInteger, nullable=False),
    Column("assignee_user_id", UUID(as_uuid=True), nullable=True),
    Column("subject_account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=True),
    Column("opened_at", DateTime(timezone=True), nullable=False),
    Column("sla_due_at", DateTime(timezone=True), nullable=False),
    Column("closed_at", DateTime(timezone=True), nullable=True),
    Column("closure_reason", Text, nullable=True),
    Column("version", Integer, nullable=False),
)

case_notes = Table(
    "case_notes",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("case_id", UUID(as_uuid=True), ForeignKey("cases.id"), nullable=False),
    Column("author_user_id", UUID(as_uuid=True), nullable=False),
    # Legacy plaintext; NULL once `prahari encrypt-case-notes` has run. New writes use body_enc.
    Column("body", Text, nullable=True),
    Column("body_enc", LargeBinary, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

case_events = Table(
    "case_events",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("case_id", UUID(as_uuid=True), ForeignKey("cases.id"), nullable=False),
    Column("event", Text, nullable=False),
    Column("actor_type", Text, nullable=False),
    Column("actor_id", Text, nullable=False),
    Column("at", DateTime(timezone=True), nullable=False),
    Column("details", JSONB, nullable=False),
)

# ============ 8. SOP holds ============

holds = Table(
    "holds",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("case_id", UUID(as_uuid=True), ForeignKey("cases.id"), nullable=True),
    Column("account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False),
    Column("scope", Text, nullable=False),
    Column("amount_paise", BigInteger, nullable=True),
    Column("basis", Text, nullable=False),
    Column("linked_txn_refs", ARRAY(Text), nullable=False),
    Column("reason_codes", ARRAY(Text), nullable=False),
    Column("justification", Text, nullable=True),
    Column("state", Text, nullable=False),
    Column("sop_version", Text, nullable=False),
    Column("proposed_by", Text, nullable=False),
    Column("proposed_at", DateTime(timezone=True), nullable=False),
    Column("approved_by", UUID(as_uuid=True), nullable=True),
    Column("approved_at", DateTime(timezone=True), nullable=True),
    Column("second_approved_by", UUID(as_uuid=True), nullable=True),
    Column("second_approved_at", DateTime(timezone=True), nullable=True),
    Column("placed_at", DateTime(timezone=True), nullable=True),
    Column("notify_due_at", DateTime(timezone=True), nullable=True),
    Column("notified_at", DateTime(timezone=True), nullable=True),
    Column("explanation_due_at", DateTime(timezone=True), nullable=True),
    Column("explanation_received_at", DateTime(timezone=True), nullable=True),
    Column("decision_due_at", DateTime(timezone=True), nullable=True),
    Column("decided_at", DateTime(timezone=True), nullable=True),
    Column("decision", Text, nullable=True),
    Column("decided_by", UUID(as_uuid=True), nullable=True),
    Column("decision_reason", Text, nullable=True),
    Column("decision_notify_due_at", DateTime(timezone=True), nullable=True),
    Column("decision_notified_at", DateTime(timezone=True), nullable=True),
    Column("reference_date", DateTime(timezone=True), nullable=True),
    Column("ncrp_reported_at", DateTime(timezone=True), nullable=True),
    Column("ncrp_ack_ref", Text, nullable=True),
    Column("auto_release_at", DateTime(timezone=True), nullable=True),
    Column("max_expiry_at", DateTime(timezone=True), nullable=True),
    Column("released_at", DateTime(timezone=True), nullable=True),
    Column("release_reason", Text, nullable=True),
    Column("lea_instruction_id", UUID(as_uuid=True), nullable=True),
    Column("next_deadline_at", DateTime(timezone=True), nullable=True),
    Column("next_deadline_kind", Text, nullable=True),
    Column("retention_until", Date, nullable=True),
    Column("version", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

hold_events = Table(
    "hold_events",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("hold_id", UUID(as_uuid=True), ForeignKey("holds.id"), nullable=False),
    Column("from_state", Text, nullable=True),
    Column("to_state", Text, nullable=False),
    Column("event", Text, nullable=False),
    Column("actor_type", Text, nullable=False),
    Column("actor_id", Text, nullable=False),
    Column("effective_at", DateTime(timezone=True), nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    Column("details", JSONB, nullable=False),
)

hold_explanations = Table(
    "hold_explanations",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("hold_id", UUID(as_uuid=True), ForeignKey("holds.id"), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("channel", Text, nullable=False),
    Column("text_enc", LargeBinary, nullable=False),
    Column("document_refs", ARRAY(Text), nullable=False),
    Column("late", Boolean, nullable=False),
)

lea_instructions = Table(
    "lea_instructions",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("hold_id", UUID(as_uuid=True), ForeignKey("holds.id"), nullable=True),
    Column("account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False),
    Column("authority", Text, nullable=False),
    Column("reference_no", Text, nullable=False),
    Column("instruction", Text, nullable=False),
    Column("valid_until", DateTime(timezone=True), nullable=True),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("document_ref", Text, nullable=True),
)

notices = Table(
    "notices",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("customer_id", UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False),
    Column("hold_id", UUID(as_uuid=True), ForeignKey("holds.id"), nullable=True),
    Column("decision_id", UUID(as_uuid=True), nullable=True),
    Column("template_id", Text, nullable=False),
    Column("template_version", Text, nullable=False),
    Column("template_sha256", Text, nullable=False),
    Column("language", Text, nullable=False),
    Column("channel", Text, nullable=False),
    Column("rendered_body_enc", LargeBinary, nullable=False),
    Column("due_at", DateTime(timezone=True), nullable=False),
    Column("sent_at", DateTime(timezone=True), nullable=True),
    Column("delivery_status", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

sop_breaches = Table(
    "sop_breaches",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("hold_id", UUID(as_uuid=True), ForeignKey("holds.id"), nullable=True),
    Column("kind", Text, nullable=False),
    Column("due_at", DateTime(timezone=True), nullable=False),
    Column("detected_at", DateTime(timezone=True), nullable=False),
    Column("lag_seconds", BigInteger, nullable=False),
    Column("details", JSONB, nullable=False),
    Column("resolved_at", DateTime(timezone=True), nullable=True),
)

# ============ 9. complaints & traces ============

complaints = Table(
    "complaints",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("complaint_ref", Text, nullable=False),
    Column("customer_id", UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False),
    Column("reported_at", DateTime(timezone=True), nullable=False),
    Column("total_amount_paise", BigInteger, nullable=False),
    Column("txn_rrns", ARRAY(Text), nullable=False),
    Column("narrative_enc", LargeBinary, nullable=True),
    Column("status", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

traces = Table(
    "traces",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("complaint_id", UUID(as_uuid=True), ForeignKey("complaints.id"), nullable=False),
    Column("requested_by_tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("strategy", Text, nullable=False),
    Column("params", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=True),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("truncated", Boolean, nullable=False),
    Column("total_seed_paise", BigInteger, nullable=True),
    Column("total_recoverable_paise", BigInteger, nullable=True),
    Column("total_exited_paise", BigInteger, nullable=True),
    Column("total_untraceable_paise", BigInteger, nullable=True),
    Column("summary", JSONB, nullable=True),
)

trace_recommendations = Table(
    "trace_recommendations",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("trace_id", UUID(as_uuid=True), ForeignKey("traces.id"), nullable=False),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("account_id", UUID(as_uuid=True), ForeignKey("accounts.id"), nullable=False),
    Column("hop", Integer, nullable=False),
    Column("tainted_paise", BigInteger, nullable=False),
    Column("recoverable_paise", BigInteger, nullable=False),
    Column("first_arrival_at", DateTime(timezone=True), nullable=False),
    Column("rank", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("hold_id", UUID(as_uuid=True), ForeignKey("holds.id"), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

# ============ 10. investigator & reporting ============

ai_drafts = Table(
    "ai_drafts",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("case_id", UUID(as_uuid=True), ForeignKey("cases.id"), nullable=False),
    Column("kind", Text, nullable=False),
    Column("language", Text, nullable=False),
    Column("content", JSONB, nullable=False),
    Column("model", Text, nullable=False),
    Column("prompt_version", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("created_by", Text, nullable=False),
    Column("reviewed_by", UUID(as_uuid=True), nullable=True),
    Column("reviewed_at", DateTime(timezone=True), nullable=True),
    Column("review_comment", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

str_reports = Table(
    "str_reports",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("case_id", UUID(as_uuid=True), ForeignKey("cases.id"), nullable=False),
    Column("status", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("created_by", UUID(as_uuid=True), nullable=False),
    Column("approved_by", UUID(as_uuid=True), nullable=True),
    Column("filed_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

ncrp_reports = Table(
    "ncrp_reports",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("hold_id", UUID(as_uuid=True), ForeignKey("holds.id"), nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("submitted_at", DateTime(timezone=True), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

# ============ 11. system tables ============

jobs = Table(
    "jobs",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), nullable=True),
    Column("kind", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("status", Text, nullable=False),
    Column("priority", SmallInteger, nullable=False),
    Column("run_at", DateTime(timezone=True), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("max_attempts", Integer, nullable=False),
    Column("locked_by", Text, nullable=True),
    Column("locked_until", DateTime(timezone=True), nullable=True),
    Column("last_error", Text, nullable=True),
    Column("dedupe_key", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=True),
)

outbox = Table(
    "outbox",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), nullable=True),
    Column("topic", Text, nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=True),
    Column("attempts", Integer, nullable=False),
)

idempotency_keys = Table(
    "idempotency_keys",
    metadata,
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), primary_key=True),
    Column("principal_id", Text, primary_key=True),
    Column("key", Text, primary_key=True),
    Column("method", Text, nullable=False),
    Column("path", Text, nullable=False),
    Column("request_hash", LargeBinary, nullable=False),
    Column("status", Text, nullable=False),
    Column("response_status", Integer, nullable=True),
    Column("response_body", JSONB, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("id", BigInteger, primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), nullable=True),
    Column("seq", BigInteger, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("actor_type", Text, nullable=False),
    Column("actor_id", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("entity_type", Text, nullable=False),
    Column("entity_id", Text, nullable=False),
    Column("request_id", Text, nullable=True),
    Column("payload", JSONB, nullable=False),
    Column("prev_hash", LargeBinary, nullable=False),
    Column("hash", LargeBinary, nullable=False),
)

evidence_files = Table(
    "evidence_files",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tenant_id", UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False),
    Column("case_id", UUID(as_uuid=True), ForeignKey("cases.id"), nullable=False),
    Column("original_filename", Text, nullable=False),
    Column("sanitized_filename", Text, nullable=False),
    Column("declared_content_type", Text, nullable=False),
    Column("detected_mime_type", Text, nullable=False),
    Column("size_bytes", BigInteger, nullable=False),
    Column("sha256_hex", Text, nullable=False),
    Column("storage_key", Text, nullable=False, unique=True),
    Column("quarantine_status", Text, nullable=False),
    Column("scan_engine", Text, nullable=True),
    Column("scan_verdict", Text, nullable=True),
    Column("rejection_reason", Text, nullable=True),
    Column("uploaded_by", Text, nullable=False),
    Column("uploaded_at", DateTime(timezone=True), nullable=False),
    Column("scanned_at", DateTime(timezone=True), nullable=True),
    Column("reviewed_by", Text, nullable=True),
    Column("reviewed_at", DateTime(timezone=True), nullable=True),
)
