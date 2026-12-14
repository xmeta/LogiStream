import unittest

from logistream.core.gkr import Context, Query
from reproduction import gkr_cold_rebuild_dev as cold, gkr_eager_cold_rebuild_dev as eager


class ColdEager(unittest.TestCase):
    def test_replayed_prefixes_match_direct_control(self):
        base = cold.report()
        routes = eager.report()["routes"]
        for arm in eager.ARMS:
            for cut, count in (("old", 1), ("current", 2)):
                with self.subTest(arm=arm, cut=cut):
                    result = routes[arm][cut]
                    direct = dict(base[cut]["answer"], sources=base[cut]["sources"])
                    self.assertEqual(result["answers"][:count], [direct] * count)
                    self.assertEqual(result["stages"][-1]["prefix_ids"], base[cut]["prefix_ids"])
                    self.assertEqual(result["read_paths"], ("hit",) * len(result["people"]))
                    self.assertEqual(result["read_observe_calls"], 0)
        unknown = routes["limited"]["current"]["answers"][-1]
        self.assertEqual(unknown, routes["full"]["current"]["answers"][-1])
        self.assertEqual((unknown["status"], unknown["value"], unknown["deps"]),
                         ("UNKNOWN", None, ("r",)))
        self.assertIn("no birth_date known", unknown["reason"])

    def test_first_population_and_correction_count_different_work(self):
        data = eager.report()["routes"]
        for arm in eager.ARMS:
            initial, correction = data[arm]["current"]["stages"]
            self.assertEqual(initial, data[arm]["old"]["stages"][0])
            self.assertEqual(initial["cells_before"], ())
            self.assertEqual(initial["refreshed"], ("A", "B", "C"))
            self.assertEqual(initial["cells_after"], ("A", "B", "C"))
            self.assertEqual(correction["cells_before"], initial["cells_after"])
            self.assertEqual(correction["cells_after"], ("A", "B", "C"))
            self.assertEqual(correction["refreshed"], ("A", "B", "C") if arm == "full" else ("A",))
            for row, size in ((initial, 2), (correction, 4)):
                self.assertEqual(row["rebuild_work"]["rows_appended"], size)
                self.assertEqual(row["rebuild_work"]["source_index_entries_added"], size)

    def test_skipping_first_population_does_not_make_limited_cold_ready(self):
        staged, _ = cold._rebuild(len(cold.CURRENT_IDS))
        broken = eager.routes._Replay("limited")
        broken._commit(staged, tuple(staged.log[-2:]), cold.VALID)
        self.assertEqual(set(broken.state[2]), {"A"})
        current_b = Query("B", "age", cold.VALID, cold.CURRENT_KNOWN, Context("UTC"))
        with self.assertRaisesRegex(AssertionError, "missing eager answer"):
            broken._read(current_b, cold.VALID)


if __name__ == "__main__":
    unittest.main()
