"""Fixed hand-derived state trace; no second owner or external delivery."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS, solve
from logistream.core.snapshot_txn import SnapshotStore, admit, raw, retract
from reproduction import aoe_ground_projection_dev as ground
from reproduction.snapshot_hme_receive_dev import CatchupSnapshotHandoff

Q = "ancestor(a,b)"
A, B = ("a", "b"), ("g", "h")
RAW = (raw(A, t=7), admit(A, 1, t=9), raw(B, t=10), admit(B, 3, t=11),
       retract(A, 1, t=20), admit(A, 1, t=21))


class CancelCrossTest(TestCase):
    def test_reissue_before_catchup(self):
        self.trace(catchup_before_receive=False)

    def test_reissue_catches_up_after_native_publish_before_handoff(self):
        self.trace(catchup_before_receive=True)

    def trace(self, *, catchup_before_receive):
        with (
            TemporaryDirectory() as d,
            patch.object(ground, "project", wraps=ground.project) as project,
            closing(SnapshotStore(Path(d) / "trace.sqlite")) as s,
        ):
            t0 = s.append(GENESIS, RAW[:4])
            self.assertEqual(s.stage("a", t0).status, "STAGED")
            a = s.publish("a", t0).snapshot
            h = CatchupSnapshotHandoff(s, t0, 12)

            def state(t, n, native, pub, balance, count):
                snapshot, records, observed = s.ledger.read(t)
                self.assertEqual((records, observed), (RAW[:n], t))
                self.assertEqual(h.versions(), (t, native, pub))
                self.assertEqual(solve(snapshot, t, Q).status,
                                 "NONDERIVED" if n == 5 else "VERIFIED")
                if pub[0] != a:
                    expected = ("NOT_IN_SNAPSHOT", None)
                elif n == 5:
                    expected = ("UNKNOWN", None)
                else:
                    expected = ("VERIFIED", "1")
                visible = s.answer(pub[0], Q, t)
                self.assertEqual(visible.status, expected[0])
                if expected[1]:
                    self.assertEqual(visible.detail, expected[1])
                self.assertEqual(h.balance(), balance)
                self.assertEqual(project.call_count, count)

            for pos, row in enumerate(RAW[:4], 1):
                self.assertEqual(h.deliver(pos, row), "applied")
                state(t0, 4, 0, (a, 1), (0, 0, 12), 0)
            with self.assertRaisesRegex(ValueError, "no remaining"):
                h.offer("same", 13, route="hme")
            state(t0, 4, 0, (a, 1), (0, 0, 12), 0)
            old_key = h.offer("same", 4, route="hme")
            state(t0, 4, 0, (a, 1), (0, 4, 8), 0)
            native_call = h._parent.call
            with patch.object(h._parent, "call", side_effect=lambda key: native_call(key, cancel_after_run=True)):
                old = h.call(old_key)
            self.assertEqual((old.status, dict(old.used)["rule_visits"], old.published),
                             ("CANCELLED", 2, None))
            state(t0, 4, 0, (a, 1), (0, 4, 8), 0)

            t1 = h.withdraw()
            state(t1, 5, 1, (a, 1), (0, 4, 8), 0)
            self.assertEqual(s.stage("b", t1).status, "STAGED")
            b = s.publish("b", t1).snapshot
            self.assertNotEqual(a, b)
            state(t1, 5, 1, (b, 2), (0, 4, 8), 0)
            t2 = h.readmit()
            # The withdrawn public snapshot has no proof even after raw readmission.
            state(t2, 6, 2, (b, 2), (0, 4, 8), 0)
            self.assertEqual(s.rollback(b, a).status, "COMMITTED")
            state(t2, 6, 2, (a, 3), (0, 4, 8), 0)
            self.assertEqual(h.deliver(6, RAW[5]), "gap")
            state(t2, 6, 2, (a, 3), (0, 4, 8), 0)
            self.assertEqual(h.receive(old_key, old), "RETIRED")
            state(t2, 6, 2, (a, 3), (2, 0, 10), 0)
            self.assertEqual(h.receive(old_key, old), "REJECTED")
            state(t2, 6, 2, (a, 3), (2, 0, 10), 0)

            small = h.offer("same", 1, route="hme")
            state(t2, 6, 2, (a, 3), (2, 1, 9), 0)
            self.assertEqual(h.receive(small, old), "REJECTED")
            low = h.call(small)
            state(t2, 6, 2, (a, 3), (2, 1, 9), 0)
            self.assertEqual((low.status, low.reason, dict(low.used)["rule_visits"]),
                             ("UNKNOWN", "budget exhausted", 1))
            self.assertEqual(h.receive(small, low), "RETIRED")
            state(t2, 6, 2, (a, 3), (3, 0, 9), 0)
            delayed_key = h.offer("same", 4, route="hme")
            delayed = h.call(delayed_key)
            self.assertEqual((delayed.status, delayed.tip, delayed.epoch,
                              dict(delayed.used)["rule_visits"]),
                             ("PUBLISHED", t2, 2, 2))
            _, stale_route = h.read_hme()
            self.assertEqual((stale_route.status, stale_route.candidate_used, stale_route.supports),
                             ("VERIFIED", False, (1,)))
            state(t2, 6, 2, (a, 3), (3, 4, 5), 0)
            self.assertEqual(h.receive(delayed_key, old), "REJECTED")
            state(t2, 6, 2, (a, 3), (3, 4, 5), 0)

            if not catchup_before_receive:
                self.assertEqual(h.receive(delayed_key, delayed), "RETIRED")
                state(t2, 6, 2, (a, 3), (5, 0, 7), 0)

            for pos in (5, 6):
                self.assertEqual(h.deliver(pos, RAW[pos-1]), "applied")
                state(t2, 6, 2, (a, 3), (3, 4, 5) if catchup_before_receive else (5, 0, 7), 0)
            _, route = h.read_hme()
            self.assertEqual((route.status, route.candidate_used, route.supports),
                             ("VERIFIED", True, (1,)))

            if catchup_before_receive:
                self.assertEqual(h.receive(delayed_key, delayed), "PROJECTED")
                state(t2, 6, 2, (a, 3), (5, 0, 7), 1)
            else:
                self.assertEqual(h.receive(delayed_key, delayed), "REJECTED")
                state(t2, 6, 2, (a, 3), (5, 0, 7), 0)
                key = h.offer("same", 4, route="hme")
                state(t2, 6, 2, (a, 3), (5, 4, 3), 0)
                fresh = h.call(key)
                self.assertEqual((fresh.status, fresh.tip, fresh.epoch,
                                  dict(fresh.used)["rule_visits"]), ("PUBLISHED", t2, 2, 2))
                self.assertEqual(h.receive(key, delayed), "REJECTED")
                self.assertEqual(h.receive(key, old), "REJECTED")
                state(t2, 6, 2, (a, 3), (5, 4, 3), 0)
                self.assertEqual(h.receive(key, fresh), "PROJECTED")
                self.assertEqual(h.receive(key, fresh), "REJECTED")
                state(t2, 6, 2, (a, 3), (7, 0, 5), 1)
            self.assertEqual(h.receive(delayed_key, delayed), "REJECTED")
            self.assertEqual(h.receive(old_key, old), "REJECTED")
            state(t2, 6, 2, (a, 3), (5, 0, 7) if catchup_before_receive else (7, 0, 5), 1)
            self.assertIs(project.call_args.args[0], s.ledger)
            self.assertEqual(project.call_args.args[1], t2)
