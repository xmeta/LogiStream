"""Fixed parent(a,b) bridge: test-only, same live owner, no history import."""
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from logistream.core import gkr, gkr_replay
from logistream.core.ledger import GENESIS, Ledger, Record, solve
from logistream.core.snapshot_txn import SnapshotStore
from reproduction import aoe_ground_projection_dev as ground
from reproduction.hme_catchup_dev import Reading
from reproduction.snapshot_hme_receive_dev import CatchupSnapshotHandoff

MON, TUE, WED = (date(2026, 12, d) for d in (14, 15, 16))
ATOM = "parent(a,b)"
ASK = "ancestor(a,b)"
QUERY = gkr.Query("a", "parent_b", MON, WED, gkr.Context("UTC"))
EVENTS = (
    Record(ATOM, "fixture", 7), Record(ATOM, "operator", 9, "ADMIT", 1),
    Record(ATOM, "operator", 9, "RETRACT", 1), Record(ATOM, "operator", 9, "ADMIT", 1),
)

@dataclass(frozen=True)
class Annotation:
    cut: int
    known: date
    valid: date | None
    evidence: str
    trust: str


SIDE = (Annotation(2, WED, MON, "fixture-first", "Reported"),
        Annotation(3, WED, None, "fixture-cancel", "Reported"),
        Annotation(4, WED, MON, "fixture-new", "Observed"))

def evaluate_cut(owner, ledger, head, cut, expected_tip, annotations, query):
    if type(ledger) is not Ledger or owner is not ledger or query != QUERY:
        raise ValueError("owner/query boundary")
    if type(cut) is not int or not 1 <= cut <= len(EVENTS):
        raise ValueError("prefix cut boundary")
    full, rows, actual_tip = ledger.read(head)
    if rows != EVENTS or actual_tip != head:
        raise ValueError("fixed history boundary")
    snap, prefix, pt = ledger.read(head, version=cut)
    if pt != expected_tip or prefix != EVENTS[:cut]:
        raise ValueError("prefix binding")
    if type(annotations) is not tuple or len(annotations) != 3:
        raise ValueError("missing sidecar")
    seen = set()
    for a in annotations:
        if (type(a) is not Annotation or type(a.cut) is not int or a.cut not in (2, 3, 4)
                or a.cut in seen or type(a.known) is not date or a.known != WED
                or (type(a.valid) is not date if a.cut != 3 else a.valid is not None)
                or type(a.evidence) is not str or not a.evidence
                or a.trust not in ("Reported", "Observed")):
            raise ValueError("bad sidecar")
        seen.add(a.cut)
    # The owner supplies dates, source, trust and cut. Raw acquired is not used
    # to compute dates; it still participates in exact history comparison.
    schema = {a.cut:a for a in annotations}
    store = gkr.Store()
    for i in range(2, cut+1):
        a=schema[i]
        if i == 3:
            record = gkr.Retraction("r3", "a", a.known, "UTC", a.evidence, a.trust, "raw1-admit2")
        else:
            record = gkr.Fact(f"raw1-admit{i}", "a", a.known, "UTC", a.evidence, a.trust,
                            "parent_b", True, a.valid)
        store.append(record)
    native = solve(snap, pt, ASK)
    # Compare positive eligibility only. Never identify the negative statuses.
    native_positive = native.status == "VERIFIED" and native.recheck(snap, pt, ASK)
    mark = gkr_replay.pin(store)
    bound = gkr_replay.bind(store, mark, query, 50)
    value = gkr_replay.replay(store, mark, query, 50, bound)
    if value is None:
        raise ValueError("replay mismatch")
    accepted = native_positive and value.status == "VALUE" and value.value is True
    return native.status, accepted, value, store, mark, bound

class FiniteBridge(unittest.TestCase):
    def setUp(self):
        self.ledger=Ledger(":memory:")
        self.addCleanup(self.ledger.close)
        self.tips=[]
        tip=GENESIS
        for e in EVENTS:
            tip=self.ledger.append(tip,[e]); self.tips.append(tip)
    def cut(self, i, side=SIDE):
        return evaluate_cut(
            self.ledger, self.ledger, self.tips[-1], i, self.tips[i - 1], side, QUERY
        )
    def test_hand_oracle(self):
        for i, ns, ok, gkrstatus, deps, trust in (
            (1, "NONDERIVED", False, "UNKNOWN", (), "Unknown"),
            (2, "VERIFIED", True, "VALUE", ("raw1-admit2",), "Reported"),
            (3, "NONDERIVED", False, "UNKNOWN", ("r3",), "Unknown"),
            (4, "VERIFIED", True, "VALUE", ("r3", "raw1-admit4"), "Reported"),
        ):
            n, accepted, r, *_=self.cut(i)
            self.assertEqual(
                (n, accepted, r.status, r.deps, r.trust),
                (ns, ok, gkrstatus, deps, trust),
            )
    def test_wrong_binding_and_date(self):
        moved = (replace(SIDE[0], valid=TUE), *SIDE[1:])
        native_status, accepted, answer, store, *_ = self.cut(2, moved)
        self.assertEqual((native_status, accepted), ("VERIFIED", False))
        self.assertEqual(answer.status, "UNKNOWN")
        self.assertEqual(answer.reason, "no parent_b known for 2026-12-14")
        self.assertEqual(answer.deps, ())
        self.assertEqual(
            [(r.rid, r.evidence) for r in store.log],
            [("raw1-admit2", "fixture-first")],
        )
        for side in (SIDE[1:], (replace(SIDE[0], valid=datetime(2026, 12, 14)), *SIDE[1:])):
            with self.assertRaisesRegex(ValueError, "sidecar"): self.cut(2, side)
        for other, cut, tip, q in ((object(), 2, self.tips[1], QUERY),
                                   (self.ledger, 4, self.tips[1], QUERY),
                                   (self.ledger, 2, self.tips[1], replace(QUERY, t_known=TUE))):
            with self.assertRaises(ValueError):
                evaluate_cut(other, self.ledger, self.tips[-1], cut, tip, SIDE, q)
    def test_same_tip_another_owner_and_same_value_other_evidence(self):
        other = Ledger(":memory:")
        self.addCleanup(other.close)
        t = GENESIS
        for e in EVENTS:
            t = other.append(t,[e])
        self.assertEqual(t, self.tips[-1])
        with self.assertRaisesRegex(ValueError, "owner"):
            evaluate_cut(self.ledger, other, t, 4, self.tips[3], SIDE, QUERY)
        _, _, before, bs, *_ = self.cut(2)
        _, _, after, cs, *_ = self.cut(4)
        self.assertIs(before.value, after.value)
        self.assertEqual([(r.rid, r.evidence, r.status) for r in bs.log],
                         [("raw1-admit2", "fixture-first", "Reported")])
        self.assertEqual([(r.rid, r.evidence, r.status) for r in cs.log],
                         [("raw1-admit2", "fixture-first", "Reported"),
                          ("r3", "fixture-cancel", "Reported"),
                          ("raw1-admit4", "fixture-new", "Observed")])

    def test_same_day_prefix_replay_not_interchangeable(self):
        _, _, _, original, oldpin, oldbound=self.cut(2)
        _, _, _, current, _, _=self.cut(4)
        self.assertIsNotNone(gkr_replay.replay(original, oldpin, QUERY, 50, oldbound))
        self.assertIsNone(gkr_replay.replay(current, oldpin, QUERY, 50, oldbound))

    def test_same_store_same_day_changes_invalidate_old_tickets(self):
        # Keep the very same Store; records at longer prefixes come from
        # the normal projection, not from a mock evaluator or ticket.
        _, _, initial, live, oldpin, oldbound=self.cut(2)
        self.assertEqual(gkr_replay.replay(live, oldpin, QUERY, 50, oldbound), initial)
        self.assertEqual(initial.deps, ("raw1-admit2",))
        _, _, expected_middle, middle_source, *_=self.cut(3)
        live.append(middle_source.log[-1])
        self.assertIsNone(gkr_replay.replay(live, oldpin, QUERY, 50, oldbound))
        middle_pin=gkr_replay.pin(live)
        middle_bound=gkr_replay.bind(live, middle_pin, QUERY, 50)
        middle=gkr_replay.replay(live, middle_pin, QUERY, 50, middle_bound)
        self.assertEqual(middle, expected_middle)
        self.assertEqual((middle.status, middle.deps), ("UNKNOWN", ("r3",)))
        _, _, expected_now, now_source, *_=self.cut(4)
        live.append(now_source.log[-1])
        self.assertIsNone(gkr_replay.replay(live, middle_pin, QUERY, 50, middle_bound))
        self.assertIsNone(gkr_replay.replay(live, oldpin, QUERY, 50, oldbound))
        now_pin=gkr_replay.pin(live)
        now_bound=gkr_replay.bind(live, now_pin, QUERY, 50)
        now=gkr_replay.replay(live, now_pin, QUERY, 50, now_bound)
        self.assertEqual(now, expected_now)
        self.assertIs(initial.value, now.value)
        self.assertEqual(now.deps, ("r3", "raw1-admit4"))


class FiniteReceiptBridge(unittest.TestCase):
    def test_current_receipt_only_projects_after_both_existing_and_gkr_checks(self):
        cases = (
            ("both current", MON, True, "PROJECTED", 1),
            ("only existing route current", TUE, True, "RETIRED", 0),
            ("HME delivery gap", MON, False, "RETIRED", 0),
        )
        with TemporaryDirectory() as directory:
            store = SnapshotStore(Path(directory) / "bridge.sqlite")
            try:
                head = store.append(GENESIS, EVENTS)
                self.assertEqual(store.stage("re-admitted", head).status, "STAGED")
                publication = store.publish("re-admitted", head)
                self.assertEqual(publication.status, "COMMITTED")
                ledger = store.ledger
                snapshot, rows, actual_tip = ledger.read(head)
                self.assertEqual((rows, actual_tip), (EVENTS, head))
                strict = solve(snapshot, actual_tip, ASK)
                self.assertTrue(strict.recheck(snapshot, actual_tip, ASK))
                visible = store.answer(publication.snapshot, ASK, head, principal="public")
                self.assertEqual((visible.status, visible.detail), ("VERIFIED", "1"))

                def handoff(annotations, seen):
                    class TestOnlyHandoff(CatchupSnapshotHandoff):
                        def _visible_tip(self, reply):
                            visible_tip = super()._visible_tip(reply)
                            if visible_tip is None:
                                return None
                            outcome = evaluate_cut(
                                ledger, self._store.ledger, head, 4,
                                visible_tip, annotations, QUERY,
                            )
                            seen.append(outcome[:3])
                            return visible_tip if outcome[1] else None

                    return TestOnlyHandoff(store, head, 12)

                for label, valid, delivered, expected, calls in cases:
                    with self.subTest(label=label):
                        side = (*SIDE[:2], replace(SIDE[2], valid=valid))
                        seen = []
                        owner = handoff(side, seen)
                        for position, row in enumerate(EVENTS[:4 if delivered else 3], 1):
                            self.assertEqual(owner.deliver(position, row), "applied")
                        self.assertEqual(owner.read_hme()[1], Reading("VERIFIED", delivered, (1,)))
                        key = owner.offer("fixed-parent", 4, route="hme")
                        reply = owner.call(key)
                        self.assertEqual(
                            (reply.status, reply.tip, dict(reply.used)["rule_visits"]),
                            ("PUBLISHED", head, 2),
                        )
                        self.assertEqual(owner.balance(), (0, 4, 8))
                        with patch.object(ground, "project", wraps=ground.project) as projection:
                            self.assertEqual(owner.receive(key, reply), expected)
                            self.assertEqual(owner.receive(key, reply), "REJECTED")
                            self.assertEqual(owner.balance(), (2, 0, 10))
                            self.assertEqual(projection.call_count, calls)
                            if calls:
                                self.assertIs(projection.call_args.args[0], ledger)
                                self.assertEqual(projection.call_args.args[1], head)
                        if not delivered:
                            self.assertEqual(seen, [])
                            continue
                        self.assertEqual(len(seen), 1)
                        native, accepted, result = seen[0]
                        self.assertEqual((native, accepted), ("VERIFIED", valid == MON))
                        if valid == MON:
                            self.assertIs(result.value, True)
                            self.assertEqual(
                                (result.status, result.deps),
                                ("VALUE", ("r3", "raw1-admit4")),
                            )
                        else:
                            self.assertEqual(
                                (result.status, result.reason, result.deps),
                                ("UNKNOWN", "no parent_b known for 2026-12-14", ("r3",)),
                            )
            finally:
                store.close()
