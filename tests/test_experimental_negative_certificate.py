import itertools
import unittest

from logistream.core.experimental_negative_certificate import verify_blocker
from logistream.core.semantic_core import Snapshot

A = ("parent", "a", "z")
B = ("parent", "b", "z")


def subsets(xs):
    return [frozenset(x for i, x in enumerate(xs) if mask & (1 << i))
            for mask in range(1 << len(xs))]


class ExperimentalNegativeCertificateTest(unittest.TestCase):
    def check(self, snap, query, blocked, budget=100, **kwargs):
        return verify_blocker(snap, snap.identity, query, blocked,
                              budget=budget, **kwargs)

    def test_alternatives_cycles_and_facts(self):
        cut = frozenset({A, B})
        cycle = Snapshot(0, frozenset(), ((A, (B,)), (B, (A,))))
        self.assertEqual(self.check(cycle, A, cut).status, "ACCEPTED")
        self.assertEqual(self.check(cycle, A, frozenset({A})).status, "REJECTED")
        seeded = Snapshot(0, frozenset({B}), cycle.rules)
        self.assertEqual(self.check(seeded, A, cut).status, "REJECTED")
        alternate = Snapshot(0, frozenset({B}), ((A, (A,)), (A, (B,))))
        self.assertEqual(self.check(alternate, A, frozenset({A})).status,
                         "REJECTED")

    def test_identity_query_and_malformed(self):
        snap = Snapshot(0, frozenset(), ())
        cut = frozenset({A})
        for other in (Snapshot(1, snap.facts, snap.rules),
                      Snapshot(0, frozenset({A}), snap.rules),
                      Snapshot(0, snap.facts, ((A, (B,)),))):
            self.assertEqual(verify_blocker(other, snap.identity, A, cut,
                                            budget=100).status, "REJECTED")
        self.assertEqual(self.check(snap, B, cut).status, "REJECTED")
        for bad in (set(cut), frozenset({"parent"}), frozenset({1}),
                    frozenset({("parent", "a")}), frozenset()):
            self.assertEqual(self.check(snap, A, bad).status, "REJECTED")
        for bad in (True, -1, 1.5):
            self.assertEqual(self.check(snap, A, cut, bad).status, "REJECTED")

    def test_exact_work_boundary(self):
        snap = Snapshot(0, frozenset(), ((A, (B,)), (B, (A,))))
        cut = frozenset({A, B})
        result = self.check(snap, A, cut)
        self.assertEqual((result.status, result.work), ("ACCEPTED", 7))
        self.assertEqual(self.check(snap, A, cut, 7), result)
        for budget in range(7):
            r = self.check(snap, A, cut, budget)
            self.assertEqual((r.status, r.work), ("UNKNOWN", budget))
        self.assertEqual(self.check(snap, A, cut, max_atoms=1).status, "UNKNOWN")

    def test_exhaustive_model_intersection(self):
        # Independent truth-table semantics: intersect every classical model.
        # Two atoms, all six nonempty-body rules, all fact sets, both queries.
        atoms = (A, B)
        worlds = subsets(atoms)
        possible = tuple((h, body) for h in atoms
                         for body in ((A,), (B,), (A, B)))
        checked = 0
        for mask in range(1 << len(possible)):
            rules = tuple(r for i, r in enumerate(possible) if mask & (1 << i))
            for facts, query in itertools.product(worlds, atoms):
                snap = Snapshot(0, facts, rules)
                models = [w for w in worlds if facts <= w and
                          all(h in w or not all(b in w for b in body)
                              for h, body in rules)]
                entailed = all(query in w for w in models)
                accepted = False
                for cut in worlds:
                    result = self.check(snap, query, cut)
                    self.assertIn(result.status, ("ACCEPTED", "REJECTED"))
                    if result.status == "ACCEPTED":
                        self.assertFalse(entailed)
                        accepted = True
                    checked += 1
                self.assertEqual(accepted, not entailed)
        self.assertEqual(checked, 2048)


if __name__ == "__main__":
    unittest.main()
