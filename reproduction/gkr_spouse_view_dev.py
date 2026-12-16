"""Typed spouse view of a replay-bound synthetic record, not a new wire format."""
from dataclasses import dataclass

from logistream.core import gkr as g, gkr_replay as replay


@dataclass(frozen=True)
class NoSpouse:
    """No partner in the checked history, subject to its Result assumptions."""


@dataclass(frozen=True)
class Partner:
    identifier: str


@dataclass(frozen=True)
class SpouseView:
    result: g.Result
    relation: NoSpouse | Partner | None


def check(store, snapshot, query, budget, candidate):
    """Return the verified legacy Result with a typed relation, or abstain."""
    if type(query) is not g.Query or query.attribute != "spouse":
        return None
    result = replay.replay(store, snapshot, query, budget, candidate)
    if result is None:
        return None

    # Use the exact time-scoped rule and event selectors from gkr-python/1.
    # The native replay, not this view, is responsible for validating the
    # marriage/divorce state machine and charging its normal budget.
    rows, withdrawals = store._snapshot(query.t_known)
    env = g._Env(rows, query, g.Budget(budget), withdrawals)
    try:
        rule, _ = g._rule(env)
        if (rule is None or rule.function != "spouse"
                or result.rule != (rule.rid, rule.version)):
            return None
        env.use(rule)
        overrides = [row for row in env.view if type(row) is g.RuleException
                     and row.entity == query.entity and row.attribute == "spouse"]
        if any(g._scan(env, overrides, lambda row:
                      row.valid_from <= query.t_valid < row.valid_to)):
            return None
        if result.status == g.UNKNOWN:
            return SpouseView(result, None)
        if result.status not in (g.VALUE, g.CONDITIONAL) or result.kind != "Derived":
            return None
        events = g._events(env, ("marry", "divorce"))
    except g._Stop:
        return SpouseView(result, None) if result.status == g.UNKNOWN else None
    if not events or events[-1].kind_name == "divorce":
        return SpouseView(result, NoSpouse())
    identifier = events[-1].get("partner")
    if type(identifier) is not str or not identifier:
        return None
    return SpouseView(result, Partner(identifier))
