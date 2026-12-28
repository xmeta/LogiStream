from dataclasses import replace
from random import Random
import json
import unittest
from unittest.mock import patch

from reproduction.cellxgene_recheck_selector_dev import _exact_key
from reproduction.recheck_admission_dev import ROOT
from reproduction.recheck_bypass import Bank
from reproduction.recheck_bypass_dev import CAP, SCOPE, cells, form, profile, verify
from reproduction.recheck_bypass_model import INITIAL, POLICIES, contrast, step


def new(policy):
    return Bank(mode="suspended", policy=policy, **SCOPE)


class BypassTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        specs = next(s for name, _, s, _ in cells() if name == "D_cycle5")
        cls.keys = list(map(form, specs[:5]))

    def filled(self, policy="alternate"):
        bank = new(policy)
        for case in self.keys:
            bank.step(case, CAP, **SCOPE)
        return bank

    def test_two_recordings_and_order_corruption(self):
        for run in (1, 2):
            path = ROOT / "results" / f"recheck-bypass-{run}.jsonl"
            rows = list(map(json.loads, path.read_text().splitlines()))
            verify(rows)
            block = rows[0]["wall_cpu_ns"][0]
            rows[0]["wall_cpu_ns"][0] = dict(reversed(list(block.items())))
            with self.assertRaises(ValueError):
                verify(rows)

    def test_state_barriers(self):
        for kwargs in (dict(SCOPE, stream="other"), dict(SCOPE, principal="other")):
            bank = self.filled()
            with patch.object(profile, "recheck") as check, patch.object(profile, "evaluate") as full:
                result = bank.step(self.keys[0], CAP, **kwargs)
                self.assertEqual((result.route, result.used), ("OUTSIDE_STREAM", 0))
                check.assert_not_called()
                full.assert_not_called()
            self.assertFalse(bank._entries)
            self.assertFalse(bank._skipped)
        for case, cap in ((self.keys[0], 0), (replace(self.keys[0], schema="outside"), CAP)):
            bank = self.filled()
            result = bank.step(case, cap, **SCOPE)
            self.assertEqual(result.decision.status, "UNKNOWN")
            self.assertFalse(bank._entries)
            self.assertFalse(bank._skipped)
            self.assertEqual(bank.step(self.keys[0], CAP, **SCOPE).route, "INITIAL")

    def test_fail_closed_after_exception(self):
        bank = self.filled()
        with patch.object(profile, "recheck", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                bank.step(self.keys[0], CAP, **SCOPE)
        self.assertFalse(bank._entries)
        self.assertFalse(bank._skipped)
        bank = self.filled()
        with self.assertRaises(ValueError):
            bank.step(self.keys[1], True, **SCOPE)
        self.assertFalse(bank._entries)

    def test_failed_check_charged_once(self):
        bank = self.filled()
        case = self.keys[0]
        lane = bank._entries[_exact_key(case)]
        good = lane._receipt
        lane._receipt = replace(good, allow=replace(good.allow, certificate=(1,)))
        with patch.object(profile, "evaluate", wraps=profile.evaluate) as full:
            outcome = bank.step(case, CAP, **SCOPE)
        self.assertEqual(outcome.route, "FALLBACK")
        self.assertGreater(outcome.recheck_ticks, 0)
        self.assertEqual(full.call_args.args[1], CAP - outcome.recheck_ticks)
        self.assertEqual(outcome.decision, good)
        self.assertEqual(outcome.used, good.used + outcome.recheck_ticks)

    def replay(self, policy, suffix):
        bank = new(policy)
        for i in INITIAL:
            bank.step(self.keys[i], CAP, **SCOPE)
        order, flag, checked = INITIAL, False, 0
        for i in suffix:
            order, flag, hit = step(order, flag, i, policy)
            answer = bank.step(self.keys[i], CAP, **SCOPE)
            self.assertEqual(answer.route == "RECHECKED", bool(hit))
            self.assertEqual(bank._skipped, flag)
            self.assertEqual(tuple(bank._entries), tuple(_exact_key(self.keys[k]) for k in order))
            checked += hit
        return checked

    def test_finite_model_and_extreme_witnesses(self):
        rng = Random(540)
        trace = [rng.randrange(5) for _ in range(512)]
        for policy in POLICIES:
            self.replay(policy, trace)
            if policy == "lru":
                continue
            counts, witnesses = contrast(policy)
            self.assertEqual(sum(counts.values()), 5 ** 8)
            self.assertEqual(sum(g * n for g, n in counts.items()), 0)
            for gain, suffix in witnesses.items():
                self.assertEqual(self.replay(policy, suffix) - self.replay("lru", suffix), gain)
