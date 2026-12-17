"""Limited, serial visibility controls through the real synthetic store."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS, solve
from logistream.core.snapshot_txn import SnapshotStore, admit, raw
from reproduction import aoe_ground_projection_dev as ground
from reproduction.snapshot_visibility_handoff_dev import VisibleSnapshotHandoff

QUERY = "ancestor(a,b)"
A, B = ("a", "b"), ("c", "d")
ROWS = (raw(A, t=7), admit(A, 1, t=9), raw(B, t=10), admit(B, 3, t=11))


class SnapshotVisibilityHandoffTests(TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name)
        self.store, self.tip, self.version = self.open("source", ROWS)
        self.receiver = VisibleSnapshotHandoff(self.store, self.tip, 40)

    def open(self, label, rows):
        store = SnapshotStore(self.path / label)
        self.addCleanup(store.close)
        tip = store.append(GENESIS, rows)
        return store, tip, self.publish(store, "fixed", tip)

    def publish(self, store, label, tip):
        self.assertEqual(store.stage(label, tip).status, "STAGED")
        published = store.publish(label, tip)
        self.assertEqual(published.status, "COMMITTED")
        return published.snapshot

    def test_committed_visibility_four_columns_with_independent_replay(self):
        baseline = self.store.current()
        policies = []
        retired = None
        cases = ((None, "VERIFIED", "PROJECTED", 1),
                 ((3, "other"), "VERIFIED", "PROJECTED", 1),
                 ((1, "other"), "UNKNOWN", "RETIRED", 0),
                 ((1, "public"), "VERIFIED", "PROJECTED", 1))
        with patch.object(ground, "project", wraps=ground.project) as projection:
            for j, (change, disposition, expected, calls) in enumerate(cases, 1):
                with self.subTest(column=j):
                    key = self.receiver.offer("q"+str(j), 4)
                    native = self.receiver.call(key)
                    self.assertEqual(native.status, "PUBLISHED")
                    if change:
                        self.store.policy("ACL", *change)
                        policies.append(change)
                    self.assertEqual(self.store.current(), baseline)
                    self.assertEqual(self.store.ledger.read(self.tip)[1:], (ROWS, self.tip))
                    # Read-only expectation is rebuilt using independent state,
                    # not substituted for the live original in the receiver.
                    ref, tip, version = self.open("replay"+str(j), ROWS)
                    for policy in policies:
                        ref.policy("ACL", *policy)
                    self.assertEqual((tip, version), (self.tip, self.version))
                    fresh = ref.answer(version, QUERY, tip, principal="public")
                    original = self.store.answer(self.version, QUERY, self.tip, principal="public")
                    self.assertEqual((fresh, original.status), (original, disposition))
                    if disposition == "VERIFIED":
                        self.assertEqual(original.detail, "1")
                    if expected == "RETIRED":
                        still_visible = self.store.answer(self.version, QUERY, self.tip, principal="other")
                        self.assertEqual((still_visible.status, still_visible.detail), ("VERIFIED", "1"))
                        self.assertEqual(ref.answer(version, QUERY, tip, principal="other"), still_visible)
                    if j == 4:
                        self.assertIsNotNone(retired)
                        balance = self.receiver.balance()
                        before_resend = projection.call_count
                        self.assertEqual(self.receiver.receive(*retired), "REJECTED")
                        self.assertEqual(self.receiver.balance(), balance)
                        self.assertEqual(projection.call_count, before_resend)
                    rs, _, _ = ref.ledger.read(tip)
                    self.assertEqual(solve(rs, tip, QUERY).proof, native.published.answer.proof)
                    before = projection.call_count
                    self.assertEqual(self.receiver.balance(), (2*(j-1), 4, 40-2*(j-1)-4))
                    self.assertEqual(self.receiver.receive(key, native), expected)
                    if expected == "RETIRED":
                        retired = (key, native)
                    self.assertEqual(projection.call_count-before, calls)
                    if calls:
                        self.assertIs(projection.call_args.args[0], self.store.ledger)
                    self.assertEqual(self.receiver.receive(key, native), "REJECTED")
                    self.assertEqual(projection.call_count-before, calls)
                    self.assertEqual(self.receiver.balance(), (2*j, 0, 40-2*j))

    def test_aba_and_foreign_or_repeat_do_not_project(self):
        second = self.publish(self.store, "another", self.tip)
        self.assertNotEqual(self.version, second)
        self.assertEqual(self.store.rollback(second, self.version).status, "COMMITTED")
        key = self.receiver.offer("live", 4)
        native = self.receiver.call(key)
        # A genuine receipt from an independent owner, not a forged object.
        other = VisibleSnapshotHandoff(self.store, self.tip, 40)
        foreign_key = other.offer("live", 4)
        foreign = other.call(foreign_key)
        self.assertIsNot(foreign, native)
        with patch.object(ground, "project", wraps=ground.project) as project:
            self.assertEqual(self.receiver.receive(key, foreign), "REJECTED")
            self.assertEqual(self.receiver.balance(), (0, 4, 36))
            start = self.store.current()
            self.assertEqual(self.store.rollback(self.version, second).status, "COMMITTED")
            self.assertEqual(self.store.rollback(second, self.version).status, "COMMITTED")
            self.assertEqual(self.store.current(), (start[0], start[1]+2))
            self.assertEqual(self.receiver.receive(key, native), "RETIRED")
            self.assertEqual(self.receiver.receive(key, native), "REJECTED")
            self.assertEqual(self.receiver.balance(), (2, 0, 38))
            project.assert_not_called()

    def test_duplicate_original_is_an_unbound_support_even_if_number_matches(self):
        store, tip, version = self.open("duplicate", ROWS + (raw(A, t=15),))
        self.assertEqual(store.answer(version, QUERY, tip, principal="public").detail, "1")
        receiver = VisibleSnapshotHandoff(store, tip, 40)
        key = receiver.offer("ambiguous", 4)
        reply = receiver.call(key)
        self.assertEqual(reply.status, "PUBLISHED")
        with patch.object(ground, "project", wraps=ground.project) as project:
            self.assertEqual(receiver.receive(key, reply), "RETIRED")
            self.assertEqual(receiver.balance(), (2, 0, 38))
            project.assert_not_called()

    def test_native_unknown_is_settled_but_never_projected(self):
        key = self.receiver.offer("low", 1)
        issued = self.receiver.call(key)
        self.assertEqual(issued.status, "UNKNOWN")
        with patch.object(ground, "project", wraps=ground.project) as project:
            self.assertEqual(self.receiver.receive(key, issued), "RETIRED")
            self.assertEqual(self.receiver.balance(), (1, 0, 39))
            project.assert_not_called()

    def test_wrong_original_id_and_project_refusal_are_separate(self):
        reversed_rows = (raw(B, t=1), admit(B, 1, t=2), raw(A, t=7), admit(A, 3, t=9))
        store, tip, version = self.open("misbound-original", reversed_rows)
        self.assertEqual(store.answer(version, QUERY, tip, principal="public").detail, "3")
        receiver = VisibleSnapshotHandoff(store, tip, 40)
        off = receiver.offer("off-id", 4)
        reply = receiver.call(off)
        self.assertEqual(reply.status, "PUBLISHED")
        with patch.object(ground, "project", return_value={"status": "UNKNOWN"}) as project:
            self.assertEqual(receiver.receive(off, reply), "RETIRED")
            self.assertEqual(receiver.balance(), (2, 0, 38))
            project.assert_not_called()
            key = self.receiver.offer("native-proof", 4)
            issued = self.receiver.call(key)
            self.assertEqual(self.receiver.receive(key, issued), "UNKNOWN")
            self.assertEqual(self.receiver.receive(key, issued), "REJECTED")
            self.assertEqual(self.receiver.balance(), (2, 0, 38))
            project.assert_called_once()

    def test_two_admitted_originals_with_only_selected_one_visible_are_ambiguous(self):
        rows = ROWS + (raw(A, t=15), admit(A, 5, t=16))
        store, tip, version = self.open("two-admitted", rows)
        receiver = VisibleSnapshotHandoff(store, tip, 40)
        key = receiver.offer("two-admitted", 4)
        issued = receiver.call(key)
        self.assertEqual(issued.status, "PUBLISHED")
        # Both originals remain admitted. Only the second original is hidden
        # from the fixed subject, while #99 selects the visible original 1.
        store.policy("ACL", 5, "other")
        answer = store.answer(version, QUERY, tip, principal="public")
        self.assertEqual((answer.status, answer.detail), ("VERIFIED", "1"))
        self.assertEqual(store.ledger.read(tip)[1:], (rows, tip))
        with patch.object(store, "answer", wraps=store.answer) as lookup, \
                patch.object(ground, "project", wraps=ground.project) as project:
            self.assertEqual(receiver.receive(key, issued), "RETIRED")
            # A matching #99 selected ID alone would have passed; ambiguity
            # must stop first, before consulting the #99 visibility answer.
            lookup.assert_not_called()
            project.assert_not_called()
            self.assertEqual(receiver.balance(), (2, 0, 38))
            self.assertEqual(receiver.receive(key, issued), "REJECTED")
            self.assertEqual(receiver.balance(), (2, 0, 38))
