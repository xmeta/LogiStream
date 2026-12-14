"""#206: observed frame section bytes and a fixed-context crossover control."""
import unittest

from logistream.core.ledger import GENESIS, Ledger
from reproduction import proof_root_byte_accounting_dev as byte_account
from reproduction import proof_root_layouts_dev as layouts
from tests.test_proof_root_manifest_dev import AB, BOTH, GOAL, PREFIX, RULES


class EncodedByteAccounting(unittest.TestCase):
    def test_observed_original_payload_includes_context_and_both_index_costs(self):
        result = byte_account.report()
        self.assertEqual(result["persistent_total"], "UNDEFINED")
        original = result["rows"][0]
        common = dict(format_layout=6, ledger_tip=32, context_length=8, context=327,
                      query=19, root_count=8, rule_ids=16, arity_fields=16)
        self.assertEqual(original["flat"], dict(common, flat_pairs=64, pool_count=0,
                                                pool_pairs=0, references=0, total=496))
        self.assertEqual(original["interned"], dict(common, flat_pairs=0, pool_count=8,
                                                    pool_pairs=48, references=32, total=520))
        self.assertEqual(original["interned_minus_flat"], 24)

    def test_sign_changes_with_same_context_and_distinct_nonredundant_roots(self):
        # Each pair has the exact same encoded workload; across pairs only the
        # number of retained roots changes. This is not an archive-size result.
        rows = byte_account.report()["rows"][1:]
        self.assertEqual([r["flat"]["context"] for r in rows], [552] * 3)
        self.assertEqual([(r["roots"], r["occurrences"], r["unique_pairs"]) for r in rows],
                         [(4, 8, 5), (5, 11, 5), (6, 14, 5)])
        self.assertEqual([(r["flat"]["total"], r["interned"]["total"],
                           r["interned_minus_flat"]) for r in rows],
                         [(817, 841, 24), (881, 881, 0), (945, 921, -24)])

    def test_disagreement_or_noncanonical_bytes_have_no_cost_receipt(self):
        store = Ledger(":memory:")
        self.addCleanup(store.close)
        tip = store.append(GENESIS, PREFIX)
        args = dict(ledger=store, tip=tip, rules=RULES, query=GOAL)
        for layout in layouts.Layout:
            frame = layouts.encode(layout, **args, roots=BOTH)
            self.assertIsNone(byte_account.account(layout, frame, **args, roots=(AB,)))
            self.assertIsNone(byte_account.account(layout, frame + b"\0", **args, roots=BOTH))
            parts = byte_account.account(layout, frame, **args, roots=BOTH)
            self.assertEqual(parts.total, len(frame))
            self.assertEqual(parts.common, 432)
        empty = byte_account.pair(**args, roots=())
        self.assertEqual((empty["flat"]["total"], empty["interned"]["total"]), (400, 408))
        self.assertEqual(empty["occurrences"], 0)


if __name__ == "__main__":
    unittest.main()
