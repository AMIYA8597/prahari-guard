"""Shared FastAPI dependency providers for Phase B6 routers."""

from __future__ import annotations

from fastapi import Request

from prahari.adapters.db.repositories.payments_repo import PostgresPaymentsRepository
from prahari.adapters.models.ai_bridge import AiPayerModelBridge
from prahari.adapters.models.yaml_loader import load_baseline_payer_model, load_default_compiled_policy
from prahari.adapters.notify.notices import NoticeRenderer
from prahari.api.security import get_clock, get_db_engine, get_key_provider
from prahari.application.payments.admin_service import (
    CustomerControlsService,
    ModelRegistryService,
    PolicyAdminService,
)
from prahari.application.payments.scoring_service import (
    PaymentScoringService,
    ScoringConfigDeps,
)
from prahari.domain.authz import Principal
from prahari.domain.enums import ActorType
from prahari.domain.policy import CompiledPolicy
from prahari.domain.scoring import PayerRiskModel
from prahari.ports.feature_store import FeatureStore
from prahari.ports.notices import NoticeRendererPort
from prahari.ports.payments import PaymentsRepository
from prahari.settings import Settings
from prahari.workers.bootstrap import build_feature_store


def get_notice_renderer(request: Request) -> NoticeRendererPort:
    """Resolve the shared notice-template renderer (cached on app.state)."""
    renderer: NoticeRendererPort | None = getattr(request.app.state, "notice_renderer", None)
    if renderer is None:
        renderer = NoticeRenderer()
        request.app.state.notice_renderer = renderer
    return renderer


def get_default_policy(request: Request) -> CompiledPolicy:
    """Load and compile the default policy YAML once per app (cached on app.state)."""
    policy: CompiledPolicy | None = getattr(request.app.state, "default_policy", None)
    if policy is None:
        settings: Settings = request.app.state.settings
        _, policy = load_default_compiled_policy(settings.POLICY_DEFAULT_PATH)
        request.app.state.default_policy = policy
    return policy


def get_payments_repo(request: Request) -> PaymentsRepository:
    """Resolve PaymentsRepository from app.state or construct PostgresPaymentsRepository."""
    repo: PaymentsRepository | None = getattr(request.app.state, "payments_repo", None)
    if repo is None:
        repo = PostgresPaymentsRepository(
            get_db_engine(request),
            cursor_signing_key=get_key_provider(request).get_cursor_signing_key(),
        )
        request.app.state.payments_repo = repo
    return repo


def get_feature_store(request: Request) -> FeatureStore:
    """Resolve FeatureStore implementation per Settings.FEATURE_STORE_IMPL."""
    store: FeatureStore | None = getattr(request.app.state, "feature_store", None)
    if store is not None:
        return store
    settings: Settings = request.app.state.settings
    store = build_feature_store(
        settings,
        db_engine=get_db_engine(request),
        redis_client=getattr(request.app.state, "redis", None),
    )
    request.app.state.feature_store = store
    return store


def get_payer_model(request: Request) -> PayerRiskModel:
    """Resolve and cache configured PayerRiskModel (`yaml` baseline or optional `onnx` bridge)."""
    cached: PayerRiskModel | None = getattr(request.app.state, "payer_model", None)
    if cached is not None:
        return cached
    model = build_payer_model(request.app.state.settings)
    request.app.state.payer_model = model
    return model


def build_payer_model(settings: Settings) -> PayerRiskModel:
    """Build the configured payer model; in prod an ONNX load failure raises (fail closed)."""
    if settings.PAYER_MODEL_PROVIDER == "onnx":
        prod = settings.ENV == "prod"
        return AiPayerModelBridge(
            manifest_path=settings.AI_MANIFEST_PATH,
            require_approved=prod,
            strict=prod,
        )
    return load_baseline_payer_model()


def get_scoring_service(request: Request) -> PaymentScoringService:
    """Construct PaymentScoringService bound to request app dependencies."""
    settings: Settings = request.app.state.settings
    return PaymentScoringService(
        repo=get_payments_repo(request),
        feature_store=get_feature_store(request),
        settings=settings,
        clock=get_clock(request),
        model_deps=ScoringConfigDeps(
            payer_model=get_payer_model(request),
            default_policy=get_default_policy(request),
            key_provider=get_key_provider(request),
            notice_renderer=get_notice_renderer(request),
        ),
    )


def get_controls_service(request: Request) -> CustomerControlsService:
    """Construct CustomerControlsService."""
    return CustomerControlsService(
        repo=get_payments_repo(request),
        settings=request.app.state.settings,
        clock=get_clock(request),
        key_provider=get_key_provider(request),
        notice_renderer=get_notice_renderer(request),
    )


def get_policy_admin_service(request: Request) -> PolicyAdminService:
    """Construct PolicyAdminService."""
    return PolicyAdminService(
        repo=get_payments_repo(request),
        clock=get_clock(request),
    )


def get_model_registry_service(request: Request) -> ModelRegistryService:
    """Construct ModelRegistryService."""
    return ModelRegistryService(
        repo=get_payments_repo(request),
        clock=get_clock(request),
    )


def actor_from_principal(principal: Principal) -> tuple[ActorType, str]:
    """Map authenticated Principal into `(ActorType, actor_id)` for event & audit logs."""
    if principal.kind == "API_CLIENT":
        return ActorType.API_CLIENT, str(principal.api_client_id or principal.principal_id)
    return ActorType.USER, str(principal.user_id or principal.principal_id)
