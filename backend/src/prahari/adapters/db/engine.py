"""Async SQLAlchemy Core engine factory for Supabase Postgres / asyncpg."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from prahari.settings import Settings


def create_db_engine(
    settings: Settings,
    *,
    worker: bool = False,
    application_name: str | None = None,
) -> AsyncEngine:
    """Create a configured SQLAlchemy asyncpg engine for API or worker roles."""
    url = (
        settings.WORKER_DATABASE_URL.get_secret_value()
        if worker
        else settings.DATABASE_URL.get_secret_value()
    )
    app_name = application_name or ("prahari-worker" if worker else "prahari-api")
    connect_args: dict[str, object] = {
        "statement_cache_size": settings.DB_STATEMENT_CACHE_SIZE,
        "server_settings": {"application_name": app_name},
    }
    return create_async_engine(
        url,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
