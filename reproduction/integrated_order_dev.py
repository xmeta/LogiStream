"""#358 random-order trace over raw correction, AMC publication, HME and AOE settlement.

One synthetic SQLite store, one serial caller and the existing
CatchupSnapshotHandoff (#381/#385/#389/#392) are the system under test. A seed
chooses the order of raw withdrawal and re-admission, snapshot publication and
rollback, HME deliveries, offers, native calls (optionally cancelled after the
run) and receipts, including stale and repeated receipts.

``Reference`` is an independent pure state machine. It never reads the store,
receiver, HME catch-up or native outcomes; it derives every expected result
from the action list and the fixed profile constants below. A mismatch is
reported with the seed and the step index so that the trace can be replayed.

Development control only: no concurrency, no restart, no GKR/PGEM bridge, no
performance or resource claim. Amounts are logical rule visits.
"""
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import Outcome, SnapshotStore, admit, raw
from reproduction import aoe_ground_projection_dev as ground
from reproduction.aoe_direct_settlement_dev import DirectParent
from reproduction.hme_catchup_dev import Reading
from reproduction.snapshot_epoch_handoff_dev import SnapshotHandoff
from reproduction.snapshot_hme_receive_dev import CatchupSnapshotHandoff

A, B = ("a", "b"), ("g", "h")
INITIAL = (raw(A, t=7), admit(A, 1, t=9), raw(B, t=10), admit(B, 3, t=11))
A_RELATED = (True, True, False, False)  # raw text parent(a,b) at positions 1..4
CEILING = 60
REQUESTS = ("r0", "r1", "r2")
STEPS = 60
# Fixed native profile for ancestor(a,b) on this four-record history
# (measured once by hand, then pinned): a derivable query visits 2 rules, an
# underivable one exhausts any allowance, and allowance 1 always exhausts.
DERIVE_COST = 2
# Fixed before the confirmatory run (Issue #524); development used seeds 1-200.
SEEDS = range(358000, 358500)
REASONS = ("projected", "not-published", "publication-moved", "raw-corrected",
           "support-not-visible", "hme-behind")
KINDS = ("correct", "publish", "rollback", "deliver", "offer", "call", "receive")
WEIGHTS = (1, 1, 1, 3, 3, 3, 4)


@dataclass
class _Live:
    request: str
    allowance: int
    route: str
    pin_active: bool
    pin_version: int
    publication: int
    key: int
    reply: tuple | None = None  # (status, cost, version) once called


@dataclass
class Reference:
    """Expected observations from the action list only."""

    a_related: list = field(default_factory=lambda: list(A_RELATED))
    active: bool = True
    native: int = 0          # coordinator epoch: one step per withdrawal/re-admission
    snapshots: list = field(default_factory=lambda: [True])  # snapshot -> contains A support
    current: int = 0
    publication: int = 1     # pointer epoch
    cursor: int = 0
    spent: int = 0
    held: int = 0
    forwarded: set = field(default_factory=set)
    live: _Live | None = None
    keys: int = 0
    replies: dict = field(default_factory=dict)  # key -> called reply
    projected: int = 0
    reasons: list = field(default_factory=list)  # one per settled receipt

    def balance(self):
        return self.spent, self.held, CEILING - self.spent - self.held

    def correct(self):
        status = "RETRACT" if self.active else "ADMIT"
        self.a_related.append(True)
        self.active = not self.active
        self.native += 1
        return f"{status}:{len(self.a_related)}"

    def publish(self):
        self.snapshots.append(self.active)
        self.current = len(self.snapshots) - 1
        self.publication += 1
        return "COMMITTED"

    def rollback(self, target):
        # Rolling back to the current snapshot still moves the pointer epoch.
        self.current = target
        self.publication += 1
        return "COMMITTED"

    def deliver(self, position, wrong):
        if wrong or position > len(self.a_related):
            return "rejected"
        if position <= self.cursor:
            return "duplicate"
        if position != self.cursor + 1:
            return "gap"
        self.cursor = position
        return "applied"

    def hme_caught_up(self):
        last = max(i for i, related in enumerate(self.a_related, 1) if related)
        return self.active and self.cursor >= last

    def offer(self, request, allowance, route):
        if self.live is not None:
            return "error:outstanding"
        if allowance > self.balance()[2]:
            return "error:allowance"
        if request in self.forwarded:
            return "error:forwarded"
        self.keys += 1
        self.live = _Live(request, allowance, route, self.active, self.native,
                          self.publication, self.keys)
        self.held += allowance
        return "offered"

    def call(self, key, cancel):
        live = self.live
        if live is None or key != live.key or live.reply is not None:
            return "error:call"
        if not live.pin_active:
            reply = ("UNKNOWN", live.allowance, live.pin_version)
        elif live.allowance < DERIVE_COST:
            reply = ("UNKNOWN", live.allowance, live.pin_version)
        elif cancel:
            reply = ("CANCELLED", DERIVE_COST, live.pin_version)
        elif self.native != live.pin_version:
            reply = ("STALE", DERIVE_COST, live.pin_version)
        else:
            reply = ("PUBLISHED", DERIVE_COST, live.pin_version)
        live.reply = reply
        self.replies[key] = reply
        return reply[0]

    def receive(self, key, reply_of):
        live = self.live
        if live is None or key != live.key or reply_of != key or live.reply is None:
            return "REJECTED"
        status, cost, version = live.reply
        if status != "PUBLISHED":
            reason = "not-published"
        elif self.publication != live.publication:
            reason = "publication-moved"
        elif version != self.native:
            reason = "raw-corrected"
        elif not (self.snapshots[self.current] and self.active):
            reason = "support-not-visible"
        elif live.route == "hme" and not self.hme_caught_up():
            reason = "hme-behind"
        else:
            reason = None
        visible = reason is None
        self.reasons.append(reason or "projected")
        self.spent += cost
        self.held -= live.allowance
        self.live = None
        if visible:
            self.forwarded.add(live.request)
            self.projected += 1
            return "PROJECTED"
        return "RETIRED"


def actions(seed, steps=STEPS):
    """Draw a fixed action list. Arguments may be invalid on purpose.

    A delivery is an offset from the next undelivered position. The replay
    resolves it with the reference cursor, which depends only on earlier
    actions, so the list stays a pure function of the seed.
    """
    rng = Random(seed)
    out = []
    for _ in range(steps):
        kind = rng.choices(KINDS, WEIGHTS)[0]
        if kind == "rollback":
            out.append((kind, rng.randrange(8)))
        elif kind == "deliver":
            # Offset from the next undelivered position, resolved at replay.
            out.append((kind, rng.choice((-1, 0, 0, 0, 0, 1, 2)), rng.randrange(8) == 0))
        elif kind == "offer":
            # Reuse a shared request id half of the time, otherwise a fresh one.
            request = rng.choice(REQUESTS) if rng.randrange(2) else f"q{len(out)}"
            out.append((kind, request, rng.randrange(1, 6), rng.choice(("strict", "hme"))))
        elif kind == "call":
            out.append((kind, rng.randrange(5) == 0, rng.randrange(5) == 0))
        elif kind == "receive":
            out.append((kind, rng.choice((0, 0, 0, 0, 1, 2, 3))))
        else:
            out.append((kind,))
    return out


def _error(exc):
    text = str(exc)
    for needle, name in (("one outstanding", "outstanding"), ("no remaining", "allowance"),
                         ("already forwarded", "forwarded"), ("live receiver", "call"),
                         ("already called", "call"), ("invalid live call", "call")):
        if needle in text:
            return "error:" + name
    raise exc


def run(seed, steps=STEPS, plan=None):
    """Replay one seed; return (rows, mismatch, reference).

    rows hold (step, action, observed). The reference is returned for its
    settled-receipt reasons, which only label coverage.
    """
    plan = actions(seed, steps) if plan is None else list(plan)
    ref = Reference()
    rows = []
    with (TemporaryDirectory() as d,
          patch.object(ground, "project", wraps=ground.project) as project,
          closing(SnapshotStore(Path(d) / "trace.sqlite")) as store):
        tip = store.append(GENESIS, INITIAL)
        store.stage("s0", tip)
        snapshots = [store.publish("s0", tip).snapshot]
        h = CatchupSnapshotHandoff(store, tip, CEILING)
        keys = {}      # reference key number -> real key
        replies = {}   # reference key number -> real reply
        history = list(INITIAL)
        for step, action in enumerate(plan):
            kind = action[0]
            if kind == "correct":
                # Read the actual appended record; do not assume the operation.
                new_tip = h.readmit() if not ref.active else h.withdraw()
                history = list(store.ledger.read(new_tip)[1])
                last = history[-1]
                got = (f"{last.status}:{len(history)}"
                       if (last.raw, last.ref) == ("parent(a,b)", 1) else f"other:{last.raw}")
                want = ref.correct()
            elif kind == "publish":
                current_tip = h.versions()[0]
                store.stage(f"s{len(snapshots)}", current_tip)
                out = store.publish(f"s{len(snapshots)}", current_tip)
                snapshots.append(out.snapshot)
                got, want = out.status, ref.publish()
            elif kind == "rollback":
                target = action[1] % len(snapshots)
                got = store.rollback(store.current()[0], snapshots[target]).status
                want = ref.rollback(target)
            elif kind == "deliver":
                _, offset, wrong = action
                position = max(1, ref.cursor + 1 + offset)
                if position <= len(history):
                    record = history[position - 1]
                    if wrong:
                        record = history[position % len(history)] if len(history) > 1 else record
                        wrong = record != history[position - 1]
                else:
                    record = history[-1]
                got, want = h.deliver(position, record), ref.deliver(position, wrong)
            elif kind == "offer":
                _, request, allowance, route = action
                try:
                    key = h.offer(request, allowance, route=route)
                    got = "offered"
                except ValueError as exc:
                    got = _error(exc)
                want = ref.offer(request, allowance, route)
                if got == "offered":
                    keys[ref.keys] = key
            elif kind == "call":
                _, cancel, stale = action
                number = (ref.keys - 1) if stale else ref.keys
                key = keys.get(number)
                try:
                    if key is None:
                        raise ValueError("not the live receiver")
                    if cancel:
                        native = h._parent.call
                        with patch.object(h._parent, "call",
                                          side_effect=lambda k: native(k, cancel_after_run=True)):
                            reply = h.call(key)
                    else:
                        reply = h.call(key)
                    replies[number] = reply
                    got = reply.status
                except ValueError as exc:
                    got = _error(exc)
                want = ref.call(number, cancel)
                if got == want and number in ref.replies and number in replies:
                    cost = dict(replies[number].used).get("rule_visits")
                    if cost != ref.replies[number][1]:
                        got = f"{got}:cost{cost}"
            else:
                choice = action[1]
                live_number = ref.keys
                if choice == 0:      # the live key with its own reply
                    number, reply_of = live_number, live_number
                elif choice == 1:    # the live key with the previous reply
                    number, reply_of = live_number, live_number - 1
                elif choice == 2:    # the previous key with its own reply (late/repeat)
                    number, reply_of = live_number - 1, live_number - 1
                else:                # repeat the most recent receipt
                    number, reply_of = live_number, live_number
                key, reply = keys.get(number), replies.get(reply_of)
                got = h.receive(key, reply) if key is not None else "REJECTED"
                want = ref.receive(number, reply_of)
            observed = (got, h.balance(), h.versions()[1], store.current()[1], project.call_count)
            expected = (want, ref.balance(), ref.native, ref.publication, ref.projected)
            rows.append((step, action, observed))
            if observed != expected:
                return rows, {"seed": seed, "step": step, "action": action,
                              "observed": observed, "expected": expected}, ref
            spent, held, available = observed[1]
            if spent + held + available != CEILING or min(observed[1]) < 0:
                return rows, {"seed": seed, "step": step, "action": action,
                              "observed": observed, "expected": "balance invariant"}, ref
    return rows, None, ref


def _hme_always_caught_up():
    original = CatchupSnapshotHandoff.read_hme

    def read_hme(self):
        current, reading = original(self)
        if reading.status == "VERIFIED":
            reading = Reading(reading.status, True, (1,))
        return current, reading

    return patch.object(CatchupSnapshotHandoff, "read_hme", read_hme)


def _answer_always_visible():
    def answer(self, snapshot, text, tip, principal="public"):
        return Outcome("VERIFIED", "1", snapshot)

    return patch.object(SnapshotStore, "answer", answer)


# Each removes one guard from the system under test; the oracle should notice.
MUTATIONS = {
    "hme-guard-removed": _hme_always_caught_up,
    "retire-ignored": lambda: patch.object(DirectParent, "retire", lambda self, key: None),
    "visibility-guard-removed": _answer_always_visible,
    "key-binding-relaxed": lambda: patch.object(
        SnapshotHandoff, "_matches", lambda self, key, reply: key is not None and reply is not None),
}


def probe(seed, mutation):
    """Run one seed under a mutation.

    Returns ("mismatch", report) when the oracle sees a contract difference,
    ("error", text) when the run itself raised, or ("clean", None). An error is
    never counted as detection: it can come from a broken patch or harness.
    """
    with MUTATIONS[mutation]():
        try:
            _, mismatch, _ = run(seed)
        except Exception as exc:  # noqa: BLE001 - reported separately, not as detection
            return "error", f"{type(exc).__name__}: {exc}"
    return ("mismatch", mismatch) if mismatch else ("clean", None)
