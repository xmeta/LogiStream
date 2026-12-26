from random import Random
import unittest

from reproduction.shadow_bounds import check_prefix, trace
from reproduction.transfer_cost import quote
from reproduction.transfer_cost_dev import CAP, SCOPE, check, grid, load, make, pool, validate
from reproduction.transfer_report import fork
from reproduction.transfer_split import share


class TransferTests(unittest.TestCase):
    def test_quotes_and_loss_at_each_prefix(self):
        rng = Random(551)
        p = pool()
        a, b = p[:8], p[9:18]
        data = trace(a*2 + b*4 + a*6 + b*5 + [rng.choice(p) for _ in range(300)], "whole")
        for arm in ("gap", "span"):
            t = make(arm, "whole")
            self.addCleanup(t.clear)
            for case, baseline, snapshot in data:
                r = t.step(case, CAP, **SCOPE)
                self.assertLessEqual(r.used, CAP)
                self.assertEqual(snapshot, [(m.hits, bytes(m.codes)) for m in t.models])
                for key in ("status", "reason", "binding", "allow", "deny"):
                    self.assertEqual(getattr(r.decision, key), getattr(baseline, key))
                check_prefix(t)
            self.assertGreater(t.switches, 0)
            t.clear()
            self.assertEqual((t.estimated_gaps, t.switch_writes, t.advantages), (0, 0, 0))

    def test_partition_and_share(self):
        self.assertEqual(quote([1, 2, 3], [3, 4], [], 1), (1, 1))
        self.assertEqual(quote([1, 2], [1, 2], [], 1), (0, 0))
        self.assertEqual(share(range(8), range(6, 14)), {6, 7, 0, 8, 1, 9, 2, 10})

    def test_split_reset(self):
        p = pool()
        t = make("split", "whole")
        self.addCleanup(t.clear)
        for case in p[:8]*2 + (p[9:18]*3)[:20]:
            t.step(case, CAP, **SCOPE)
            self.assertLessEqual(t._shelf.count, 8)
        self.assertGreater(t.streak, 0)
        t.clear()
        self.assertEqual((t.leader, t.streak, t._shelf.count), (0, 0, 0))

    def test_information_and_action_constraints(self):
        pairs, best, regret, split = fork()
        self.assertEqual(pairs, [(24, 32), (26, 24), (27, 23), (28, 22),
                                 (29, 21), (30, 22), (31, 23), (32, 24)])
        self.assertEqual((best, regret, split), ((32, 32), 8, [(28, 16)]*2))
        pairs, best, regret, _ = fork(free=True)
        self.assertIn(best, pairs)
        self.assertEqual((best, regret), ((37, 32), 0))

    def test_records(self):
        self.assertEqual(len(list(check(load("cost")))), 33)
        for r, o, args in zip(load("grid"), load("oracle"), grid(), strict=True):
            for record in (r, o):
                self.assertEqual(tuple(record[k] for k in ("overlap", "duration", "back")), args[:3])
            validate(r["stats"])
            for arm in ("warm", "wait", "gap", "span"):
                self.assertLessEqual(r["stats"][arm]["reads"], o["best"])
