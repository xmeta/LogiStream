import json
from random import Random
import unittest
from unittest.mock import patch

from reproduction.evidence_spill import SLOTS, _exact_key, tag
from reproduction.receipt_reserve import ReserveTier
from reproduction.receipt_reserve_dev import ARMS, BUDGETS, CAP, ROOT, SCOPE, pool, samples


class ReserveTests(unittest.TestCase):
    def setUp(self):
        self.p = pool()

    def tier(self, budget, **kw):
        t = ReserveTier(**SCOPE, mode="whole", budget=budget, **kw)
        self.addCleanup(t.clear)
        return t

    def step(self, t, c):
        result = t.step(c, CAP, **SCOPE)
        self.assertLessEqual(t.attempts + len(set(t.home) - set(t._shelf.directory)), t.budget)
        return result

    def test_convergence_with_shuffled_return(self):
        rng = Random(555)
        a = self.p[:8]
        for qualify in (False, True):
            for cap in range(33):
                t = self.tier(cap, qualify=qualify)
                for c in a*2 + self.p[9:]*3 + rng.choices(self.p, k=20):
                    self.step(t, c)
                if cap < SLOTS:
                    self.assertFalse(t.home)
                    continue
                self.assertEqual(set(t.home), {tag(_exact_key(c)) for c in a})
                before, missing = t.attempts, t.debt
                for c in rng.sample(a, SLOTS):
                    self.step(t, c)
                self.assertEqual(t.attempts, before + missing)
                self.assertEqual(set(t.home), set(t._shelf.directory))
                t.clear()

    def test_interleaving_can_displace_a_restored_code(self):
        a, b = self.p[:8], self.p[9:18]
        t = self.tier(26)
        for c in a*2 + b*2:
            self.step(t, c)
        for i, c in enumerate(a):
            if i:
                for x in b:
                    self.step(t, x)
            self.step(t, c)
        self.assertEqual(set(t.home) - set(t._shelf.directory), {tag(_exact_key(a[0]))})

    def test_ram_restoration_and_short_write(self):
        for fail in (False, True):
            t = self.tier(12)
            for i in [0, 1, 2, 3, 4, 5, 6, 7, 8, 3, 9, 2, 0, 8]:
                self.step(t, self.p[i])
            self.assertEqual((t.debt, t.attempts), (1, 9))
            self.assertIn(_exact_key(self.p[0]), t._hot)
            if fail:
                with patch.object(t._shelf.file, "write", return_value=0):
                    self.step(t, self.p[0])
                self.assertFalse(t.home)
                self.assertEqual(t._shelf.errors, 1)
            else:
                self.step(t, self.p[0])
                self.assertEqual(t.debt, 0)
            self.assertEqual(t.attempts, 10)

    def test_coverage_matches_current_occupants(self):
        t = self.tier(100, qualify=True)
        rng = Random(555)
        covered = set()
        for c in rng.choices(self.p, k=240) + self.p[:8]*4:
            before = t._shelf.reads
            self.step(t, c)
            if t._shelf.reads > before:
                covered.add(tag(_exact_key(c)))
            covered.intersection_update(t._shelf.directory)
            if t.home:
                self.assertEqual(set(t.home), covered)
                break
            self.assertEqual({x for i, x in enumerate(t._shelf.directory) if t.seen & (1 << i)},
                             covered)
        t.clear()
        self.assertFalse(t.seen or t.home)

    def test_records_and_prior_curves(self):
        def records(name):
            path = ROOT / "results" / f"receipt-{name}.jsonl"
            return list(map(json.loads, path.read_text().splitlines()))

        prior = records("budget")
        expected = [(g, n, m, k) for g, n, m, _ in samples() for k in BUDGETS]
        for i, (row, key) in enumerate(zip(records("reserve"), expected, strict=True)):
            self.assertEqual(tuple(row[k] for k in ("group", "name", "mode", "budget")), key)
            stats, cap = row["stats"], row["budget"]
            self.assertEqual(tuple(stats), ARMS)
            for arm in ("reserve", "qualified"):
                self.assertLessEqual(stats[arm]["writes"] + stats[arm]["missing"], cap)
            j = i // len(BUDGETS)
            if j < len(prior):
                hits = prior[j]["stats"]["guard"]["hits"]
                self.assertEqual(stats["guard"]["hits"], hits[:cap+1][-1])
            if key[0] == "fork" and cap == 16:
                self.assertEqual(stats["qualified"]["hits"], 32 if key[1] == "A" else 23)
