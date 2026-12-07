"""Worker runtime facade and CLI/container entrypoint (`python -m prahari.workers.runner`)."""

from __future__ import annotations

import asyncio
import contextlib

from prahari.workers.bootstrap import run_standalone_worker
from prahari.workers.runtime import WorkerRuntime, compute_backoff_seconds

__all__ = ["WorkerRuntime", "compute_backoff_seconds", "main", "run_standalone_worker"]


def main() -> None:
    """CLI/container module entrypoint (`python -m prahari.workers.runner`)."""
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run_standalone_worker())


if __name__ == "__main__":
    main()
