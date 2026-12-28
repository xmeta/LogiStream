import json
from random import Random
import unittest
from unittest.mock import patch

from reproduction.evidence_spill import EMPTY, tag, _exact_key
from reproduction.receipt_budget import BudgetTier
from reproduction.receipt_budget_dev import (
    CAP, POLICIES, ROOT, SCOPE, cases, pool, run,
)
from reproduction.transfer_cost_dev import load


class BudgetTests(unittest.TestCase):
    def tier(self, limit=24):
        t = BudgetTier(**SCOPE, mode="whole", budget=limit, policy="guard")
        self.addCleanup(t.clear)
        return t

    def test_distinct_recency_including_hot_hits(self):
        p = pool()
        rng = Random(552)
        recent = []
        t = self.tier()
        for c in p[:9] + [p[8], p[7], p[0]] + [rng.choice(p) for _ in range(300)]:
            t.step(c, CAP, **SCOPE)
            code = tag(_exact_key(c))
            if code in recent:
                recent.remove(code)
            recent.append(code)
            self.assertEqual(t.ninth, recent[-9] if len(recent) >= 9 else EMPTY)
            self.assertEqual(list(t._ghosts), recent[-8:-4])
            self.assertEqual(list(map(tag, t._hot)), recent[-4:])

    def test_all_caps_against_physical_replay(self):
        p = pool()
        for tail in (p[:8]*3, (p[9:]*5)[20:44]):
            seq = p[:8]*2 + (p[9:]*3)[:20] + tail
            for policy in POLICIES:
                hits = run(seq, "whole", policy)["hits"]
                for k, h in enumerate(hits):
                    self.assertEqual(run(seq, "whole", policy, k)[:2], (h, k))
                self.assertEqual(run(seq, "whole", policy, 200)[:2], (hits[-1], len(hits)-1))

    def test_attempts_survive_reset_and_failed_io(self):
        for k in (True, -1, 2.5):
            with self.assertRaises(ValueError):
                self.tier(k)
        t = self.tier(2)
        p = pool()
        with patch("reproduction.evidence_spill.TemporaryFile", side_effect=OSError):
            for c in p:
                t.step(c, CAP, **SCOPE)
        self.assertEqual((t.attempts, t._shelf.writes, t._shelf.errors), (2, 0, 2))
        t.clear()
        self.assertEqual(t.ninth, EMPTY)
        for c in p:
            t.step(c, CAP, **SCOPE)
        self.assertEqual((t.attempts, t._shelf.writes), (2, 0))

    def test_grid_baseline_and_fork(self):
        records = list(map(json.loads, (ROOT / "results/receipt-budget.jsonl").read_text().splitlines()))
        for r, (group, name, mode, seq) in zip(records, cases(), strict=True):
            self.assertEqual((r["group"], r["name"], r["mode"]), (group, name, mode))
            if group == "fork":
                stats = run(seq, mode, "guard")
                self.assertEqual(stats["hits"][-1], 35 if name == "B" else 30)
                self.assertEqual(stats["hits"], r["stats"]["guard"]["hits"])
        for row, old in zip(records[:522], load("grid"), strict=True):
            a, b = row["stats"]["warm"], old["stats"]["warm"]
            self.assertEqual((a["hits"][-1], len(a["hits"])-1, a["ticks"]),
                             (b["reads"], b["writes"], b["ticks"]))
