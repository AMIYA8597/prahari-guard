"""Shared FastAPI dependency providers for Phase B6 routers."""

from __future__ import annotations

from fastapi import Request

from prahari.adapters.db.repositories.payments_repo import PostgresPaymentsRepository
from prahari.adapters.features import (
    InMemoryFeatureStore,
    PostgresFeatureStore,
    RedisFeatureStore,
    ResilientFeatureStore,
)
from prahari.api.security import get_clock, get_db_engine
from prahari.application.payments.admin_service import (
    CustomerControlsService,
    ModelRegistryService,
    PolicyAdminService,
)
from prahari.application.payments.scoring_service import PaymentScoringService
from prahari.domain.authz import Principal
from prahari.domain.enums import ActorType
from prahari.ports.feature_store import FeatureStore
from prahari.ports.payments import PaymentsRepository
from prahari.settings import Settings


def get_payments_repo(request: Request) -> PaymentsRepository:
    """Resolve PaymentsRepository from app.state or construct PostgresPaymentsRepository."""
    repo: PaymentsRepository | None = getattr(request.app.state, "payments_repo", None)
    if repo is None:
        settings: Settings = request.app.state.settings
        repo = PostgresPaymentsRepository(
            get_db_engine(request),
            cursor_signing_key=settings.cursor_signing_key_bytes,
        )
        request.app.state.payments_repo = repo
    return repo


def get_feature_store(request: Request) -> FeatureStore:
    """Resolve FeatureStore implementation per Settings.FEATURE_STORE_IMPL."""
    store: FeatureStore | None = getattr(request.app.state, "feature_store", None)
    if store is not None:
        return store
    settings: Settings = request.app.state.settings
    impl = settings.FEATURE_STORE_IMPL
    if impl == "memory":
        store = InMemoryFeatureStore()
    elif impl == "postgres":
        store = PostgresFeatureStore(get_db_engine(request))
    elif impl == "redis":
        redis_client = getattr(request.app.state, "redis", None)
        store = InMemoryFeatureStore() if redis_client is None else RedisFeatureStore(redis_client)
    else:
        pg = PostgresFeatureStore(get_db_engine(request))
        redis_client = getattr(request.app.state, "redis", None)
        if redis_client is not None:
            store = ResilientFeatureStore(
                primary=RedisFeatureStore(redis_client),
                fallback=pg,
                timeout_ms=settings.FEATURE_STORE_TIMEOUT_MS,
            )
        else:
            store = pg
    request.app.state.feature_store = store
    return store


def get_scoring_service(request: Request) -> PaymentScoringService:
    """Construct PaymentScoringService bound to request app dependencies."""
    settings: Settings = request.app.state.settings
    return PaymentScoringService(
        repo=get_payments_repo(request),
        feature_store=get_feature_store(request),
        settings=settings,
        clock=get_clock(request),
    )


def get_controls_service(request: Request) -> CustomerControlsService:
    """Construct CustomerControlsService."""
    return CustomerControlsService(
        repo=get_payments_repo(request),
        settings=request.app.state.settings,
        clock=get_clock(request),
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
