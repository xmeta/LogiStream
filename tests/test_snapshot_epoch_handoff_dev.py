"""Independent controls for real SnapshotStore and DirectParent handoffs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistream.core.ledger import GENESIS, solve
from logistream.core.reasoning_transaction import Coordinator
from logistream.core.snapshot_txn import SnapshotStore, admit, raw
from reproduction.aoe_direct_settlement_dev import DirectParent
from reproduction.snapshot_epoch_handoff_dev import SnapshotHandoff

QUERY = "ancestor(a,b)"
EDGE = ("a", "b")


class SnapshotEpochHandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = SnapshotStore(self.root / "source.sqlite")
        self.addCleanup(self.store.close)
        self.rows = (raw(EDGE), admit(EDGE, 1))
        self.tip = self.store.append(GENESIS, self.rows)
        self.s, self.t = self.publish("first"), self.publish("second")
        self.assertNotEqual(self.s, self.t)
        self.move(self.t, self.s)

    def publish(self, job):
        self.assertEqual(self.store.stage(job, self.tip).status, "STAGED")
        x = self.store.publish(job, self.tip)
        self.assertEqual(x.status, "COMMITTED")
        return x.snapshot

    def move(self, start, end):
        self.assertEqual(self.store.rollback(start, end).status, "COMMITTED")

    def call(self, parent, name):
        key = parent.offer(QUERY, name, 4)
        reply = parent.call(key)
        self.assertEqual(reply.status, "PUBLISHED")
        return key, reply

    def test_naked_route_misses_the_publication_round_trip(self):
        co = Coordinator(self.store.ledger, self.tip)
        exact = DirectParent(co, 12)
        k, out = self.call(exact, "old")
        old, epoch = self.store.current()
        before = self.store.answer(old, QUERY, self.tip)
        self.move(self.s, self.t)
        self.move(self.t, self.s)
        self.assertEqual(self.store.current(), (old, epoch + 2))
        self.assertEqual((co.tip, co.epoch), (self.tip, out.epoch))
        self.assertEqual(self.store.answer(old, QUERY, self.tip), before)
        self.assertEqual(exact.receive(k, out)[0], "FORWARDED")

    def test_one_move_and_no_move(self):
        p = SnapshotHandoff(self.store, self.tip, 12)
        k, out = self.call(p, "unmoved")
        self.assertEqual(p.receive(object(), out), ("REJECTED", None))
        self.assertEqual(p.balance(), (0, 4, 8))
        self.assertEqual(p.receive(k, out)[0], "FORWARDED")
        self.assertEqual(p.receive(k, out), ("REJECTED", None))
        self.assertEqual(p.balance(), (2, 0, 10))
        k, out = self.call(p, "moved")
        self.move(self.s, self.t)
        self.assertEqual(p.receive(k, out), ("RETIRED", None))
        self.assertEqual(p.balance(), (4, 0, 8))

    def test_round_trip_retires_old_then_real_replay_forwards_fresh(self):
        p = SnapshotHandoff(self.store, self.tip, 12)
        k, out = self.call(p, "old")
        self.move(self.s, self.t)
        self.move(self.t, self.s)
        self.assertEqual(p.receive(k, out), ("RETIRED", None))
        self.assertEqual(p.receive(k, out), ("REJECTED", None))
        self.assertEqual(p.balance(), (2, 0, 10))
        self.assertEqual(self.store.rebuild(self.s, self.tip).status, "COMMITTED")

        reference = SnapshotStore(self.root / "reference.sqlite")
        self.addCleanup(reference.close)
        tip = reference.append(GENESIS, self.rows)
        self.assertEqual(tip, self.tip)
        snap, rows, _ = reference.ledger.read(tip)
        self.assertEqual(rows, self.store.ledger.read(self.tip)[1])
        self.assertEqual(reference.stage("first", tip).status, "STAGED")
        built = reference.publish("first", tip)
        self.assertEqual(built.status, "COMMITTED")
        self.assertEqual(built.snapshot, self.s)
        expected = reference.answer(built.snapshot, QUERY, tip)
        self.assertEqual(expected.status, "VERIFIED")
        self.assertEqual(self.store.answer(self.s, QUERY, self.tip), expected)

        key, fresh = self.call(p, "fresh")
        self.assertIsNot(out, fresh)
        self.assertEqual(p.receive(key, out), ("REJECTED", None))
        status, published = p.receive(key, fresh)
        self.assertEqual(status, "FORWARDED")
        self.assertTrue(published.answer.recheck(snap, tip, QUERY))
        self.assertEqual(published.answer.proof, solve(snap, tip, QUERY).proof)
        self.assertEqual(p.receive(key, fresh), ("REJECTED", None))
        self.assertEqual(p.balance(), (4, 0, 8))

    def test_outstanding_offer_and_second_call_leave_the_ticket_intact(self):
        p = SnapshotHandoff(self.store, self.tip, 12)
        first = p.offer(QUERY, "first", 4)
        for already_called in (False, True):
            if already_called:
                answer = p.call(first)
            before = p.balance()
            with self.assertRaisesRegex(ValueError, "one outstanding"):
                p.offer(QUERY, "different", 4)
            self.assertEqual(p.balance(), before)
        with self.assertRaisesRegex(ValueError, "already called"):
            p.call(first)
        self.assertEqual(p.balance(), before)
        self.assertEqual(p.receive(first, answer)[0], "FORWARDED")
        self.assertEqual(p.balance(), (2, 0, 10))
        self.assertEqual(p.receive(first, answer), ("REJECTED", None))
        self.assertEqual(p.balance(), (2, 0, 10))

    def test_existing_parent_already_protects_its_single_wait(self):
        parent = DirectParent(Coordinator(self.store.ledger, self.tip), 12)
        first = parent.offer(QUERY, "first", 4)
        with self.assertRaisesRegex(ValueError, "one live receiver"):
            parent.offer(QUERY, "different", 4)
        answer = parent.call(first)
        with self.assertRaisesRegex(ValueError, "one live receiver"):
            parent.offer(QUERY, "different", 4)
        with self.assertRaisesRegex(ValueError, "one direct execution"):
            parent.call(first)
        self.assertEqual(parent.balance(), (0, 4, 8))
        self.assertEqual(parent.receive(first, answer)[0], "FORWARDED")
        self.assertEqual(parent.balance(), (2, 0, 10))
