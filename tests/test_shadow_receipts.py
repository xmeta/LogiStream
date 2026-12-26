from dataclasses import replace
from itertools import product
from random import Random
import unittest
from unittest.mock import patch

from reproduction.evidence_spill import SIZE, SLOTS, _exact_key, encode, tag
from reproduction.shadow_bounds import check_prefix, replay, sweep, trace
from reproduction.shadow_receipts import ShadowTier
from reproduction.shadow_receipts_dev import CAP, SCOPE, check, load, pool, profile


class ShadowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = pool()

    def tier(self, **options):
        t = ShadowTier(**SCOPE, mode="whole", **options)
        self.addCleanup(t.clear)
        return t

    def test_real_experts_at_every_prefix(self):
        rng = Random(550)
        a, b = self.p[:8], self.p[9:]
        seq = a*2 + b*3 + a*5 + b*4 + [rng.choice(self.p) for _ in range(300)]
        data = trace(seq, "whole")
        for threshold, margin, warm in product((-3, 0, 2), (0, 1, 8), (False, True)):
            with self.subTest(threshold=threshold, margin=margin, warm=warm):
                replay(data, "whole", threshold, margin, warm)

    def test_one_switch_loses_seven(self):
        seq = self.p[:8]*5 + self.p[9:]*5
        t = self.tier()
        for case in seq:
            t.step(case, CAP, **SCOPE)
            check_prefix(t)
        self.assertEqual([m.hits for m in t.models], [32, 62])
        self.assertEqual((t.switches, t.selected, t.missed, t.promotions), (1, 61, 7, 54))
        self.assertEqual(t._shelf.file.seek(0, 2), SIZE * SLOTS)
        self.assertEqual(len(set(t._shelf.directory)), SLOTS)
        self.assertEqual(t._shelf.reads, t.promotions)
        for m in t.models:
            self.assertIsInstance(m.codes, bytearray)
            self.assertLessEqual(len(m.codes), SLOTS)

    def test_switches_can_be_harmful(self):
        a, b = self.p[:8], self.p[9:]
        seq = a*2 + b*2 + a*3 + b*3 + a*3
        data = trace(seq, "whole")
        self.assertEqual(replay(data, "whole", 0), (35, 4, 19, 0))
        self.assertEqual(replay(data, "whole", 0, margin=8), (52, 1, 1, 7))
        self.assertEqual(replay(data, "whole", 0, warm=True), (42, 4, 12, 0))
        best, diff, switches, regret, upper = sweep(seq)
        self.assertEqual(best, 56)
        self.assertLessEqual(switches, diff)
        self.assertLessEqual(regret, upper)

    def test_tampered_file_cannot_answer(self):
        t = self.tier()
        for x in self.p[:8]:
            t.step(x, CAP, **SCOPE)
        case = self.p[0]
        good = profile.evaluate(case, CAP)
        bad = replace(good, allow=replace(good.allow, certificate=(1,)))
        old = t._shelf.file
        old.seek(0)
        old.write(encode(tag(_exact_key(case)), bad))
        with patch.object(profile, "evaluate", wraps=profile.evaluate) as full:
            result = t.step(case, CAP, **SCOPE)
            self.assertEqual(full.call_args.args[1], CAP - result.recheck_ticks)
        self.assertTrue(old.closed)
        self.assertEqual(result.route, "FALLBACK")
        self.assertEqual(result.decision, good)
        self.assertGreater(result.recheck_ticks, 0)
        self.assertEqual(result.used, result.recheck_ticks + good.used)

    def test_clear_starts_new_epoch(self):
        for failure in ("stream", "principal", "cap", "exception"):
            t = self.tier(threshold=-2)
            for x in self.p[:8]*2:
                t.step(x, CAP, **SCOPE)
            f = t._shelf.file
            if failure == "exception":
                with patch.object(profile, "recheck", side_effect=RuntimeError):
                    with self.assertRaises(RuntimeError):
                        t.step(self.p[0], CAP, **SCOPE)
            elif failure == "cap":
                r = t.step(self.p[0], 1, **SCOPE)
                self.assertEqual(r.decision.status, "UNKNOWN")
                self.assertLessEqual(r.used, 1)
            else:
                with patch.object(t._shelf, "get") as probe:
                    r = t.step(self.p[0], CAP, **dict(SCOPE, **{failure: "other"}))
                    self.assertEqual(r.route, "OUTSIDE_STREAM")
                    probe.assert_not_called()
            self.assertTrue(f.closed)
            self.assertFalse(t._hot or t._ghosts)
            self.assertEqual(t.leader, 1)
            self.assertFalse(any(m.codes or m.hits or m.remaining for m in t.models))
            self.assertEqual(check_prefix(t), 0)
            for x in self.p[:8]*2:
                t.step(x, CAP, **SCOPE)
            self.assertEqual(check_prefix(t), 8)

    def test_recorded_results(self):
        rows = load()
        self.assertEqual(len(list(check(rows))), 33)
        rows[0]["stats"]["leader"]["missed"] += 1
        with self.assertRaises(ValueError):
            list(check(rows))
