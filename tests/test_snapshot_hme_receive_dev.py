"""One live ledger per trace; a hand-fixed prefix oracle is never a receipt source."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS, solve
from logistream.core.snapshot_txn import SnapshotStore, admit, raw
from reproduction import aoe_ground_projection_dev as ground
from reproduction.hme_catchup_dev import Reading
from reproduction.snapshot_hme_receive_dev import CatchupSnapshotHandoff

Q = "ancestor(a,b)"
A, B = ("a", "b"), ("g", "h")
PREFIX = (raw(A, t=7), admit(A, 1, t=9), raw(B, t=10), admit(B, 3, t=11))
# Full independent prefix oracle for the fixed raw stream. This is not the
# implementation's state or a different store. ID 3 is disconnected.
ORACLE = {
    4: ("VERIFIED", "VERIFIED", (1,)),
    5: ("NONDERIVED", "NOT_IN_SNAPSHOT", ()),
    6: ("VERIFIED", "VERIFIED", (1,)),
}


class SnapshotHMECatchupTests(TestCase):
    def publish(self, store, tip, name):
        self.assertEqual(store.stage(name, tip).status, "STAGED")
        out = store.publish(name, tip)
        self.assertEqual(out.status, "COMMITTED")
        return out.snapshot

    def assert_epoch(self, store, handoff, at, tip, native_epoch, publication, *, used):
        self.assertEqual(handoff.versions(), (tip, native_epoch, publication))
        snap, original, pinned_tip = store.ledger.read(tip)
        self.assertEqual((len(original), pinned_tip), (at, tip))
        exact, current_snapshot, supports = ORACLE[at]
        answer = solve(snap, tip, Q)
        self.assertEqual(answer.status, exact)
        if exact == "VERIFIED":
            self.assertTrue(answer.recheck(snap, tip, Q))
        visible = store.answer(publication[0], Q, tip, principal="public")
        self.assertEqual(visible.status, current_snapshot)
        if exact == "VERIFIED":
            self.assertEqual(visible.detail, "1")
        hme_address, read = handoff.read_hme()
        self.assertEqual((hme_address.version.snapshot, hme_address.version.watermark), (tip, at))
        self.assertEqual(read, Reading(exact, used, supports))

    def issue_receive(self, owner, label, route, expected, project, count, spent):
        key = owner.offer(label, 4, route=route)
        reply = owner.call(key)
        self.assertEqual(reply.status, "PUBLISHED")
        self.assertEqual(owner.balance(), (spent-2, 4, 40-spent-2))
        start = project.call_count
        self.assertEqual(owner.receive(key, reply), expected)
        self.assertEqual(owner.receive(key, reply), "REJECTED")
        self.assertEqual(project.call_count-start, count)
        self.assertEqual(owner.balance(), (spent, 0, 40-spent))
        return key, reply

    def run_trace(self, *, settle_after_catchup):
        with TemporaryDirectory() as directory, patch.object(ground, "project", wraps=ground.project) as project:
            store = SnapshotStore(Path(directory) / "trace.sqlite")
            try:
                t0 = store.append(GENESIS, PREFIX)
                p0 = self.publish(store, t0, "before")
                owner = CatchupSnapshotHandoff(store, t0, 40)
                for pos, rec in enumerate(PREFIX, 1):
                    self.assertEqual(owner.deliver(pos, rec), "applied")
                self.assert_epoch(store, owner, 4, t0, 0, (p0, 1), used=True)
                old_key = owner.offer("old", 4, route="hme")
                old = owner.call(old_key)
                self.assertEqual((old.status, old.tip, old.epoch), ("PUBLISHED", t0, 0))
                self.assertEqual(owner.balance(), (0, 4, 36))

                t1 = owner.withdraw()
                self.assertEqual(store.answer(p0, Q, t1, principal="public").status, "UNKNOWN")
                p1 = self.publish(store, t1, "withdrawn")
                self.assert_epoch(store, owner, 5, t1, 1, (p1, 2), used=False)
                t2 = owner.readmit()
                p2 = self.publish(store, t2, "readmitted")
                self.assert_epoch(store, owner, 6, t2, 2, (p2, 3), used=False)

                # Independently fixed old cut remains a historical outcome, not
                # a current publication. This prefix lookup does not model ACL history.
                hist, rows, historic_tip = store.ledger.read(t2, version=4)
                self.assertEqual((rows, historic_tip), (PREFIX, t0))
                self.assertEqual(solve(hist, t0, Q).status, "VERIFIED")
                _, source, _ = store.ledger.read(t2)
                if settle_after_catchup:
                    for pos in (5, 6):
                        self.assertEqual(owner.deliver(pos, source[pos-1]), "applied")
                    self.assert_epoch(store, owner, 6, t2, 2, (p2, 3), used=True)

                self.assertEqual(owner.receive(old_key, old), "RETIRED")
                self.assertEqual(owner.receive(old_key, old), "REJECTED")
                self.assertEqual(owner.balance(), (2, 0, 38))
                project.assert_not_called()

                if not settle_after_catchup:
                    # Same current #99/raw support, both strict answers VERIFIED:
                    # the degree of HME catch-up is the only selected-route difference.
                    self.issue_receive(owner, "hme-gap", "hme", "RETIRED", project, 0, 4)
                    self.issue_receive(owner, "strict-gap", "strict", "PROJECTED", project, 1, 6)
                    self.assertEqual(owner.deliver(6, source[5]), "gap")
                    self.assertEqual(owner.deliver(5, source[4]), "applied")
                    self.assertEqual(owner.deliver(6, source[5]), "applied")
                    self.assertEqual(owner.deliver(6, source[5]), "duplicate")

                self.assert_epoch(store, owner, 6, t2, 2, (p2, 3), used=True)
                spent = 4 if settle_after_catchup else 8
                self.issue_receive(owner, "hme-current", "hme", "PROJECTED", project, 1, spent)
                self.assertIs(project.call_args.args[0], store.ledger)
                self.assertEqual(project.call_args.args[1], t2)
                self.assertEqual(owner.receive(old_key, old), "REJECTED")
                self.assertEqual(owner.balance(), (spent, 0, 40-spent))
            finally:
                store.close()

    def test_gap_and_strict_are_distinct_after_same_value_reappears(self):
        self.run_trace(settle_after_catchup=False)

    def test_caught_up_hme_does_not_make_an_old_receipt_current(self):
        self.run_trace(settle_after_catchup=True)

    def test_hme_gap_duplicates_and_public_acl_never_grant_a_route(self):
        with TemporaryDirectory() as directory, patch.object(ground, "project", wraps=ground.project) as project:
            store = SnapshotStore(Path(directory) / "one.sqlite")
            try:
                tip = store.append(GENESIS, PREFIX)
                publication = self.publish(store, tip, "original")
                owner = CatchupSnapshotHandoff(store, tip, 40)
                self.assertEqual(owner.deliver(4, PREFIX[3]), "gap")
                self.assertEqual(owner.deliver(1, PREFIX[0]), "applied")
                self.assertEqual(owner.deliver(3, PREFIX[2]), "gap")
                self.assertEqual(owner.deliver(1, PREFIX[0]), "duplicate")
                self.assert_epoch(store, owner, 4, tip, 0, (publication, 1), used=False)
                self.issue_receive(owner, "missing", "hme", "RETIRED", project, 0, 2)

                for pos in (2, 3, 4):
                    self.assertEqual(owner.deliver(pos, PREFIX[pos-1]), "applied")
                key = owner.offer("while-visible", 4, route="hme")
                reply = owner.call(key)
                store.policy("ACL", 1, "other")
                self.assertEqual(owner.versions(), (tip, 0, (publication, 1)))
                self.assertEqual(owner.read_hme()[1], Reading("VERIFIED", True, (1,)))
                self.assertEqual(store.answer(publication, Q, tip, principal="public").status, "UNKNOWN")
                other = store.answer(publication, Q, tip, principal="other")
                self.assertEqual((other.status, other.detail), ("VERIFIED", "1"))
                self.assertEqual(owner.receive(key, reply), "RETIRED")
                project.assert_not_called()
                self.assertEqual(owner.balance(), (4, 0, 36))
                store.policy("ACL", 1, "public")
                self.assertEqual(owner.receive(key, reply), "REJECTED")
                self.assertEqual(owner.balance(), (4, 0, 36))
                project.assert_not_called()
                self.issue_receive(owner, "public-again", "hme", "PROJECTED", project, 1, 6)
            finally:
                store.close()

    def test_disconnected_undelivered_tail_is_safe_for_this_read_only(self):
        with TemporaryDirectory() as directory, patch.object(ground, "project", wraps=ground.project) as project:
            store = SnapshotStore(Path(directory) / "one.sqlite")
            try:
                tip = store.append(GENESIS, PREFIX)
                publication = self.publish(store, tip, "original")
                owner = CatchupSnapshotHandoff(store, tip, 40)
                for pos in (1, 2):
                    self.assertEqual(owner.deliver(pos, PREFIX[pos-1]), "applied")
                # Positions 3 and 4 concern only the fixed disconnected atom.
                self.assertEqual(owner.deliver(4, PREFIX[3]), "gap")
                self.assert_epoch(store, owner, 4, tip, 0, (publication, 1), used=True)
                self.issue_receive(owner, "unrelated-tail", "hme", "PROJECTED", project, 1, 2)
                # The actual read/receive does not apply or skip those deliveries.
                self.assertEqual(owner.deliver(4, PREFIX[3]), "gap")
                self.assertEqual(owner.deliver(3, PREFIX[2]), "applied")
                self.assertEqual(owner.deliver(4, PREFIX[3]), "applied")
                self.assertEqual(owner.deliver(4, PREFIX[3]), "duplicate")
            finally:
                store.close()
