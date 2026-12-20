from pathlib import Path
import unittest
from unittest.mock import patch

from logistream.core.amc import Budget, Usage
from logistream.core.ledger import GENESIS
from logistream.core.snapshot_txn import SnapshotStore, raw
from reproduction import amc_schedule_dev as dev


class ScheduleTests(unittest.TestCase):
    def test_deadline_and_receipt_hold_independently_of_retained_spend(self):
        # Real in-memory SQLite. No body directory is needed for preflight.
        with patch.object(Path, "mkdir"):
            store = SnapshotStore(":memory:")
        self.addCleanup(store.close)

        original = next(dev.batches())
        tip = store.append(GENESIS, original)
        _, events, digest = store.ledger.read(tip)
        expected = digest, len(events)
        cap = Budget(2, 1, 1)
        charges = ((8, 1),)

        def check(observed, before, at):
            for now, wanted in ((9, before), (10, at)):
                with self.subTest(now=now, observed=observed):
                    # The charge at 8 is retained in both (now - 3, now] windows.
                    spent = Usage(sum(n for t, n in charges if now - 3 < t <= now), 0, 0)
                    args = dict(now=now, deadline=10, expected_raw=expected,
                                observed_raw=observed, spent=spent, budget=cap)
                    self.assertEqual(dev._preflight(extra=Usage(1, 0, 0), **args), wanted)
                    self.assertEqual(dev._preflight(extra=Usage(2, 0, 0), **args),
                                     wanted | {"budget"})

        check(expected, set(), {"deadline"})
        # One unadmitted report moves the exact tip without changing active facts.
        latest = store.append(tip, (raw(("b", "d"), "late", 8),))
        state, records, live = store.ledger.read(latest)
        self.assertEqual(state.facts, {("parent", "a", "b"), ("parent", "b", "c")})
        self.assertEqual(len(records), len(original) + 1)
        self.assertNotEqual(live, digest)
        check((live, len(records)), {"source moved"}, {"deadline", "source moved"})
        check(None, {"source unavailable"}, {"deadline", "source unavailable"})

        self.assertEqual(store.current(), ("", 0))
        for table in ("staged", "snapshots", "pointer_log"):
            self.assertEqual(store.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (0,))
        self.assertEqual(store.ledger.read(latest, len(original))[1:], (original, digest))
        self.assertEqual(store.ledger.read(latest)[1:], (records, live))

    def test_event_rows(self):
        reports = dev.run()
        self.assertEqual([(r["policy"], r["width"]) for r in reports],
                         [(p, q) for q in (12, 64) for p in ("periodic", "threshold")])
        for r in reports:
            periodic = r["policy"] == "periodic"
            published = (4, 5, 7) if periodic else (4, 7)
            online = 7 if periodic else 5
            self.assertEqual(r["online"], [4] if periodic else [3])
            self.assertEqual(r["publications"], len(published))
            self.assertEqual(r["questions"], 5 * r["width"])
            self.assertEqual(r["failures"], [])
            # Independent count from the five hand-specified prefix lengths.
            self.assertEqual(r["event_rows"], dict(
                ingest=0 + 4 + 5, consolidate=4 * sum(published),
                query=(4 + 4 + 5 + 7 + 7 - online) * r["width"] + online,
                rebuild=7 * len(published), retention=7 * 5))

    def test_same_truncated_schedule_cannot_shrink_all_denominators(self):
        batches = tuple(dev.batches())
        self.assertEqual((len(batches), batches[-1]), (5, ()))
        with patch.object(dev, "batches", side_effect=lambda: iter(batches[:-1])):
            with self.assertRaisesRegex(ValueError, "input history mismatch"):
                dev.run()

    def test_deferrals_remain_in_denominator(self):
        with patch.object(dev, "_online", side_effect=ValueError):
            reports = dev.run()
        for r in reports:
            self.assertEqual(r["questions"], 5 * r["width"])
            self.assertEqual(r["failures"], [(r["online"][0], q)
                                             for q in dev.QUESTIONS[:r["width"]]])
