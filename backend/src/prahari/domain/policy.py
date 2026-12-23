"""Pure Policy DSL compiler and deterministic evaluator (S8.3, S9.9)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Final, Literal

from prahari.core.errors import PolicyInvalidError
from prahari.domain.enums import DecisionAction

ObligationKind = Literal["WARN", "DELAY", "TRUSTED_CONFIRM"]

FACT_TYPES: Final[dict[str, str]] = {
    "txn.amount_paise": "int",
    "txn.rail": "str",
    "txn.is_app_transfer": "bool",
    "txn.hour_ist": "int",
    "txn.channel": "str",
    "customer.age_years": "int|null",
    "customer.is_pwd": "bool",  # nosec B105  # pragma: allowlist secret
    "customer.kill_switch_on": "bool",
    "customer.has_effective_trusted_contact": "bool",
    "payer.score": "float",
    "payer.first_time_payee": "bool",
    "payer.out_count_1h": "int",
    "payer.out_sum_24h_paise": "int",
    "payer.new_payees_7d": "int",
    "payer.amount_z": "float|null",
    "payer.liquidity_event_72h": "bool",
    "payer.on_active_call": "bool",
    "payer.screen_share_active": "bool",
    "payer.remote_access_app": "bool",
    "payer.new_device": "bool",
    "payee.score": "float",
    "payee.consortium_level": "str|null",
    "payee.mobile_risk_level": "str|null",
    "payee.revoked_mobile": "bool",
    "payee.account_age_days": "int|null",
    "payee.whitelisted_effective": "bool",
    "payee.account_type_class": "str",
    "payee.verified_merchant": "bool",
    "system.degraded": "bool",
}

ALLOWED_OPS: Final[frozenset[str]] = frozenset(
    {
        "eq",
        "ne",
        "gt",
        "gte",
        "lt",
        "lte",
        "in",
        "not_in",
        "between",
        "is_null",
        "is_not_null",
    }
)

ACTION_PRECEDENCE: Final[dict[DecisionAction, int]] = {
    DecisionAction.ALLOW: 0,
    DecisionAction.WARN: 1,
    DecisionAction.DELAY: 2,
    DecisionAction.TRUSTED_CONFIRM: 3,
    DecisionAction.HOLD_FOR_REVIEW: 4,
    DecisionAction.DECLINE: 5,
}

OBLIGATION_TO_ACTION: Final[dict[str, DecisionAction]] = {
    "WARN": DecisionAction.WARN,
    "DELAY": DecisionAction.DELAY,
    "TRUSTED_CONFIRM": DecisionAction.TRUSTED_CONFIRM,
}

OBLIGATION_ORDER: Final[tuple[str, ...]] = ("DELAY", "TRUSTED_CONFIRM", "WARN")


_OP_FUNCS = {
    "eq": lambda actual, expected: bool(actual == expected),
    "ne": lambda actual, expected: bool(actual != expected),
    "gt": lambda actual, expected: bool(actual > expected),
    "gte": lambda actual, expected: bool(actual >= expected),
    "lt": lambda actual, expected: bool(actual < expected),
    "lte": lambda actual, expected: bool(actual <= expected),
    "in": lambda actual, expected: actual in expected,
    "not_in": lambda actual, expected: actual not in expected,
    "between": lambda actual, expected: bool(expected[0] <= actual <= expected[1]),
}


@dataclass(frozen=True, slots=True)
class LeafCond:
    """Single fact comparison node."""

    fact: str
    op: str
    value: Any

    def holds(self, facts: dict[str, Any]) -> bool:
        """Evaluate comparison against facts dict; comparisons with None are false except null checks."""
        actual = facts.get(self.fact)
        if self.op == "is_null":
            return actual is None
        if self.op == "is_not_null":
            return actual is not None
        if actual is None:
            return False
        fn = _OP_FUNCS.get(self.op)
        return fn(actual, self.value) if fn is not None else False


@dataclass(frozen=True, slots=True)
class CompositeCond:
    """Logical combinator node (`all`, `any`, or `not`)."""

    kind: Literal["all", "any", "not"]
    children: tuple[LeafCond | CompositeCond, ...]

    def holds(self, facts: dict[str, Any]) -> bool:
        """Recursively evaluate composite condition."""
        if self.kind == "all":
            return all(child.holds(facts) for child in self.children)
        if self.kind == "any":
            return any(child.holds(facts) for child in self.children)
        return not self.children[0].holds(facts)


ConditionNode = LeafCond | CompositeCond


@dataclass(frozen=True, slots=True)
class RuleEffect:
    """Action / obligation outcome attached to a policy rule."""

    action: DecisionAction | None
    obligation: str | None
    delay_seconds: int | None
    reasons: tuple[str, ...]
    reasons_from_model: bool


@dataclass(frozen=True, slots=True)
class CompiledRule:
    """Validated policy rule with pre-resolved thresholds."""

    rule_id: str
    condition: ConditionNode
    then: RuleEffect


@dataclass(frozen=True, slots=True)
class CompiledPolicy:
    """Validated, threshold-resolved, immutable compiled policy."""

    version: str
    content_hash: str
    thresholds: dict[str, int | float]
    rules: tuple[CompiledRule, ...]
    degraded_allow_below_paise: int
    degraded_else_action: DecisionAction


@dataclass(frozen=True, slots=True)
class PolicyEvalResult:
    """Result of evaluating a CompiledPolicy over typed payment/risk facts."""

    action: DecisionAction
    obligations: tuple[str, ...]
    delay_seconds: int | None
    reasons: tuple[str, ...]
    matched_rule_ids: tuple[str, ...]
    confirm_ttl_seconds: int


def canonical_policy_hash(content: dict[str, Any]) -> str:
    """Compute SHA-256 hex digest over deterministic JSON policy serialization."""
    raw = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _resolve_threshold(val: Any, thresholds: dict[str, int | float]) -> Any:
    if isinstance(val, str) and val.startswith("$"):
        name = val[1:]
        if name not in thresholds:
            msg = f"Unresolved threshold reference: {val!r}"
            raise PolicyInvalidError(msg)
        return thresholds[name]
    if isinstance(val, list):
        return [_resolve_threshold(item, thresholds) for item in val]
    return val


def _compile_condition(node: Any, thresholds: dict[str, int | float]) -> ConditionNode:
    if not isinstance(node, dict):
        msg = "Policy condition must be a JSON object"
        raise PolicyInvalidError(msg)
    if "all" in node:
        items = node["all"]
        if not isinstance(items, list) or not items:
            msg = "Policy 'all' condition requires a non-empty list"
            raise PolicyInvalidError(msg)
        return CompositeCond(
            kind="all",
            children=tuple(_compile_condition(c, thresholds) for c in items),
        )
    if "any" in node:
        items = node["any"]
        if not isinstance(items, list) or not items:
            msg = "Policy 'any' condition requires a non-empty list"
            raise PolicyInvalidError(msg)
        return CompositeCond(
            kind="any",
            children=tuple(_compile_condition(c, thresholds) for c in items),
        )
    if "not" in node:
        return CompositeCond(
            kind="not",
            children=(_compile_condition(node["not"], thresholds),),
        )

    fact = node.get("fact")
    op = node.get("op")
    if not isinstance(fact, str) or fact not in FACT_TYPES:
        msg = f"Unknown policy fact: {fact!r}"
        raise PolicyInvalidError(msg)
    if not isinstance(op, str) or op not in ALLOWED_OPS:
        msg = f"Unsupported policy operator: {op!r}"
        raise PolicyInvalidError(msg)

    raw_val = node.get("value")
    resolved = _resolve_threshold(raw_val, thresholds)
    if op == "between" and (not isinstance(resolved, list | tuple) or len(resolved) != 2):  # noqa: PLR2004
        msg = "'between' operator requires a 2-element [low, high] value"
        raise PolicyInvalidError(msg)
    if op in {"in", "not_in"} and not isinstance(resolved, list | tuple):
        msg = f"'{op}' operator requires a list value"
        raise PolicyInvalidError(msg)

    _check_value_type(fact, op, resolved)
    return LeafCond(fact=fact, op=op, value=resolved)


_NUMERIC_OPS: Final[frozenset[str]] = frozenset({"gt", "gte", "lt", "lte", "between"})


def _value_fits(base: str, value: Any) -> bool:
    if base == "bool":
        return isinstance(value, bool)
    if base == "str":
        return isinstance(value, str)
    if base == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    # float facts accept int or float literals
    return isinstance(value, int | float) and not isinstance(value, bool)


def _check_value_type(fact: str, op: str, value: Any) -> None:
    """Reject rules whose value cannot be compared with the fact.

    Without this a rule such as ``txn.rail gt 5`` compiles, passes approval (simulation may
    have nothing to replay), then raises TypeError on every scoring call once active.
    """
    if op in {"is_null", "is_not_null"}:
        return
    types = FACT_TYPES[fact].split("|")
    base = types[0]
    if op in _NUMERIC_OPS and base not in {"int", "float"}:
        msg = f"Operator {op!r} needs a numeric fact; {fact} is {FACT_TYPES[fact]}"
        raise PolicyInvalidError(msg)
    values = list(value) if op in {"in", "not_in", "between"} else [value]
    for v in values:
        if v is None and "null" in types and op in {"eq", "ne"}:
            continue
        if not _value_fits(base, v):
            msg = f"Value {v!r} does not match {fact} ({FACT_TYPES[fact]}) for operator {op!r}"
            raise PolicyInvalidError(msg)


def _compile_effect(raw_then: Any, thresholds: dict[str, int | float]) -> RuleEffect:
    if not isinstance(raw_then, dict):
        msg = "Rule 'then' must be an object"
        raise PolicyInvalidError(msg)

    action_raw = raw_then.get("action")
    obligation_raw = raw_then.get("obligation")
    if action_raw is None and obligation_raw is None:
        msg = "Rule 'then' must specify 'action' or 'obligation'"
        raise PolicyInvalidError(msg)

    action: DecisionAction | None = None
    if action_raw is not None:
        try:
            action = DecisionAction(str(action_raw))
        except ValueError as exc:
            msg = f"Invalid rule action: {action_raw!r}"
            raise PolicyInvalidError(msg) from exc

    obligation: str | None = None
    if obligation_raw is not None:
        obligation = str(obligation_raw)
        if obligation not in OBLIGATION_TO_ACTION:
            msg = f"Invalid rule obligation: {obligation!r}"
            raise PolicyInvalidError(msg)

    delay_raw = raw_then.get("delay_seconds")
    delay_seconds: int | None = None
    if delay_raw is not None:
        delay_seconds = int(_resolve_threshold(delay_raw, thresholds))

    reasons_list = raw_then.get("reasons", [])
    if not isinstance(reasons_list, list):
        msg = "Rule 'reasons' must be a list"
        raise PolicyInvalidError(msg)

    reasons_from_model = raw_then.get("reasons_from") == "model_top_reasons"
    return RuleEffect(
        action=action,
        obligation=obligation,
        delay_seconds=delay_seconds,
        reasons=tuple(str(r) for r in reasons_list),
        reasons_from_model=reasons_from_model,
    )


def compile_policy(content: dict[str, Any]) -> CompiledPolicy:
    """Validate Policy DSL YAML/JSON document and return a CompiledPolicy."""
    version = str(content.get("policy_version", "")).strip()
    if not version:
        msg = "policy_version is required"
        raise PolicyInvalidError(msg)

    raw_thresh = content.get("thresholds", {})
    if not isinstance(raw_thresh, dict):
        msg = "thresholds must be a mapping"
        raise PolicyInvalidError(msg)

    thresholds: dict[str, int | float] = {}
    for k, v in raw_thresh.items():
        if isinstance(v, bool) or not isinstance(v, int | float):
            msg = f"Threshold {k!r} must be numeric"
            raise PolicyInvalidError(msg)
        thresholds[str(k)] = v

    raw_rules = content.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        msg = "rules must be a non-empty list"
        raise PolicyInvalidError(msg)

    compiled_rules: list[CompiledRule] = []
    for raw_rule in raw_rules:
        if not isinstance(raw_rule, dict):
            msg = "Each rule must be an object"
            raise PolicyInvalidError(msg)
        rule_id = str(raw_rule.get("id", "")).strip()
        if not rule_id:
            msg = "Every rule requires a non-empty 'id'"
            raise PolicyInvalidError(msg)
        cond = _compile_condition(raw_rule.get("when"), thresholds)
        eff = _compile_effect(raw_rule.get("then"), thresholds)
        compiled_rules.append(CompiledRule(rule_id=rule_id, condition=cond, then=eff))

    raw_degraded = content.get("degraded", {})
    if not isinstance(raw_degraded, dict):
        msg = "degraded block must be an object"
        raise PolicyInvalidError(msg)
    allow_below = int(_resolve_threshold(raw_degraded.get("allow_below_paise", 1_000_000), thresholds))
    try:
        else_action = DecisionAction(str(raw_degraded.get("else_action", "HOLD_FOR_REVIEW")))
    except ValueError as exc:
        msg = "Invalid degraded.else_action"
        raise PolicyInvalidError(msg) from exc

    return CompiledPolicy(
        version=version,
        content_hash=canonical_policy_hash(content),
        thresholds=thresholds,
        rules=tuple(compiled_rules),
        degraded_allow_below_paise=allow_below,
        degraded_else_action=else_action,
    )


def evaluate_policy(
    policy: CompiledPolicy,
    facts: dict[str, Any],
    *,
    model_top_reasons: tuple[str, ...] = (),
) -> PolicyEvalResult:
    """Evaluate all rules without short-circuiting and resolve action precedence (S9.9)."""
    fired: list[CompiledRule] = [r for r in policy.rules if r.condition.holds(facts)]

    actions: set[DecisionAction] = {r.then.action for r in fired if r.then.action is not None}
    obligations: set[str] = {r.then.obligation for r in fired if r.then.obligation is not None}

    ordered_reasons: list[str] = list(model_top_reasons)
    for r in fired:
        ordered_reasons.extend(r.then.reasons)
        if r.then.reasons_from_model:
            ordered_reasons.extend(model_top_reasons)

    delay_candidates = [r.then.delay_seconds for r in fired if r.then.delay_seconds is not None]
    delay_seconds = max(delay_candidates) if delay_candidates else None

    # S8.3: Fallback when TRUSTED_CONFIRM fires without an effective trusted contact
    if "TRUSTED_CONFIRM" in obligations and not bool(facts.get("customer.has_effective_trusted_contact")):
        obligations.discard("TRUSTED_CONFIRM")
        obligations.update({"DELAY", "WARN"})
        ordered_reasons.append("TRUSTED_CONTACT_UNAVAILABLE")
        fallback_lag = int(policy.thresholds.get("app_lag_seconds", 3600))
        delay_seconds = max(delay_seconds or 0, fallback_lag)

    degraded = bool(facts.get("system.degraded", False))
    if degraded:
        ordered_reasons.append("DEGRADED_MODE")

    implied = {OBLIGATION_TO_ACTION[o] for o in obligations if o in OBLIGATION_TO_ACTION}
    action = max(actions | implied | {DecisionAction.ALLOW}, key=ACTION_PRECEDENCE.__getitem__)

    if degraded and ACTION_PRECEDENCE[action] < ACTION_PRECEDENCE[DecisionAction.HOLD_FOR_REVIEW]:
        amount_paise = int(facts.get("txn.amount_paise") or 0)
        if amount_paise >= policy.degraded_allow_below_paise:
            action = policy.degraded_else_action

    # Keep only canonical obligation order (DELAY, TRUSTED_CONFIRM, WARN)
    sorted_obligations = tuple(o for o in OBLIGATION_ORDER if o in obligations)
    deduped_reasons = tuple(dict.fromkeys(ordered_reasons))
    confirm_ttl = int(policy.thresholds.get("confirm_ttl_seconds", 1800))

    return PolicyEvalResult(
        action=action,
        obligations=sorted_obligations,
        delay_seconds=delay_seconds,
        reasons=deduped_reasons,
        matched_rule_ids=tuple(r.rule_id for r in fired),
        confirm_ttl_seconds=confirm_ttl,
    )
