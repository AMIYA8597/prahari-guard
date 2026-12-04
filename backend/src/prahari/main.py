"""FastAPI application factory."""

from fastapi import FastAPI

from prahari import __version__


def create_app() -> FastAPI:
    """Create and configure the PRAHARI FastAPI application."""
    app = FastAPI(
        title="PRAHARI",
        version=__version__,
        description=(
            "Real-time APP scam interception, mule detection, golden-hour trace, and RBI SOP debit-hold API."
        ),
    )

    @app.get("/health/live", tags=["health"])
    async def health_live() -> dict[str, str]:
        return {"status": "ok"}

    return app
