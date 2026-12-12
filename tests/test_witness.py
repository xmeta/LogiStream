from dataclasses import replace
import json
from pathlib import Path
from itertools import product
import unittest
from unittest.mock import patch

from logistream.core.ledger import GENESIS, RULES
from logistream.core.semantic_core import PreparedRules, Snapshot
from logistream.core.witness import solve_witness


def snapshot(edges):
    return Snapshot(0, frozenset(("parent", a, b) for a, b in edges), RULES)


def distances(vertices, edges):
    # Independent Floyd-Warshall oracle. Never seed diagonal with zero.
    costs = {(x, y): 1 if (x, y) in edges else 99 for x, y in product(vertices, repeat=2)}
    for k, x, y in product(vertices, repeat=3):
        costs[x, y] = min(costs[x, y], costs[x, k] + costs[k, y])
    return costs


class TestWitness(unittest.TestCase):
    def test_paired_archives(self):
        from reproduction.witness_study import summarize
        root = Path(__file__).resolve().parents[1] / "results"
        original, prepared = [json.loads((root / f"witness-v{v}.json").read_bytes())["rows"]
                              for v in (1, 2)]
        for rows in (original, prepared):
            report = summarize(rows)
            self.assertEqual(report["graphs"]["witness"]["nodes"], 920)
        for a, b in zip(original, prepared, strict=True):
            for route in ("scan", "witness"):
                self.assertEqual(a[route][1:], b[route][1:])
        original[0]["witness"][1] = "VERIFIED"
        with self.assertRaises(ValueError):
            summarize(original)

    def test_prepared_rules_require_identical_validated_tuple(self):
        prepared = PreparedRules(RULES)
        facts = frozenset({("parent", "a", "b")})
        for rules in ((), RULES, RULES[::-1], tuple(list(RULES))):
            snap = Snapshot(7, facts, rules, prepared)
            self.assertEqual(snap.identity, Snapshot(7, facts, rules).identity)
            self.assertEqual(hasattr(snap, "_suffix"), rules is RULES)
        for invalid in ((("broken", ()),), ((("parent", "a", "b"), []),)):
            with self.assertRaises(ValueError):
                PreparedRules(invalid)
            with self.assertRaises(ValueError):
                Snapshot(0, facts, invalid, prepared)
        with self.assertRaises(ValueError):
            Snapshot(-1, facts, RULES, prepared)
        with self.assertRaises(ValueError):
            Snapshot(0, frozenset({("bad",)}), RULES, prepared)
        empty = Snapshot(0, frozenset(), (), PreparedRules(()))
        self.assertEqual(empty.identity, Snapshot(0, frozenset(), ()).identity)

    def test_all_three_vertex_graphs(self):
        vertices = "abc"
        pairs = list(product(vertices, repeat=2))
        for mask in range(1 << len(pairs)):
            edges = {e for i, e in enumerate(pairs) if mask & (1 << i)}
            snap = snapshot(edges)
            for (a, b), length in distances(vertices, edges).items():
                text = f"ancestor({a},{b})"
                result = solve_witness(snap, GENESIS, text)
                self.assertEqual(result.status, "VERIFIED" if length < 99 else "NONDERIVED")
                self.assertEqual(result.recheck(snap, GENESIS, text), length < 99)
                self.assertLessEqual(result.attempts, 2 * len(edges))
                if length < 99:
                    self.assertEqual(result.depth, length)
                    self.assertEqual(len(result.proof), 2 * length)

    def test_limits_and_context(self):
        snap = snapshot(["ab", "bc"])
        text = "ancestor(a,c)"
        for key, limit in (("fuel", 4), ("max_depth", 2), ("max_checks", 1)):
            for bad in (-1, float("nan"), True):
                with self.assertRaises(ValueError):
                    solve_witness(snap, GENESIS, text, **{key: bad})
            self.assertEqual(solve_witness(snap, GENESIS, text, **{key: limit-1}).status, "UNKNOWN")
            self.assertEqual(solve_witness(snap, GENESIS, text, **{key: limit}).status, "VERIFIED")
        self.assertEqual(solve_witness(snap, GENESIS, "ancestor(d,c)", fuel=3).status, "UNKNOWN")
        with self.assertRaises(ValueError):
            solve_witness(replace(snap, rules=RULES[:-1]), GENESIS, text)
        with patch("logistream.core.witness.verify", return_value=False):
            answer = solve_witness(snap, GENESIS, text)
            self.assertEqual((answer.status, answer.proof), ("UNKNOWN", ()))
        answer = solve_witness(snap, GENESIS, text)
        self.assertFalse(answer.recheck(snapshot(["ab"]), GENESIS, text))
        self.assertFalse(answer.recheck(snap, GENESIS, "ancestor(b,c)"))
