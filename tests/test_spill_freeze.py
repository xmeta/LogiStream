from dataclasses import replace
from random import Random
import unittest
from unittest.mock import patch

from reproduction.evidence_spill import SIZE, SLOTS, _exact_key, encode, tag
from reproduction.spill_freeze import FreezeTier, RefillTier
from reproduction.spill_freeze_dev import CAP, SCOPE, check, load, pool, profile


class FreezeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = pool()

    def tier(self, kind, seq=()):
        tier = kind(**SCOPE, mode="whole")
        self.addCleanup(tier.clear)
        for case in seq:
            tier.step(case, CAP, **SCOPE)
        return tier

    def test_shadow_order_and_write_bound(self):
        rng = Random(549)
        trace = [rng.choice(self.p) for _ in range(1200)]
        expected = {c: profile.evaluate(c, CAP) for c in self.p}
        for kind in (FreezeTier, RefillTier):
            t = self.tier(kind)
            recent = []
            repeats = 0
            for case in trace:
                key = _exact_key(case)
                if key in recent:
                    repeats += key in recent[:-4]
                    recent.remove(key)
                recent = (recent + [key])[-8:]
                r = t.step(case, CAP, **SCOPE)
                self.assertEqual(replace(r.decision, used=expected[case].used), expected[case])
                self.assertEqual(list(t._hot), recent[-4:])
                self.assertEqual(list(t._ghosts), list(map(tag, recent[:-4])))
                self.assertEqual(t.recurrences, repeats)
                refills = getattr(t, "refills", 0)
                self.assertLessEqual(refills, t.promotions)
                self.assertEqual(t._shelf.errors, 0)
                self.assertLessEqual(t._shelf.writes, SLOTS * (1 + refills) + repeats)
                if t._shelf.file:
                    self.assertLessEqual(t._shelf.file.seek(0, 2), SIZE * SLOTS)

    def test_all_cycle_offsets(self):
        for offset in range(9):
            cycle = self.p[offset:9] + self.p[:offset]
            t = self.tier(RefillTier, self.p[:8] * 2)
            before = t.promotions
            for case in cycle * 5:
                t.step(case, CAP, **SCOPE)
            self.assertEqual(t._shelf.writes, 8)
            self.assertEqual(t.refills, 0)
            self.assertGreaterEqual(t.promotions - before, 36)

    def test_one_refill_after_eight_generations(self):
        t = self.tier(RefillTier, self.p[:8] * 2)
        old = t._shelf.file
        for i, case in enumerate(self.p[9:16], 1):
            t.step(case, CAP, **SCOPE)
            self.assertEqual(t._remaining, 8 - i)
            self.assertIs(t._shelf.file, old)
        t.step(self.p[15], CAP, **SCOPE)  # RAM hit does not count
        self.assertEqual(t._remaining, 1)
        t.step(self.p[16], CAP, **SCOPE)
        self.assertTrue(old.closed)
        self.assertEqual((t.refills, t._remaining, t._shelf.count), (1, 0, 5))
        self.assertEqual(t._shelf.writes, 13)

    def test_never_used_file_does_not_refill(self):
        t = self.tier(RefillTier, self.p[:8] + self.p[9:] * 10)
        self.assertEqual((t.promotions, t.refills, t._shelf.writes), (0, 0, 8))

    def test_fallback_keeps_shared_budget(self):
        case = self.p[0]
        t = self.tier(RefillTier, self.p[:8])
        good = profile.evaluate(case, CAP)
        bad = replace(good, allow=replace(good.allow, certificate=(1,)))
        t._shelf.file.seek(0)
        t._shelf.file.write(encode(tag(_exact_key(case)), bad))
        with patch.object(profile, "evaluate", wraps=profile.evaluate) as full:
            result = t.step(case, CAP, **SCOPE)
            self.assertEqual(full.call_args.args[1], CAP - result.recheck_ticks)
        self.assertEqual(result.decision, good)
        self.assertGreater(result.recheck_ticks, 0)
        self.assertEqual((t.promotions, t._remaining), (0, 0))

    def test_state_barriers(self):
        for reason in ("scope", "budget", "exception"):
            t = self.tier(RefillTier, self.p[:8] * 2)
            f = t._shelf.file
            self.assertTrue(t._remaining)
            if reason == "scope":
                with patch.object(t._shelf, "get") as read:
                    r = t.step(self.p[0], CAP, stream="local", principal="other")
                    self.assertEqual(r.route, "OUTSIDE_STREAM")
                    read.assert_not_called()
            elif reason == "budget":
                r = t.step(self.p[0], 1, **SCOPE)
                self.assertEqual(r.decision.status, "UNKNOWN")
                self.assertLessEqual(r.used, 1)
            else:
                with patch.object(profile, "recheck", side_effect=RuntimeError):
                    with self.assertRaises(RuntimeError):
                        t.step(self.p[0], CAP, **SCOPE)
            self.assertTrue(f.closed)
            self.assertFalse(t._hot or t._ghosts or t._remaining)

    def test_recorded_results(self):
        rows = load()
        self.assertEqual(len(list(check(rows))), 27)
        rows[0]["stats"]["freeze"]["writes"] += 1
        with self.assertRaises(ValueError):
            list(check(rows))

    def test_same_prefix_opposite_tradeoff(self):
        prefix = self.p[:8] * 5 + self.p[9:17]
        for tail, expected in ((self.p[17:] + self.p[9:] * 4, [(32, 8), (62, 16)]),
                               (self.p[:8] * 5, [(72, 8), (59, 21)])):
            actual = []
            for kind in (FreezeTier, RefillTier):
                t = self.tier(kind, prefix)
                self.assertEqual(t._shelf.writes, 13 if kind is RefillTier else 8)
                for case in tail:
                    t.step(case, CAP, **SCOPE)
                actual.append((t.promotions, t._shelf.writes))
            self.assertEqual(actual, expected)
