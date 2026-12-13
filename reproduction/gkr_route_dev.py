"""Synthetic #91: one trusted, quiescent Store, one bounded batch, no shared cache."""
from dataclasses import dataclass

from logistream.core.gkr import CONDITIONAL, UNKNOWN, Query, Result, evaluate
from logistream.core.gkr_replay import pin


@dataclass(frozen=True)
class Request:
    query: Query
    scans: int
    allow_conditional: bool

    def __post_init__(self):
        if (type(self.query) is not Query or type(self.scans) is not int
                or self.scans < 0 or type(self.allow_conditional) is not bool):
            raise ValueError("invalid dev request")
        # Context validates these by equality, not by exact key type.
        context = self.query.context
        if type(context.calendar) is not str or type(context.leap_birthday) is not str:
            raise ValueError("invalid dev context key")


def _answer(store, request):
    answer = evaluate(store, request.query, request.scans)
    if not request.allow_conditional and answer.status == CONDITIONAL:
        return Result(UNKNOWN, reason="conditional result withheld")
    return answer


def route(store, requests, credits):
    """Return (path, model cost, results); None cost if no valid snapshot."""
    if (type(requests) is not tuple or not 1 <= len(requests) <= 128
            or any(type(r) is not Request for r in requests)
            or type(credits) is not int or credits < 0):
        raise ValueError("invalid dev batch")

    def defer(reason):
        return "defer", None, (Result(UNKNOWN, reason=reason),) * len(requests)

    before = pin(store)
    if before is None:
        return defer("unsupported snapshot")
    n, distinct = len(requests), len(set(requests))
    common = 2 + n
    direct = common + 4 * n
    memo = common + 2 + 4 * distinct + n
    use_memo = distinct <= 8 and memo < direct
    cost = memo if use_memo else direct
    if cost > credits:
        return "defer", cost, (Result(UNKNOWN, reason="route budget"),) * n

    # Only admitted requests enter this local scope. No result crosses a batch.
    cache = {}
    answers = []
    for request in requests:
        if use_memo:
            if request not in cache:
                cache[request] = _answer(store, request)
            answers.append(cache[request])
        else:
            answers.append(_answer(store, request))
    after = pin(store)
    if after is None or before.contents != after.contents:
        return defer("snapshot changed")
    return "memo" if use_memo else "direct", cost, tuple(answers)
