import unittest
from itertools import product

from reproduction.horn_budget_solver import Meter, Query, make_index, run
from reproduction.horn_cut_witness import (
    MODES, _check_witness, reference_cut, trial,
)


class WitnessTests(unittest.TestCase):
    def check(self, q, blocked, hints):
        m = Meter(1000)
        producers, _, _ = make_index(q, m)
        m.phase = "check"
        return _check_witness(q, producers, blocked, hints, m)

    def test_omission_wrong_offset_and_spurious_hint(self):
        q = Query(frozenset({2}), ((0, (2, 1)), (0, (1,))), 0)
        self.assertTrue(self.check(q, {0, 1}, {0: 1, 1: 0}))
        for hints in ({0: 1}, {0: -1, 1: 0}, {0: 2, 1: 0},
                      {0: True, 1: 0}, {0: 0, 1: 0}, {0: 1, 1: 0, 9: 0}):
            self.assertFalse(self.check(q, {0, 1}, hints))
        self.assertFalse(self.check(q, {0, 1, 2}, {0: 1, 1: 0}))
        self.assertFalse(self.check(q, {1}, {}))

    def test_cycle_and_alternative(self):
        cycle = ((0, (1,)), (1, (0,)))
        for extra in ((), ((0, (2,)),), ((0, ()),)):
            q = Query(frozenset({2}), cycle + extra, 0)
            self.assertEqual(self.check(q, {0, 1}, {0: 0, 1: 0}), not extra)
            for mode in MODES:
                r, c = trial(q, mode, 1000)
                self.assertEqual(r["status"], "VERIFIED" if extra else "NONDERIVED")
                if c is not None:
                    self.assertTrue(reference_cut(q, c))

    def test_boundary_and_shorter_check(self):
        q = Query(frozenset({2}), ((0, (2, 1)),), 0)
        base = run(q, "slice_resume", 100)
        for mode in MODES:
            r, c = trial(q, mode, 100)
            self.assertTrue(reference_cut(q, c))
            self.assertEqual(r["used"], base["used"] - int(mode == "witness"))
            at, _ = trial(q, mode, r["used"])
            self.assertEqual(at["status"], "NONDERIVED")
            short, cert = trial(q, mode, r["used"] - 1)
            self.assertEqual((short["status"], short["stop"], cert), ("UNKNOWN", "check", None))

    def test_all_two_atom_theories(self):
        domain = (set(), {0}, {1}, {0, 1})
        pool = list(product((0, 1), ((0,), (1,), (0, 1))))
        for mask in range(64):
            rules = tuple(r for i, r in enumerate(pool) if mask & (1 << i))
            for facts, goal in product(domain, (0, 1)):
                q = Query(frozenset(facts), rules, goal)
                models = [s for s in domain if facts <= s and
                          all(h in s or not set(b) <= s for h, b in rules)]
                gold = "VERIFIED" if all(goal in s for s in models) else "NONDERIVED"
                for mode in MODES:
                    r, c = trial(q, mode, 1000)
                    self.assertEqual(r["status"], gold)
                    if c is not None:
                        self.assertTrue(reference_cut(q, c))
