"""Built-in outbox topic subscriber map and idempotent job handlers for Phase B7."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final
from uuid import UUID

import structlog

from prahari.adapters.notify.webhook import WebhookDispatch, WebhookSender
from prahari.application.cases.service import MuleMonitorService
from prahari.core.clock import Clock
from prahari.ports.cases import CasesRepository
from prahari.ports.consortium import ConsortiumRepository
from prahari.ports.feature_store import FeatureStore
from prahari.ports.holds import HoldsRepository
from prahari.ports.trace import TraceRepository
from prahari.ports.workers import JobRecord

_LOG = structlog.get_logger(__name__)

# S9.15 canonical outbox topics -> subscribed handler job kinds
TOPIC_SUBSCRIBERS: Final[dict[str, tuple[str, ...]]] = {
    "payment.decided": ("payment.decided.audit",),
    "payment.state_changed": ("payment.state_changed.audit",),
    "payment.released": ("payment.released.notify", "webhook.deliver"),
    "payment.declined": ("payment.declined.notify", "webhook.deliver"),
    "payment.expired": ("webhook.deliver",),
    "transaction.ingested": ("mule.features.update",),
    "mule.score_changed": ("mule.alert.evaluate",),
    "alert.raised": ("alert.case.link",),
    "hold.state_changed": ("hold.audit.sync",),
    "hold.notice_due": ("notice.deliver",),
    "hold.placed": ("webhook.deliver",),
    "hold.released": ("webhook.deliver",),
    "complaint.received": ("trace.run",),
    "trace.completed": ("webhook.deliver",),
    "consortium.signal": ("consortium.aggregate",),
    "policy.activated": ("policy.audit.sync",),
    "model.promoted": ("model.audit.sync",),
}


@dataclass(frozen=True, slots=True)
class WorkerDeps:
    """Dependencies injected into built-in job handlers."""

    clock: Clock
    feature_store: FeatureStore | None = None
    cases_repo: CasesRepository | None = None
    holds_repo: HoldsRepository | None = None
    trace_repo: TraceRepository | None = None
    consortium_repo: ConsortiumRepository | None = None
    webhook_sender: WebhookSender | None = None
    webhook_secrets: dict[UUID, tuple[str, str, bytes]] | None = None


JobHandlerFn = Callable[[JobRecord], Awaitable[None]]


def build_default_handlers(deps: WorkerDeps) -> dict[str, JobHandlerFn]:
    """Build deterministic idempotent handlers for Phase B7 topics."""

    async def _log_only(job: JobRecord) -> None:
        _LOG.info(
            "worker_job_processed",
            job_id=str(job.id),
            kind=job.kind,
            tenant_id=str(job.tenant_id) if job.tenant_id else None,
        )

    async def _mule_features_update(job: JobRecord) -> None:
        acct_raw = job.payload.get("account_id")
        if deps.feature_store is not None and job.tenant_id is not None and isinstance(acct_raw, str):
            acct_uuid = UUID(acct_raw)
            if deps.cases_repo is not None:
                monitor = MuleMonitorService(
                    feature_store=deps.feature_store,
                    cases_repo=deps.cases_repo,
                    clock=deps.clock,
                )
                await monitor.evaluate_account(tenant_id=job.tenant_id, account_id=acct_uuid)
            else:
                await deps.feature_store.compute_mule_features(
                    tenant_id=job.tenant_id,
                    account_id=acct_uuid,
                    now=deps.clock.now(),
                )
        await _log_only(job)

    async def _webhook_deliver(job: JobRecord) -> None:
        target_url = job.payload.get("target_url")
        if deps.webhook_sender is not None and isinstance(target_url, str) and target_url:
            secret_raw = job.payload.get("secret_hex", "")
            secret = bytes.fromhex(secret_raw) if isinstance(secret_raw, str) and secret_raw else b"k" * 32
            await deps.webhook_sender.send(
                WebhookDispatch(
                    event_id=job.id,
                    event_type=str(job.payload.get("topic", "payment.released")),
                    created_at=deps.clock.now(),
                    tenant_code=str(job.payload.get("tenant_code", "PRBA")),
                    data=dict(job.payload.get("data", job.payload)),
                    target_url=target_url,
                    secret=secret,
                )
            )
            return
        if deps.webhook_sender is not None and deps.webhook_secrets and job.tenant_id in deps.webhook_secrets:
            t_code, t_url, t_secret = deps.webhook_secrets[job.tenant_id]
            await deps.webhook_sender.send(
                WebhookDispatch(
                    event_id=job.id,
                    event_type=str(job.payload.get("topic", "payment.released")),
                    created_at=deps.clock.now(),
                    tenant_code=t_code,
                    data=dict(job.payload),
                    target_url=t_url,
                    secret=t_secret,
                )
            )
            return
        await _log_only(job)

    async def _notice_deliver(job: JobRecord) -> None:
        nid = job.payload.get("notice_id")
        if deps.holds_repo is not None and job.tenant_id is not None and isinstance(nid, str) and nid:
            await deps.holds_repo.mark_notice_delivered(
                tenant_id=job.tenant_id,
                notice_id=UUID(nid),
                at=deps.clock.now(),
            )
        await _log_only(job)

    async def _str_check_due(job: JobRecord) -> None:
        if deps.holds_repo is not None and job.tenant_id is not None:
            raw_hold = job.payload.get("hold_id")
            raw_case = job.payload.get("case_id")
            hold_uuid = UUID(raw_hold) if isinstance(raw_hold, str) and raw_hold else None
            case_uuid = UUID(raw_case) if isinstance(raw_case, str) and raw_case else None
            await deps.holds_repo.check_str_compliance(
                tenant_id=job.tenant_id,
                hold_id=hold_uuid,
                case_id=case_uuid,
                at=deps.clock.now(),
            )
        await _log_only(job)

    async def _trace_run(job: JobRecord) -> None:
        tid_raw = job.payload.get("trace_id")
        if deps.trace_repo is not None and isinstance(tid_raw, str) and tid_raw:
            await deps.trace_repo.execute_trace(trace_id=UUID(tid_raw), now=deps.clock.now())
        await _log_only(job)

    async def _consortium_aggregate(job: JobRecord) -> None:
        if deps.consortium_repo is not None:
            await deps.consortium_repo.recompute_clusters(now=deps.clock.now())
        await _log_only(job)

    handlers: dict[str, JobHandlerFn] = {
        "payment.decided.audit": _log_only,
        "payment.state_changed.audit": _log_only,
        "payment.released.notify": _log_only,
        "payment.declined.notify": _log_only,
        "mule.features.update": _mule_features_update,
        "webhook.deliver": _webhook_deliver,
        "mule.alert.evaluate": _log_only,
        "alert.case.link": _log_only,
        "hold.audit.sync": _log_only,
        "notice.deliver": _notice_deliver,
        "str.check_due": _str_check_due,
        "trace.run": _trace_run,
        "consortium.aggregate": _consortium_aggregate,
        "policy.audit.sync": _log_only,
        "model.audit.sync": _log_only,
    }
    return handlers
