"""Deterministic self-contained 3-bank demo scenario runners (`T-E2E-01`..`03`)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from prahari.core.clock import Clock
from prahari.core.crypto import ConsortiumHasher
from prahari.core.errors import NotFoundError
from prahari.core.ids import new_id
from prahari.domain.consortium import LinkEdge, SignalSample, aggregate_identifier_risk, compute_clusters
from prahari.domain.enums import (
    AccountStatus,
    AccountType,
    ConsortiumLinkType,
    ConsortiumSignal,
    HoldBasis,
    HoldDecision,
    HoldScope,
    HoldState,
    IdentifierType,
    PaymentRail,
    TraceStrategy,
)
from prahari.domain.features.schema import FeatureSchemaFs1, MuleFeatureVector
from prahari.domain.features.streaming import DwellTxn, InflowQueue, update_dwell, weighted_median
from prahari.domain.holds import (
    HoldEligibilityInput,
    HoldView,
    compute_activation_deadlines,
    compute_auto_release_at,
    compute_effective_amount_paise,
    validate_decision,
    validate_first_approval,
)
from prahari.domain.policy import evaluate_policy
from prahari.domain.scoring import SessionSignals, fuse_payee_risk
from prahari.domain.trace import AccountKey, DebitRecord, SeedCredit, TraceParams, run_trace
from prahari.ports.scenarios import ScenarioResources

SCENARIO_NAMES: tuple[str, ...] = ("digital_arrest", "mule_ring", "kirana_fp_guard")
_EXPECTED_TRACE_RECOMMENDATIONS = 2
_KIRANA_HOLD_ALERT_THRESHOLD = 0.70


@dataclass(frozen=True, slots=True)
class ScenarioOutcome:
    """Result summary emitted by deterministic scenario runners."""

    scenario: str
    passed: bool
    steps: tuple[str, ...]
    metrics: dict[str, Any]


class _ScenarioLedger:
    def __init__(
        self,
        *,
        debits: dict[AccountKey, list[DebitRecord]],
        cps: dict[str, AccountKey],
        balances: dict[AccountKey, int],
    ) -> None:
        self._debits = debits
        self._cps = cps
        self._balances = balances

    def debits(
        self,
        account: AccountKey,
        *,
        after: datetime,
        until: datetime,
        limit: int,
    ) -> list[DebitRecord]:
        rows = [d for d in self._debits.get(account, []) if after <= d.at <= until]
        rows.sort(key=lambda d: (d.at, d.txn_id))
        return rows[:limit]

    def resolve_counterparty(self, debit: DebitRecord) -> AccountKey | None:
        return self._cps.get(debit.rrn or "")

    def current_balance(self, account: AccountKey) -> int:
        return self._balances.get(account, 0)


def _eval_digital_arrest_payer(res: ScenarioResources) -> tuple[str, list[str], list[str]]:
    payer_model = res.payer_model
    compiled = res.policy
    feats = FeatureSchemaFs1(
        out_count_1h=1,
        out_sum_24h_paise=48_000_000,
        new_payees_7d=1,
        liquidity_event_72h=True,
        first_time_payee=True,
        payee_whitelisted_effective=False,
        payee_account_type_class="INDIVIDUAL",
        payee_verified_merchant=False,
    )
    session = SessionSignals(
        new_device=False,
        on_active_call=True,
        call_duration_seconds=1800,
        screen_share_active=False,
        remote_access_app_present=False,
    )
    payer_risk = payer_model.score(
        features=feats,
        amount_paise=48_000_000,
        customer_age_years=74,
        hour_ist=9,
        session=session,
    )
    payee_risk = fuse_payee_risk(local=None, consortium=None, mobile=None, revoked=False)
    facts: dict[str, Any] = {
        "txn.amount_paise": 48_000_000,
        "txn.rail": PaymentRail.IMPS.value,
        "txn.is_app_transfer": True,
        "txn.hour_ist": 9,
        "txn.channel": "MOBILE_APP",
        "customer.age_years": 74,
        "customer.is_pwd": False,  # nosec B105 - Person with Disability boolean flag, not a secret
        "customer.kill_switch_on": False,
        "customer.has_effective_trusted_contact": True,
        "payer.score": payer_risk.score,
        "payer.first_time_payee": True,
        "payer.out_count_1h": 1,
        "payer.out_sum_24h_paise": 48_000_000,
        "payer.new_payees_7d": 1,
        "payer.amount_z": None,
        "payer.liquidity_event_72h": True,
        "payer.on_active_call": True,
        "payer.screen_share_active": False,
        "payer.remote_access_app": False,
        "payer.new_device": False,
        "payee.score": payee_risk.score,
        "payee.consortium_level": payee_risk.consortium_level,
        "payee.mobile_risk_level": None,
        "payee.revoked_mobile": False,
        "payee.account_age_days": None,
        "payee.whitelisted_effective": False,
        "payee.account_type_class": "INDIVIDUAL",
        "payee.verified_merchant": False,
        "system.degraded": False,
    }
    decision = evaluate_policy(compiled, facts, model_top_reasons=payer_risk.top_reasons)
    return decision.action.value, list(decision.obligations), list(decision.reasons)


def _run_digital_arrest_sync(res: ScenarioResources) -> ScenarioOutcome:
    t0 = datetime(2026, 12, 4, 4, 0, tzinfo=UTC)
    action, obligations, reasons = _eval_digital_arrest_payer(res)
    t_a, t_b, t_c = new_id(), new_id(), new_id()
    a = AccountKey(t_a, new_id())
    b = AccountKey(t_b, new_id())
    c = AccountKey(t_c, new_id())
    d_bc = DebitRecord(
        txn_id=new_id(),
        account=b,
        at=t0 + timedelta(minutes=15),
        amount_paise=10_000_000,
        rail=PaymentRail.IMPS,
        balance_after_paise=15_000_000,
        rrn="612345000002",
    )
    ledger = _ScenarioLedger(
        debits={b: [d_bc]},
        cps={"612345000002": c},
        balances={a: 0, b: 15_000_000, c: 10_000_000},
    )
    trace_res = run_trace(
        [SeedCredit(account=b, amount_paise=25_000_000, at=t0 + timedelta(minutes=10), rrn="612345000001")],
        strategy=TraceStrategy.LIFO,
        params=TraceParams(now=t0 + timedelta(minutes=30)),
        ledger=ledger,
    )
    cfg = res.sop
    eff_b = compute_effective_amount_paise(
        HoldEligibilityInput(
            scope=HoldScope.AMOUNT,
            requested_amount_paise=trace_res.recommendations[0].recoverable_paise,
            account_balance_paise=15_000_000,
            account_type=AccountType.INDIVIDUAL,
            account_status=AccountStatus.ACTIVE,
            justification=None,
            existing_active_account_hold=False,
        ),
        cfg,
    )
    proposer, nodal = new_id(), new_id()
    hold_id = new_id()
    proposed_view = HoldView(
        id=hold_id,
        scope=HoldScope.AMOUNT,
        amount_paise=eff_b,
        basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
        state=HoldState.PROPOSED,
        proposed_by=str(proposer),
        approved_by=None,
        second_approved_by=None,
        placed_at=None,
        notify_due_at=None,
        notified_at=None,
        explanation_due_at=None,
        explanation_received_at=None,
        decision_due_at=None,
        decided_at=None,
        decision=None,
        decision_notify_due_at=None,
        decision_notified_at=None,
        reference_date=None,
        auto_release_at=None,
        max_expiry_at=None,
        lea_valid_until=None,
    )
    next_state = validate_first_approval(proposed_view, approver_id=nodal)
    dl = compute_activation_deadlines(
        placed_at=t0 + timedelta(minutes=35),
        has_digital_contact=True,
        account_closed_at=None,
        cfg=cfg,
    )
    review_view = HoldView(
        id=hold_id,
        scope=HoldScope.AMOUNT,
        amount_paise=eff_b,
        basis=HoldBasis.SUSPECTED_MULE_TRANSACTION,
        state=HoldState.UNDER_REVIEW,
        proposed_by=str(proposer),
        approved_by=nodal,
        second_approved_by=None,
        placed_at=dl.placed_at,
        notify_due_at=dl.notify_due_at,
        notified_at=dl.placed_at,
        explanation_due_at=dl.explanation_due_at,
        explanation_received_at=None,
        decision_due_at=dl.decision_due_at,
        decided_at=None,
        decision=None,
        decision_notify_due_at=None,
        decision_notified_at=None,
        reference_date=None,
        auto_release_at=None,
        max_expiry_at=dl.max_expiry_at,
        lea_valid_until=None,
    )
    cont_state = validate_decision(review_view, decision=HoldDecision.CONTINUE_AND_REPORT)
    auto_rel = compute_auto_release_at(
        reference_date=dl.explanation_due_at + timedelta(hours=12),
        max_expiry_at=dl.max_expiry_at,
        cfg=cfg,
    )
    passed = (
        action == "TRUSTED_CONFIRM"
        and "DELAY" in obligations
        and len(trace_res.recommendations) == _EXPECTED_TRACE_RECOMMENDATIONS
        and next_state is HoldState.ACTIVE_AWAITING_EXPLANATION
        and cont_state is HoldState.CONTINUED_REPORTED
        and auto_rel <= dl.max_expiry_at
    )
    return ScenarioOutcome(
        scenario="digital_arrest",
        passed=passed,
        steps=(
            f"payer_scored:{action}",
            f"obligations:{','.join(obligations)}",
            f"trace_recs:{len(trace_res.recommendations)}",
            f"hold_activated:{next_state.value}",
            f"hold_continued:{cont_state.value}",
        ),
        metrics={
            "effective_hold_b_paise": eff_b,
            "trace_recoverable_paise": trace_res.total_recoverable_paise,
            "reasons_count": len(reasons),
        },
    )


def _run_mule_ring_sync(res: ScenarioResources) -> ScenarioOutcome:
    t0 = datetime(2026, 12, 4, 6, 0, tzinfo=UTC)
    hasher = ConsortiumHasher(keys={"c1": b"\x31" * 32}, active_kid="c1")
    _, nid1 = hasher.net_id(IdentifierType.VPA, "mule.ring1@prbb")
    _, nid2 = hasher.net_id(IdentifierType.VPA, "mule.ring2@prbc")

    b1, b2 = new_id(), new_id()
    agg1 = aggregate_identifier_risk([SignalSample(b1, ConsortiumSignal.MULE_CONFIRMED, None, t0)])
    agg2 = aggregate_identifier_risk([SignalSample(b2, ConsortiumSignal.MULE_CONFIRMED, None, t0)])
    _n2c, clusters = compute_clusters(
        [
            LinkEdge(
                net_id_a=nid1,
                net_id_b=nid2,
                link_type=ConsortiumLinkType.SHARED_DEVICE,
                weight=Decimal("1.0"),
            )
        ],
        node_risks={nid1: agg1.risk_level, nid2: agg2.risk_level},
        existing_clusters={nid1: None, nid2: None},
        new_id_fn=new_id,
    )
    payer_model = res.payer_model
    compiled = res.policy
    feats = FeatureSchemaFs1(first_time_payee=True, payee_consortium_level=agg1.risk_level.value)
    payer_risk = payer_model.score(
        features=feats,
        amount_paise=4_500_000,
        customer_age_years=35,
        hour_ist=14,
        session=SessionSignals(),
    )
    payee_risk = fuse_payee_risk(local=None, consortium=agg1.risk_level.value, mobile=None, revoked=False)
    facts: dict[str, Any] = {
        "txn.amount_paise": 4_500_000,
        "txn.rail": PaymentRail.UPI.value,
        "txn.is_app_transfer": True,
        "txn.hour_ist": 14,
        "txn.channel": "MOBILE_APP",
        "customer.age_years": 35,
        "customer.is_pwd": False,  # nosec B105 - Person with Disability boolean flag, not a secret
        "customer.kill_switch_on": False,
        "customer.has_effective_trusted_contact": False,
        "payer.score": payer_risk.score,
        "payer.first_time_payee": True,
        "payer.out_count_1h": 0,
        "payer.out_sum_24h_paise": 0,
        "payer.new_payees_7d": 0,
        "payer.amount_z": None,
        "payer.liquidity_event_72h": False,
        "payer.on_active_call": False,
        "payer.screen_share_active": False,
        "payer.remote_access_app": False,
        "payer.new_device": False,
        "payee.score": payee_risk.score,
        "payee.consortium_level": payee_risk.consortium_level,
        "payee.mobile_risk_level": None,
        "payee.revoked_mobile": False,
        "payee.account_age_days": None,
        "payee.whitelisted_effective": False,
        "payee.account_type_class": "INDIVIDUAL",
        "payee.verified_merchant": False,
        "system.degraded": False,
    }
    dec = evaluate_policy(compiled, facts, model_top_reasons=payee_risk.reasons)
    passed = (
        len(clusters) == 1
        and clusters[0].risk_level.value == "CONFIRMED_MULE"
        and dec.action.value == "HOLD_FOR_REVIEW"
        and "PAYEE_CONSORTIUM_CONFIRMED" in dec.reasons
    )
    return ScenarioOutcome(
        scenario="mule_ring",
        passed=passed,
        steps=("ring_signals_shared", "dsu_cluster_confirmed_mule", f"victim_payment:{dec.action.value}"),
        metrics={"cluster_size": clusters[0].size, "payee_score": payee_risk.score},
    )


def _run_kirana_fp_guard_sync(res: ScenarioResources) -> ScenarioOutcome:
    t0 = datetime(2026, 12, 4, 8, 0, tzinfo=UTC)
    queue = InflowQueue()
    inflow_total = 0
    for i in range(12):
        amt = 35_000
        inflow_total += amt
        update_dwell(queue, DwellTxn(direction="CREDIT", at=t0 + timedelta(minutes=i * 25), amount_paise=amt))

    deb_upd = update_dwell(
        queue, DwellTxn(direction="DEBIT", at=t0 + timedelta(hours=10), amount_paise=120_000)
    )
    pass_through = deb_upd.fast_out_paise / max(inflow_total, 1)
    median_dwell = weighted_median(list(queue.samples))

    feats = MuleFeatureVector(
        account_age_days=900,
        credits_24h_count=12,
        credits_24h_paise=inflow_total,
        distinct_payers_24h=12,
        distinct_payer_banks_24h=4,
        pass_through_ratio_1h=pass_through,
        median_dwell_minutes=median_dwell,
        credits_30d_paise=28_000_000,
        declared_ratio_30d=0.93,
        dormant_reactivated=False,
        new_device_before_burst=False,
    )
    mule_score = res.mule_model.score(feats)
    hold_triggered = mule_score.score >= _KIRANA_HOLD_ALERT_THRESHOLD
    return ScenarioOutcome(
        scenario="kirana_fp_guard",
        passed=not hold_triggered,
        steps=("kirana_fanin_ingested", f"mule_score:{mule_score.score:.4f}", "no_hold_proposed"),
        metrics={"mule_score": round(mule_score.score, 4), "hold_triggered": hold_triggered},
    )


async def run_named_scenario(name: str, resources: ScenarioResources) -> ScenarioOutcome:
    """Run one deterministic synthetic demo scenario by name (authorization is the caller's job)."""
    normalized = name.strip().lower()
    if normalized == "digital_arrest":
        return await asyncio.to_thread(_run_digital_arrest_sync, resources)
    if normalized == "mule_ring":
        return await asyncio.to_thread(_run_mule_ring_sync, resources)
    if normalized == "kirana_fp_guard":
        return await asyncio.to_thread(_run_kirana_fp_guard_sync, resources)
    msg = f"Unknown scenario: {name!r}"
    raise NotFoundError(msg)


@dataclass(frozen=True, slots=True)
class ReplayOutcome:
    """Measured result of replaying the deterministic scenarios (every number is observed)."""

    events: int
    passed: int
    failed: int
    per_scenario: dict[str, int]
    elapsed_seconds: float
    achieved_rate: float


async def replay_scenarios(
    *, events: int, rate: float, clock: Clock, resources: ScenarioResources
) -> ReplayOutcome:
    """Replay ``events`` scenario runs round-robin, paced to at most ``rate`` runs/second.

    Each event executes a real scenario end to end (scoring, policy, holds, trace), so the
    counts and throughput reported are measured, not assumed.
    """
    if events < 1 or rate <= 0:
        msg = "events must be >= 1 and rate > 0"
        raise ValueError(msg)
    interval = 1.0 / rate
    started = clock.now()
    passed = 0
    per_scenario: dict[str, int] = dict.fromkeys(SCENARIO_NAMES, 0)
    for idx in range(events):
        name = SCENARIO_NAMES[idx % len(SCENARIO_NAMES)]
        tick = clock.now()
        out = await run_named_scenario(name, resources)
        per_scenario[name] += 1
        passed += int(out.passed)
        spent = (clock.now() - tick).total_seconds()
        if idx + 1 < events and spent < interval:
            await asyncio.sleep(interval - spent)
    elapsed = max((clock.now() - started).total_seconds(), 1e-9)
    return ReplayOutcome(
        events=events,
        passed=passed,
        failed=events - passed,
        per_scenario=per_scenario,
        elapsed_seconds=round(elapsed, 3),
        achieved_rate=round(events / elapsed, 2),
    )
