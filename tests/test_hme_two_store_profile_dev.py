"""Nonempty candidate rows never widen the fixed HME profile."""
from pathlib import Path
import sqlite3
from unittest import TestCase
from unittest.mock import patch

from logistream.core.ledger import GENESIS, Ledger, Record, solve
from reproduction import hme_two_store_dev as dev


class TwoStoreProfileTests(TestCase):
    def test_nonempty_same_version_candidate_does_not_widen_profile(self):
        ledger = Ledger(":memory:")
        self.addCleanup(ledger.close)
        connect = sqlite3.connect
        with patch.object(Path, "mkdir"), patch.object(
            sqlite3, "connect", side_effect=lambda _path: connect(":memory:")
        ):
            router = dev.TwoStore(ledger, "unused-test-directory")
        self.addCleanup(router.close)
        candidate = router.db[router.shard("forward")]

        a, b = "parent(a,c)", "parent(c,b)"
        rows = (Record(a, "first", 1), Record(a, "gate", 2, "ADMIT", 1),
                Record(b, "second", 3), Record(b, "gate", 4, "ADMIT", 3))
        tip = ledger.append(GENESIS, rows)
        for exact_status, ids, encoded in (
            ("VERIFIED", (1, 3), "[1, 3]"),
            ("NONDERIVED", (1,), "[1]"),
        ):
            with self.subTest(exact_status=exact_status):
                if exact_status == "NONDERIVED":
                    tip = ledger.append(tip, (Record(b, "gate", 5, "RETRACT", 3),))
                snap, history, actual = ledger.read(tip)
                exact = solve(snap, actual, "ancestor(a,b)")
                self.assertEqual(exact.status, exact_status)
                if exact_status == "VERIFIED":
                    self.assertTrue(exact.recheck(snap, actual, "ancestor(a,b)"))
                key = router.key(tip, "forward")
                self.assertEqual((key.version.snapshot, key.version.watermark),
                                 (actual, len(history)))
                # Seed syntactically matching cache data; do not claim valid delivery.
                with candidate:
                    candidate.execute("INSERT OR REPLACE INTO projection VALUES (?,?,?,?,?)",
                                      (router.generation, key.role, len(history), actual, encoded))
                self.assertEqual(router._candidate(candidate, key.role, actual, len(history), ids), ids)
                previous = router._state(candidate)

                calls = [[], []]
                for db, seen in zip(router.db, calls):
                    db.set_trace_callback(seen.append)
                try:
                    self.assertEqual(router.read(tip, key, allowed=True, budget=2),
                                     ("UNKNOWN", False, ()))
                    self.assertEqual(calls, [[], []])
                finally:
                    for db in router.db:
                        db.set_trace_callback(None)
                self.assertEqual(router._state(candidate), previous)
