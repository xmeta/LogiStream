import random
import unittest
from unittest.mock import patch

from reproduction import horn_indexed_original_dev as dev
from reproduction.horn_budget_solver import Query, make_index, oracle
from reproduction.horn_original_check import check_original


class IndexedOriginalDevelopmentTests(unittest.TestCase):
    def test_both_controls_check_actual_positive_and_negative_evidence(self):
        rules = ((0, (1,)), (1, (2,)), (9, ()))
        for facts, sign, expected in (({2}, True, (1, 0)),
                                      (set(), False, frozenset({0, 1, 2}))):
            q = Query(frozenset(facts), rules, 0)
            for mode in ("whole", "cone"):
                with self.subTest(facts=facts, mode=mode), patch.object(
                    dev, "check_original", wraps=check_original,
                ) as check:
                    result = dev.run_indexed_original(q, 100, mode=mode)
                    self.assertEqual(result.status, "VERIFIED" if sign else "NONDERIVED")
                    self.assertEqual(result.certificate, expected)
                    self.assertEqual(result.materialize, len(expected))
                    self.assertEqual(bool(result.slice), mode == "cone")
                    check.assert_called_once()
                    source, checked_sign, cert, remaining = check.call_args.args
                    self.assertIs(source, q)
                    self.assertIs(checked_sign, sign)
                    self.assertIs(cert, result.certificate)
                    self.assertEqual(remaining, 100 - (result.used - result.check))

    def test_full_original_scan_cost_and_no_partial_certificate(self):
        rules = ((0, (1,)),) + tuple((i, (99,)) for i in range(2, 10))
        q = Query(frozenset(), rules, 0)
        for mode in ("whole", "cone"):
            result = dev.run_indexed_original(q, 100, mode=mode)
            self.assertEqual((result.status, result.check), ("NONDERIVED", 13))
            for cap in (0, result.used - result.check - 1, result.used - 1):
                small = dev.run_indexed_original(q, cap, mode=mode)
                self.assertEqual((small.status, small.used, small.certificate),
                                 ("UNKNOWN", cap, None))
                if cap == result.used - 1:
                    self.assertEqual(small.stop, "check")
            self.assertEqual(dev.run_indexed_original(q, result.used, mode=mode), result)

    def test_search_index_omitting_live_producer_returns_no_certified_negative(self):
        q = Query(frozenset({2}), ((0, (1,)), (1, (2,))), 0)

        def incomplete(query, meter):
            producers, consumers, empty = make_index(query, meter)
            producers[1].remove(1)
            consumers[2].remove(1)
            return producers, consumers, empty

        for mode in ("whole", "cone"):
            with self.subTest(mode=mode), patch.object(dev, "make_index", incomplete):
                result = dev.run_indexed_original(q, 100, mode=mode)
                self.assertEqual((result.status, result.stop, result.certificate),
                                 ("INVALID", "check", None))

    def test_differential_with_fixed_development_inputs(self):
        rng = random.Random(69)
        for _ in range(240):
            q = Query(frozenset(i for i in range(5) if rng.randrange(4) == 0),
                      tuple((rng.randrange(5), tuple(rng.randrange(5)
                             for _ in range(rng.randrange(4))))
                            for _ in range(rng.randrange(13))), rng.randrange(5))
            want = "VERIFIED" if oracle(q) else "NONDERIVED"
            for mode in ("whole", "cone"):
                enough = dev.run_indexed_original(q, 10000, mode=mode)
                self.assertEqual(enough.status, want)
                for cap in (0, enough.used - 1, enough.used):
                    observed = dev.run_indexed_original(q, cap, mode=mode)
                    self.assertLessEqual(observed.used, cap)
                    self.assertEqual(observed.status, "UNKNOWN" if cap < enough.used else want)
