import unittest

from reproduction.withdrawal_profile import METHODS, sample


class WithdrawalProfile(unittest.TestCase):
    def test_fixed_decisions_and_work_not_machine_thresholds(self):
        rows = [sample(method) for method in METHODS]
        self.assertEqual(len({r["tip"] for r in rows}), 1)
        self.assertEqual(len({r["history_ascii_bytes"] for r in rows}), 1)
        for r in rows:
            self.assertEqual(r["counts"], dict(absent=36, lost=15, replacement=4, rechecked=9))
            self.assertEqual((r["old_rejected"], r["affected"]), (28, 19))
            self.assertEqual(sum(r["phase_ns"].values()), r["total_ns"])
            self.assertNotIn("peak_python_bytes", r)
        self.assertEqual([r["current_searches"] for r in rows], [64, 19, 18])
        self.assertEqual([r["replay_probes"] for r in rows], [0, 9, 28])
        self.assertEqual([r["index_refs"] for r in rows], [0, 69, 0])

    def test_separate_memory_run(self):
        memory = sample("index", memory=True)
        self.assertIn("peak_python_bytes", memory)
        self.assertNotIn("phase_ns", memory)
        self.assertNotIn("total_ns", memory)
        with self.assertRaises(ValueError):
            sample("unsupported")
