import unittest

from reproduction.gkr_correction_dev import run


# Hand-specified truth and provenance; no calls to the evaluator in this oracle.
EXPECTED = {
    "original": (25, ("r", "a"), ("spec", "initial")),
    "corrected": (26, ("r", "ua", "fixed"), ("spec", "audit-A", "amended")),
    "control": (35, ("r", "c"), ("spec", "control")),
    "late": (25, ("r", "late"), ("spec", "delayed")),
    "missing": (None, ("r",), ("spec",)),
    "withdrawn": (None, ("r", "ub"), ("spec", "audit-B")),
    "before": (None, ("r",), ("spec",)),
    "end": (None, ("r",), ("spec",)),
    "rule-out": (None, ("ur",), ("audit-rule",)),
}


class CorrectionGate(unittest.TestCase):
    def test_replay(self):
        report = run()
        self.assertEqual(report["refreshed"], ["ABC", "A", "B", "B", "ABC"])
        rows = report["ledger"]
        self.assertEqual(len(rows), 20)
        self.assertEqual(len({(r["prefix"], r["entity"], r["valid"], r["known"])
                              for r in rows}), 20)
        self.assertEqual(sum(r["path"] == "view" for r in rows), 18)
        self.assertEqual(sum(r["actual"]["status"] == "UNKNOWN" for r in rows), 8)
        for row in rows:
            with self.subTest(row=row):
                label = row["audit"]
                value, deps, sources = EXPECTED[label]
                missing = value is None
                field = "age" if label == "rule-out" else "birth_date"
                reason = f"no {field} known for 2025-01-{row['valid']:02}" if missing else ""
                self.assertEqual(row["expected"], dict(
                    value=value, deps=deps, sources=sources, reason=reason,
                    status="UNKNOWN" if missing else "VALUE", assumptions=(),
                    trust="Unknown" if missing else "Inferred", kind="Derived",
                    rule=() if label == "rule-out" else ("r", 1)))
                self.assertEqual(row["actual"], row["expected"])
