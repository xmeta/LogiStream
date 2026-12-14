from hashlib import sha256
from weakref import ref
import unittest

from logistream.core.gkr import Context, Query, evaluate
from reproduction import gkr_cold_rebuild_dev as cold


class ColdRebuild(unittest.TestCase):
    def test_distinct_cold_cuts_and_paid_components(self):
        receipt = cold.report()
        self.assertTrue(receipt["warm_reclaimed"])
        self.assertTrue(receipt["old_reclaimed"])
        self.assertEqual(receipt["raw_sha256"], sha256(b"\n".join(cold.RAW) + b"\n").hexdigest())
        for cut, ids, value, deps, sources in (
            ("old", ("r", "f0"), 26, ("r", "f0"), ("spec", "original")),
            ("current", ("r", "f0", "u", "f1"), 25, ("r", "u", "f1"),
             ("spec", "audit", "corrected")),
        ):
            with self.subTest(cut=cut):
                row = receipt[cut]
                self.assertEqual(row["prefix_ids"], ids)
                self.assertEqual(row["answer"], dict(
                    status="VALUE", value=value, reason="", assumptions=(), deps=deps,
                    rule=("r", 1), trust="Inferred", kind="Derived"))
                self.assertEqual(row["sources"], sources)
                self.assertEqual(row["work"], dict(
                    stores_created=1, raw_rows_decoded=len(ids),
                    raw_bytes_decoded=sum(map(len, cold.RAW[:len(ids)])),
                    rows_appended=len(ids), source_index_entries_added=len(ids),
                    evaluations=1, source_id_reads=len(deps)))
        self.assertEqual(receipt["view_cache"], "not_exercised")
        self.assertEqual(receipt["performance"], "not_measured")

    def test_retained_full_store_can_answer_but_is_not_old_restore(self):
        full, work = cold._rebuild(4)
        prior = Query("A", "age", cold.VALID, cold.OLD_KNOWN, Context("UTC"))
        self.assertEqual(evaluate(full, prior).value, 26)
        with self.assertRaisesRegex(RuntimeError, "restored prefix differs"):
            cold._read(full, cold.OLD_KNOWN, cold.OLD_IDS, work)
        self.assertNotIn("evaluations", work)

    def test_held_store_does_not_count_as_reclaimed(self):
        held, _ = cold._rebuild(4)
        weak = ref(held)
        with self.assertRaisesRegex(RuntimeError, "still reachable"):
            cold._require_reclaimed(weak)
        del held
        cold._require_reclaimed(weak)


if __name__ == "__main__":
    unittest.main()
