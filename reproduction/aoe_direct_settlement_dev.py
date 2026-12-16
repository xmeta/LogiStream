"""#355 development control for a single, serial reasoning caller.

The parent binds a local wait key before calling a real Transaction and
accepts only the Outcome object actually returned for that key. The sole
accounting unit is the fixed profile's logical rule_visits. This does not
establish a wire protocol, runtime policy, or physical resource limit.
"""
from dataclasses import dataclass

from logistream.core.ledger import Answer, parse
from logistream.core.reasoning_transaction import (
    Budget, BudgetExhausted, Coordinator, Outcome, Published, Transaction,
)


@dataclass
class _Pending:
    tx: Transaction
    pin: tuple
    held: int
    started: bool = False
    reply: Outcome | None = None
    amount: int | None = None
    received: bool = False
    forwarded: bool = False


class DirectParent:
    """Dev-only; trust the one local owner and forbid overlapping calls."""

    def __init__(self, coordinator, ceiling):
        if type(coordinator) is not Coordinator or type(ceiling) is not int or ceiling < 1:
            raise ValueError("invalid isolated profile")
        self._co = coordinator
        self._ceiling = ceiling
        self._spent = 0
        self._pending = {}
        self._waiting = None
        self._requests = {}

    def balance(self):
        held = sum(row.held for row in self._pending.values())
        return self._spent, held, self._ceiling - self._spent - held

    @staticmethod
    def _pin(tx):
        return tx.snapshot.identity, tx.tip, tx.epoch

    def offer(self, text, request_id, allowance):
        if type(allowance) is not int or not 0 < allowance <= self.balance()[2]:
            raise ValueError("no remaining rule-visit allowance")
        if self._waiting is not None:
            raise ValueError("one live receiver only")
        if type(request_id) is str:
            self._check_request(request_id, parse(text, "ancestor"))
        tx = self._co.begin(text, request_id, Budget(rule_visits=allowance))
        key = object()
        self._pending[key] = _Pending(tx, self._pin(tx), allowance)
        self._waiting = key
        self._requests[request_id] = (tx.query, key)
        return key

    def _check_request(self, request_id, query):
        prior = self._requests.get(request_id)
        if prior is None:
            return
        previous_query, previous_key = prior
        if query != previous_query:
            raise ValueError("request id bound to a different query")
        row = self._pending[previous_key]
        if row.forwarded or (row.started and row.amount is None):
            raise ValueError("request already forwarded or unsettled")

    def retire(self, key):
        # Losing the wait is not proof of non-execution or a refund.
        if type(key) is not object or self._waiting is not key:
            raise ValueError("not the live receiver")
        self._waiting = None

    def call(self, key, *, cancel_after_run=False):
        if type(key) is not object or type(cancel_after_run) is not bool or self._waiting is not key:
            raise ValueError("invalid live call")
        row = self._pending[key]
        if row.started:
            raise ValueError("one direct execution only")
        tx = row.tx
        if (
            type(tx) is not Transaction
            or tx.state != "OPEN"
            or any(tx.meter.used.values())
            or tx.meter.budget.rule_visits != row.held
        ):
            raise RuntimeError("expected fresh native meter")
        row.started = True
        exact = None
        exhausted = False
        try:
            if tx.run(rank=None, loops=0) in ("VERIFIED", "NONDERIVED"):
                candidate = tx.workspace().get("answer")
                if type(candidate) is Answer:
                    exact = candidate.attempts
        except BudgetExhausted:
            if tx.state != "EXHAUSTED":
                raise
            # Fixed native run: the zero loop charge cannot exhaust a fresh
            # meter. solve checks fuel *before* every attempt and returns
            # before the wrapper charges rule_visits. That charge cannot
            # clip. Every later BudgetExhausted follows the exact charge.
            exhausted = True
            exact = tx.meter.used["rule_visits"]
        if cancel_after_run:
            tx.cancel()
        out = tx.publish(policy="discard")
        if type(out) is not Outcome:
            raise TypeError("expected direct transaction outcome")
        row.reply = out
        visits = dict(out.used).get("rule_visits")
        if (
            type(exact) is int
            and type(visits) is int
            # The pinned finite parent/ancestor profile visits at least one
            # rule. Do not release a hold on a future zero/unknown profile.
            and 0 < visits <= row.held
            and visits == exact == tx.meter.used["rule_visits"]
            and self._pin(tx) == row.pin
            and out.request_id == tx.request_id
            and (out.status, tx.state)
            in (("PUBLISHED", "DONE"), ("STALE", "DONE"), ("CANCELLED", "CANCELLED"),
                ("UNKNOWN", "DONE"), ("NONDERIVED", "DONE"))
            and (not exhausted or (out.status, out.reason) == ("UNKNOWN", "budget exhausted"))
        ):
            row.amount = visits
        return out

    def receive(self, key, out):
        # Matching fields, a same request_id, or even a valid proof are not
        # origin. The parent already owns the direct result for the real call.
        if type(key) is not object:
            return "MISBOUND", None
        row = self._pending.get(key)
        if row is None or type(out) is not Outcome or row.reply is not out:
            return "MISBOUND", None
        if row.received:
            return "DUPLICATE", None
        active = self._waiting is key
        published = out.published
        if row.amount is None:
            status = "HELD"
        elif not active:
            status = "RETIRED"
        elif out.status != "PUBLISHED" or type(published) is not Published:
            status = out.status
        else:
            snap, tip, epoch = self._co.current()
            # The underlying publish already independently checked the proof.
            # Re-check binding and current version before the local handoff,
            # not proof validity by a second (uncharged) search.
            fresh = (
                (snap.identity, tip, epoch) == row.pin
                and (out.tip, out.epoch) == (tip, epoch)
                and (published.tip, published.epoch) == (tip, epoch)
                and published.request_id == row.tx.request_id
                and published.answer.query == row.tx.query
            )
            status = "FORWARDED" if fresh else "STALE"
        if row.amount is not None:
            # In this serial probe, derive availability from the one held
            # amount. Closing it is the sole refund of the unused fraction.
            self._spent += row.amount
            row.held = 0
        row.received = True
        row.forwarded = status == "FORWARDED"
        if active:
            self._waiting = None
        return status, published if status == "FORWARDED" else None
