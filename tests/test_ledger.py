from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from logistream.core.ledger import GENESIS, Ledger, Record, solve


class IntegrationEvidence(unittest.TestCase):
    def test_original_failure_and_batched_retest(self):
        import json
        from reproduction.integration_pilot import summary
        folder = Path(__file__).resolve().parents[1] / "results/pilot-v1"
        original, revised = [json.loads((folder / name).read_bytes())
                             for name in ("integration-first.json", "integration.json")]
        with self.assertRaisesRegex(ValueError, "replay mismatch"):
            summary(original["rows"], original["replay"])
        self.assertEqual(sum(t["error"] > 1e-6 for t in original["replay"]), 45)
        report = summary(revised["rows"], revised["replay"])
        for row in report.values():
            self.assertEqual((row["correct"], row["false_accept"], row["unknown"]), (20, 0, 0))
        self.assertEqual(original["weights"], revised["weights"])
        with self.assertRaises(ValueError):
            summary(revised["rows"][:-1], revised["replay"])

        rows = revised["rows"]
        positive = next(r for r in rows if r["status"] == "VERIFIED")
        positive["checked"] = False
        report = summary(rows, revised["replay"])[positive["route"]]
        self.assertEqual((report["correct"], report["false_accept"]), (19, 1))
        for row in rows:
            row.update(status="bogus", expected="bogus", checked=False)
        with self.assertRaises(ValueError):
            summary(rows, revised["replay"])

    def test_direct_oracle(self):
        from logistream.experiments.integration import scenario, reconstruct, reachable
        for seed in range(20):
            records, text = scenario(seed)
            snap, tip = reconstruct(records)
            result = solve(snap, tip, text)
            self.assertEqual(reachable(snap, result.query), seed % 3 != 0)
            self.assertEqual(result.status, "NONDERIVED" if seed % 3 == 0 else "VERIFIED")
            self.assertEqual(result.recheck(snap, tip, text), seed % 3 != 0)


class TestLedger(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "history.sqlite"
        self.store = Ledger(self.file)
        self.addCleanup(self.store.close)
        self.row = Record("parent(a,b)", "sensor", 1)
        self.approval = Record(self.row.raw, "operator", 2, "ADMIT", 1)

    def test_atomic_and_corrupt(self):
        for bad in (replace(self.row, raw="ADMIT parent(a,b)"),
                    replace(self.row, raw="parent(z,a)"), replace(self.approval, ref=2),
                    replace(self.approval, raw="parent(b,c)")):
            with self.assertRaises(ValueError):
                self.store.append(GENESIS, [self.row, bad])
            self.assertEqual(self.store.read(GENESIS)[1], ())
        tip = self.store.append(GENESIS, [self.row, self.approval])
        with self.assertRaises(ValueError):
            self.store.append(GENESIS, [self.row])
        with self.store.db:
            self.store.db.execute("UPDATE events SET payload = '{}' WHERE n = 1")
        with self.assertRaisesRegex(ValueError, "invalid record fields"):
            self.store.read(tip)

    def test_history(self):
        t = self.store.append(GENESIS, [self.row, replace(self.row, status="REFUTED")])
        self.assertFalse(self.store.read(t)[0].facts)
        t = self.store.append(t, [self.approval])
        snap, _, _ = self.store.read(t)
        for key in ("fuel", "max_depth", "max_checks"):
            for limit in (True, -1, 1.5, float("nan"), float("inf"), None):
                with self.assertRaises(ValueError):
                    solve(snap, t, "ancestor(a,b)", **{key: limit})
            self.assertEqual(solve(snap, t, "ancestor(a,b)", **{key: 0}).status, "UNKNOWN")
        answer = solve(snap, t, "ancestor(a,b)")
        self.assertTrue(answer.recheck(snap, t, "ancestor(a,b)"))
        self.assertFalse(replace(answer, proof=answer.proof[:-1]).recheck(snap, t, "ancestor(a,b)"))
        self.assertFalse(answer.recheck(snap, GENESIS, "ancestor(a,b)"))
        self.assertFalse(answer.recheck(snap, t, "ancestor(b,a)"))
        self.assertFalse(replace(answer, tip=None).recheck(snap, None, "ancestor(a,b)"))
        with self.assertRaises(ValueError):
            solve(snap, None, "ancestor(a,b)")
        latest = self.store.append(t, [replace(self.approval, status="EXPIRE")])
        self.store.close()
        store = Ledger(self.file)
        self.addCleanup(store.close)
        current, events, _ = store.read(latest)
        self.assertEqual(len(events), 4)
        self.assertFalse(answer.recheck(current, latest, "ancestor(a,b)"))
        old, _, old_tip = store.read(latest, 3)
        self.assertTrue(answer.recheck(old, old_tip, "ancestor(a,b)"))
        self.assertEqual(solve(current, latest, "ancestor(a,b)").status, "NONDERIVED")
        with self.assertRaises(ValueError):
            store.read(latest, 5)

    def test_cycle_and_limits(self):
        other = replace(self.row, raw="parent(b,a)")
        t = self.store.append(GENESIS, [self.row, self.approval, other,
                                       replace(self.approval, raw=other.raw, ref=3)])
        snap, _, _ = self.store.read(t)
        for budget in (dict(fuel=0), dict(max_checks=0), dict(max_depth=1)):
            self.assertEqual(solve(snap, t, "ancestor(a,a)", **budget).status, "UNKNOWN")
        self.assertEqual(solve(snap, t, "ancestor(a,a)").status, "VERIFIED")
        self.assertEqual(solve(snap, t, "ancestor(a,c)").status, "NONDERIVED")

    def test_capacity_and_interrupted_transaction(self):
        tip = self.store.append(GENESIS, [self.row] * 128)
        with self.assertRaises(ValueError):
            self.store.append(tip, [self.row])
        self.store.db.execute("DELETE FROM events")
        self.store.close()
        reopened = Ledger(self.file)
        self.addCleanup(reopened.close)
        self.assertEqual(len(reopened.read(tip)[1]), 128)
