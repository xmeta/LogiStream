"""Synthetic archive pairing tests for the compact report."""
import unittest

from reproduction.check_compact import summarize


def fixture():
    models = ("original", "left", "gram")
    conditions = ("iid", "held", "swap", "random", "long", "128", "512", "overwrite")
    workloads = ("1-iid", "1-128", "128-iid", "128-128")
    rows = [dict(seed=seed, head="fixture", weights=f"fixture-{seed}",
                 scores={condition: {model: dict(error=0.0, changed=0, correct=128)
                                     for model in models} for condition in conditions},
                 timings={workload: {model: [1_000_000] * 11 for model in models}
                          for workload in workloads})
            for seed in range(11, 16)]
    archive = [dict(seed=row["seed"], weights=row["weights"], lm=False) for row in rows]
    return rows, archive


class CompactArchivePairingTests(unittest.TestCase):
    def test_required_fits_are_unique_and_present(self):
        rows, archive = fixture()
        self.assertEqual(summarize(rows, archive), summarize(
            rows, archive + [dict(seed=11, weights="ignored", lm=True),
                             dict(seed=99, weights="ignored", lm=False)] * 2))
        wrong = dict(archive[0], weights="different")
        for changed in (archive + [wrong], [wrong] + archive, archive + [archive[0]], archive[1:]):
            with self.subTest(length=len(changed)):
                with self.assertRaisesRegex(ValueError, "^missing or repeated archive fit$"):
                    summarize(rows, changed)
