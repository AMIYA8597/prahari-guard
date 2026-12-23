"""Built-in outbox topic subscriber map and idempotent job handlers for Phase B7."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from uuid import UUID

import structlog

from prahari.adapters.models.yaml_loader import load_baseline_mule_model
from prahari.adapters.notify.webhook import WebhookDispatch, WebhookSender
from prahari.application.cases.service import MuleMonitorService
from prahari.core.clock import Clock
from prahari.core.metrics import WEBHOOK_DELIVERIES_TOTAL
from prahari.ports.cases import CasesRepository
from prahari.ports.consortium import ConsortiumRepository
from prahari.ports.feature_store import FeatureStore
from prahari.ports.holds import HoldsRepository
from prahari.ports.trace import TraceRepository
from prahari.ports.workers import JobRecord

_LOG = structlog.get_logger(__name__)

# S9.15 canonical outbox topics -> subscribed handler job kinds.
#
# Only kinds with a real asynchronous side effect are subscribed (R2). Topics with an
# empty tuple are still published (the relay marks them sent) but need no job:
# * audit rows are written in the same transaction as the state change (R20), so a
#   separate "*.audit.sync" job would have nothing to do;
# * mule alerts are linked to their case when they are raised (``alerts.status=LINKED``);
# * customer-facing payment outcomes reach the bank through ``webhook.deliver``.
TOPIC_SUBSCRIBERS: Final[dict[str, tuple[str, ...]]] = {
    "payment.decided": (),
    "payment.state_changed": (),
    "payment.released": ("webhook.deliver",),
    "payment.declined": ("webhook.deliver",),
    "payment.expired": ("webhook.deliver",),
    "transaction.ingested": ("mule.features.update",),
    "mule.score_changed": (),
    "alert.raised": (),
    "hold.state_changed": (),
    "hold.notice_due": ("notice.deliver",),
    "customer.notice_due": ("notice.deliver",),
    "hold.placed": ("webhook.deliver",),
    "hold.released": ("webhook.deliver",),
    "complaint.received": ("trace.run",),
    "trace.completed": ("webhook.deliver",),
    "consortium.signal": ("consortium.aggregate",),
    "policy.activated": (),
    "model.promoted": (),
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


def _make_consortium_aggregate(deps: WorkerDeps, log_only: JobHandlerFn) -> JobHandlerFn:
    # Start time of the last cluster recompute in this worker. A recompute is a full pass
    # over all signals and links, so one that *started* after this job was created (which
    # is after its outbox event committed) already includes the job's signal; running
    # another would only repeat the same work once per signal (P2 item 20).
    last_recompute_started: list[datetime] = []

    async def _consortium_aggregate(job: JobRecord) -> None:
        if deps.consortium_repo is None:
            await log_only(job)
            return
        if last_recompute_started and last_recompute_started[0] > job.created_at:
            _LOG.info("consortium_recompute_coalesced", job_id=str(job.id))
            return
        started = deps.clock.now()
        await deps.consortium_repo.recompute_clusters(now=started)
        last_recompute_started[:] = [started]
        await log_only(job)

    return _consortium_aggregate


def _require_id(job: JobRecord, field: str) -> UUID:
    """Read a required UUID from the payload; a malformed job fails (ends DEAD), never succeeds."""
    raw = job.payload.get(field)
    if not isinstance(raw, str) or not raw:
        msg = f"job {job.kind} is missing {field}"
        raise ValueError(msg)
    return UUID(raw)


def build_default_handlers(deps: WorkerDeps) -> dict[str, JobHandlerFn]:
    """Build deterministic idempotent handlers for Phase B7 topics."""
    mule_model = load_baseline_mule_model()

    async def _log_only(job: JobRecord) -> None:
        _LOG.info(
            "worker_job_processed",
            job_id=str(job.id),
            kind=job.kind,
            tenant_id=str(job.tenant_id) if job.tenant_id else None,
        )

    async def _mule_features_update(job: JobRecord) -> None:
        acct_raw = str(_require_id(job, "account_id"))
        if deps.feature_store is not None and job.tenant_id is not None and isinstance(acct_raw, str):
            acct_uuid = UUID(acct_raw)
            if deps.cases_repo is not None:
                monitor = MuleMonitorService(
                    feature_store=deps.feature_store,
                    cases_repo=deps.cases_repo,
                    clock=deps.clock,
                    mule_model=mule_model,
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
        # Destination and signing secret come only from server-side configuration
        # (WEBHOOK_ENDPOINTS_JSON), never from the job payload: a payload-supplied URL
        # or secret would let any outbox writer redirect or forge bank webhooks.
        endpoint = (deps.webhook_secrets or {}).get(job.tenant_id) if job.tenant_id else None
        if deps.webhook_sender is None or endpoint is None:
            WEBHOOK_DELIVERIES_TOTAL.labels(outcome="not_configured").inc()
            _LOG.info(
                "webhook_not_configured",
                job_id=str(job.id),
                tenant_id=str(job.tenant_id) if job.tenant_id else None,
                topic=str(job.payload.get("topic", "")),
            )
            return
        t_code, t_url, t_secret = endpoint
        data = {k: v for k, v in job.payload.items() if k != "topic"}
        try:
            await deps.webhook_sender.send(
                WebhookDispatch(
                    event_id=job.id,
                    event_type=str(job.payload.get("topic", "")),
                    created_at=deps.clock.now(),
                    tenant_code=t_code,
                    data=data,
                    target_url=t_url,
                    secret=t_secret,
                )
            )
        except Exception:
            WEBHOOK_DELIVERIES_TOTAL.labels(outcome="failed").inc()
            raise
        WEBHOOK_DELIVERIES_TOTAL.labels(outcome="delivered").inc()

    async def _notice_deliver(job: JobRecord) -> None:
        nid = str(_require_id(job, "notice_id"))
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
        tid_raw = str(_require_id(job, "trace_id"))
        if deps.trace_repo is not None and isinstance(tid_raw, str) and tid_raw:
            await deps.trace_repo.execute_trace(trace_id=UUID(tid_raw), now=deps.clock.now())
        await _log_only(job)

    _consortium_aggregate = _make_consortium_aggregate(deps, _log_only)

    handlers: dict[str, JobHandlerFn] = {
        "mule.features.update": _mule_features_update,
        "webhook.deliver": _webhook_deliver,
        "notice.deliver": _notice_deliver,
        "str.check_due": _str_check_due,
        "trace.run": _trace_run,
        "consortium.aggregate": _consortium_aggregate,
    }
    return handlers
