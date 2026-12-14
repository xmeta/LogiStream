import unittest
from unittest.mock import patch

from reproduction import gkr_cold_rebuild_dev as cold
from reproduction import gkr_lazy_cold_rebuild_dev as dev


class ColdLazy(unittest.TestCase):
    def test_same_cuts_and_answers_without_an_old_view(self):
        baseline = cold.report()
        observed = dev.report()["routes"]
        for cut, count in (("old", 1), ("current", 2)):
            answer = dict(baseline[cut]["answer"], sources=baseline[cut]["sources"])
            for arm in dev.ARMS:
                with self.subTest(cut=cut, arm=arm):
                    row = observed[arm][cut]
                    self.assertEqual(row["known"], baseline[cut]["known"])
                    self.assertEqual(row["valid"], baseline["valid"])
                    self.assertEqual(row["prefix_ids"], baseline[cut]["prefix_ids"])
                    self.assertEqual(row["answers"], [answer] * count)

    def test_lazy_fills_once_and_reuses_cell_without_free_index_build(self):
        data = dev.report()["routes"]
        for cut, count, prefix in (("old", 1, 2), ("current", 2, 4)):
            direct, lazy = data["direct"][cut], data["lazy"][cut]
            self.assertEqual(direct["rebuild_work"], lazy["rebuild_work"])
            self.assertEqual(lazy["rebuild_work"]["source_index_entries_added"], prefix)
            self.assertEqual(lazy["rebuild_work"]["rows_appended"], prefix)
            self.assertEqual(lazy["empty_route_stores_created"], 1)
            self.assertEqual(direct["paths"], ["direct"] * count)
            self.assertEqual(direct["view_cell_counts"], [(0, 0)] * count)
            self.assertEqual(direct["observe_calls"], count)
            self.assertEqual(lazy["paths"], ["miss"] + ["hit"] * (count - 1))
            self.assertEqual(lazy["view_cell_counts"], [(0, 1)] + [(1, 1)] * (count - 1))
            self.assertEqual(lazy["observe_calls"], 1)

    def test_existing_cells_are_not_cold_and_eager_arms_are_out_of_scope(self):
        with self.assertRaisesRegex(ValueError, "only cold direct and lazy"):
            dev._run_cut("full", cold.OLD_KNOWN, cold.OLD_IDS, 1)
        original = dev.routes._Replay

        def warmed(arm):
            replay = original(arm)
            replay.state[2]["A"] = {"value": 999}
            return replay

        with patch.object(dev.routes, "_Replay", warmed):
            with self.assertRaisesRegex(RuntimeError, "existing view"):
                dev._run_cut("lazy", cold.OLD_KNOWN, cold.OLD_IDS, 1)


if __name__ == "__main__":
    unittest.main()
