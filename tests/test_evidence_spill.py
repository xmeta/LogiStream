from dataclasses import replace
from itertools import product
from random import Random
import unittest
from unittest.mock import patch

from reproduction.evidence_spill import (
    EMPTY, SIZE, SLOTS, Tier, _exact_key, decode, encode, native, tag,
)
from reproduction.evidence_spill_dev import CAP, SCOPE, check, keys, load


class SpillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = keys()

    def tier(self, policy="index", prefix=5):
        t = Tier(**SCOPE, mode="whole", policy=policy)
        self.addCleanup(t.clear)
        for case in self.pool[:prefix]:
            t.step(case, CAP, **SCOPE)
        return t

    def test_full_domain(self):
        codes = set()
        decisions = 0
        for schema, org, presence, value, availability in product(
                ("5.2.0", "7.1.0"), (None, "NCBITaxon:6239", "NCBITaxon:9606"),
                native.Presence, (None, "PATO:0000383", "PATO:0000384", "unknown"),
                native.Availability):
            case = native.FieldInput(schema, "tissue", org, presence, value, availability, True)
            code = tag(_exact_key(case))
            self.assertNotIn(code, codes)
            codes.add(code)
            for mode in native.MODES:
                d = native.evaluate(case, CAP, mode=mode)
                if d.status == "UNKNOWN":
                    continue
                decisions += 1
                raw = encode(code, d)
                self.assertEqual(len(raw), SIZE)
                restored = decode(code, raw)
                self.assertEqual(restored, replace(d, used=0))
                checked = native.recheck(case, restored, CAP)
                self.assertEqual(replace(checked, used=d.used), d)
        self.assertEqual(codes, set(range(216)))
        self.assertEqual(decisions, 69)
        self.assertEqual(tag(_exact_key(replace(self.pool[0], schema="invalid"))), EMPTY)

    def test_deferred_activation(self):
        with patch("reproduction.evidence_spill.TemporaryFile") as open_file:
            t = self.tier("defer", 0)
            for case in self.pool * 5:
                t.step(case, CAP, **SCOPE)
                self.assertLessEqual(len(t._ghosts), 4)
            open_file.assert_not_called()
        t.step(self.pool[0], CAP, **SCOPE)
        self.assertIsNone(t._shelf.file)
        t.step(self.pool[5], CAP, **SCOPE)
        self.assertIsNotNone(t._shelf.file)
        self.assertEqual(t._shelf.writes, 5)
        self.assertEqual(t.step(self.pool[6], CAP, **SCOPE).route, "RECHECKED")

    def test_ring_bounds_and_differential(self):
        rng = Random(546)
        banks = [self.tier(p, 0) for p in ("index", "scan", "defer")]
        for _ in range(300):
            case = rng.choice(self.pool)
            expected = native.evaluate(case, CAP, mode="whole")
            for t in banks:
                s = t._shelf
                before = s.reads
                r = t.step(case, CAP, **SCOPE)
                self.assertEqual(replace(r.decision, used=expected.used), expected)
                self.assertLessEqual(r.used, CAP)
                self.assertLessEqual(len(t._hot), 4)
                if s.file:
                    self.assertLessEqual(s.file.seek(0, 2), SIZE * SLOTS)
                if s.directory is not None:
                    self.assertLessEqual(s.reads - before, 1)
        self.assertGreater(banks[0]._shelf.writes, SLOTS)
        self.assertEqual(banks[0].promotions, banks[1].promotions)

    def test_file_errors_are_misses(self):
        case = self.pool[0]
        for fault in ("crc", "truncated", "closed"):
            t = self.tier()
            f = t._shelf.file
            f.seek(0)
            if fault == "crc":
                f.write(bytes(SIZE))
            elif fault == "truncated":
                f.truncate(4)
            else:
                f.close()
            r = t.step(case, CAP, **SCOPE)
            self.assertEqual(r.decision, native.evaluate(case, CAP, mode="whole"))
            self.assertEqual(t._shelf.errors, 1)
            self.assertTrue(f.closed)
        with patch("reproduction.evidence_spill.TemporaryFile", side_effect=OSError):
            t = self.tier()
            self.assertEqual(t._shelf.count, 0)
            self.assertEqual(t._shelf.errors, 1)

    def test_wrong_binding_or_proof_is_never_authority(self):
        case = self.pool[0]
        good = native.evaluate(case, CAP, mode="whole")
        bad_proof = replace(good, allow=replace(good.allow, certificate=(1,)))
        for bad in (replace(good, binding=b"wrong"), bad_proof):
            t = self.tier()
            f = t._shelf.file
            f.seek(0)
            f.write(encode(tag(_exact_key(case)), bad))
            with patch.object(native, "evaluate", wraps=native.evaluate) as full:
                r = t.step(case, CAP, **SCOPE)
                self.assertEqual(full.call_args.args[1], CAP - r.recheck_ticks)
            self.assertEqual(r.route, "FALLBACK")
            self.assertEqual(r.decision, good)
            self.assertEqual(r.used, r.recheck_ticks + good.used)
            self.assertEqual(t.promotions, 0)
        self.assertGreater(r.recheck_ticks, 0)

    def test_scope_budget_and_exception_clear_everything(self):
        for reason in ("stream", "principal", "cap", "bad_cap", "exception"):
            t = self.tier()
            f = t._shelf.file
            if reason == "exception":
                with patch.object(native, "recheck", side_effect=RuntimeError):
                    with self.assertRaises(RuntimeError):
                        t.step(self.pool[0], CAP, **SCOPE)
            elif reason == "bad_cap":
                with self.assertRaises(ValueError):
                    t.step(self.pool[0], True, **SCOPE)
            elif reason == "cap":
                r = t.step(self.pool[0], 1, **SCOPE)
                self.assertEqual(r.decision.status, "UNKNOWN")
                self.assertLessEqual(r.used, 1)
            else:
                with patch.object(t._shelf, "get") as probe:
                    r = t.step(self.pool[0], CAP, **dict(SCOPE, **{reason: "other"}))
                    probe.assert_not_called()
                    self.assertEqual(r.route, "OUTSIDE_STREAM")
            self.assertFalse(t._hot)
            self.assertTrue(f.closed)
            self.assertEqual(t._shelf.directory, bytes([EMPTY]) * SLOTS)
        t = self.tier("defer")
        self.assertTrue(t._ghosts)
        t.step(self.pool[1], 0, **SCOPE)
        self.assertFalse(t._ghosts)

    def test_recorded_blocks(self):
        rows = load()
        self.assertEqual(len(list(check(rows))), 18)
        rows[0]["stats"]["index"]["reads"] += 1
        with self.assertRaises(ValueError):
            list(check(rows))

    def test_phase_order_and_rotations(self):
        from reproduction.evidence_spill_limits import observe, rotations
        cold = observe("defer", self.pool * 5)
        self.assertEqual(cold[1:], (0, 0, 0, 0))
        for offset, indexed, deferred in rotations():
            with self.subTest(offset=offset):
                self.assertEqual(deferred[1], SIZE * SLOTS)
                self.assertGreater(deferred[4], 8)
                self.assertLess(deferred[4], indexed[4])
                self.assertGreater(deferred[2], indexed[2])

    def test_first_activation_matches_shadow_lru(self):
        # Until activation the four evictions extend the four hot keys
        # to an exact eight-entry LRU stack, even across intervening hits.
        rng = Random(547)
        for _ in range(50):
            t = self.tier("defer", 0)
            stack = []
            for _ in range(80):
                case = rng.choice(self.pool)
                code = tag(_exact_key(case))
                activate = code in stack[:-4]
                if code in stack:
                    stack.remove(code)
                stack = (stack + [code])[-8:]
                t.step(case, CAP, **SCOPE)
                if activate:
                    self.assertIsNotNone(t._shelf.file)
                    self.assertFalse(t._ghosts)
                    break
                self.assertIsNone(t._shelf.file)
                self.assertEqual(list(t._ghosts) + list(map(tag, t._hot)), stack)
            t.clear()
