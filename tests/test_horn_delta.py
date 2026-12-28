from itertools import product
import json
from pathlib import Path
import random
import unittest

from reproduction.horn_alternatives import A, RULES
from reproduction.horn_budget_solver import Query, oracle
from reproduction.horn_delta import MODES, Session
from reproduction.horn_original_check import check_original


class DeltaTests(unittest.TestCase):
    def test_saved_timing_runs_have_matching_work_and_coverage(self):
        root = Path(__file__).resolve().parents[1] / "results"
        rows = [json.loads(line) for line in (root / "horn-delta-dev.jsonl").read_text().splitlines()]
        timing = [json.loads(line) for line in (root / "horn-delta-time.jsonl").read_text().splitlines()]
        by_key = {(d["case"], d["cap"]): d for d in rows}
        self.assertEqual(set(by_key), set(product(("restore", "distinct", "walk"), (128, 256, 512, 2048))))
        self.assertEqual({r["case"] for r in timing}, {"restore", "distinct", "walk"})
        for d in rows:
            base = d["stats"]["warm"]["decided"]
            self.assertEqual(d["stats"]["monotone"]["lost"], 0)
            for mode in MODES:
                v = d["stats"][mode]
                self.assertEqual(v["decided"], base - v["lost"] + v["gained"])
        for r in timing:
            self.assertEqual(r["cap"], 2048)
            d = by_key[r["case"], r["cap"]]
            for mode in MODES:
                self.assertEqual(d["stats"][mode]["decided"], d["questions"])
                self.assertEqual(r["ticks"][mode], d["stats"][mode]["ticks"])
                self.assertEqual(len(r["elapsed_ns"][mode]), 2 * len(MODES))

    def test_repair_restores_both_polarities(self):
        session = Session(RULES, 8, A, "repair")
        for edits, expected, hit in (
            ((), "VERIFIED", False),
            ((1,), "NONDERIVED", False),
            ((0,), "NONDERIVED", True),
            ((1, 0), "VERIFIED", True),
            ((1,), "NONDERIVED", True),
            ((1,), "VERIFIED", True),
        ):
            status, _, _, replay = session.ask(edits, 128)
            self.assertEqual((status, replay), (expected, hit))

    def test_direction_and_dependency_differ(self):
        for mode in ("monotone", "drop", "repair"):
            s = Session(RULES, 8, A, mode)
            s.ask((), 128)
            self.assertTrue(s.ask((99,), 128)[3])
            self.assertEqual(s.ask((99,), 128)[3], mode != "monotone")
            self.assertEqual(s.ask((1,), 128)[0], "NONDERIVED")
            self.assertTrue(s.ask((4,), 128)[3])

    def test_budget_drop_can_make_a_shorter_proof_necessary(self):
        for mode in ("monotone", "drop", "repair"):
            s = Session(RULES, 8, A, mode)
            s.ask((), 128)
            self.assertEqual(s.ask((8,), 3), ("VERIFIED", (), 3, False))
            self.assertEqual(s.ask((0, 8), 128)[0], "NONDERIVED")

    def test_budget_drop_can_make_a_smaller_cut_necessary(self):
        rules = ((10, (0, 1)),) + tuple((i, (i + 1,)) for i in range(1, 9))
        for mode in ("monotone", "cut", "drop", "repair"):
            s = Session(rules, 10, (0,), mode)
            self.assertEqual(s.ask((), 128)[0], "NONDERIVED")
            status, cut, _, hit = s.ask((0,), 22)
            self.assertEqual((status, cut, hit), ("NONDERIVED", {0, 10}, False))

    def test_exhaustion_during_update_and_rejection_before_it(self):
        s = Session(RULES, 8, A, "repair")
        s.ask((), 128)
        for cap in (-1, 1, True, 4.0):
            with self.assertRaises(ValueError):
                s.ask((0, 1), cap)
            self.assertEqual(s.facts, set(A))
        self.assertEqual(s.ask((0, 1), 2), ("UNKNOWN", None, 2, False))
        self.assertEqual(s.facts, {4})
        self.assertEqual(s.entries, [])
        self.assertEqual(s.ask((), 128)[0], "NONDERIVED")

    def test_corrupt_replay_rejected(self):
        s = Session(RULES, 8, A, "monotone")
        s.ask((), 128)
        s.entries[0].cert = (999,)
        with self.assertRaises(ValueError):
            s.ask((), 128)

    def test_all_small_transitions_and_changing_budgets(self):
        # Cycles, repeated premises, empty proofs, empty bodies, missing producers.
        rules = ((2, (0, 0)), (2, (1,)), (1, (2,)), (3, ()))
        subsets = [frozenset(i for i in range(4) if mask & (1 << i)) for mask in range(16)]
        for first, second in product(subsets, repeat=2):
            edits = tuple(sorted(first ^ second))
            self.check_stream(rules, 2, first, [((), 128), (edits, 128), (edits, 128)])
        rng = random.Random(523)
        for _ in range(40):
            rules = tuple((rng.randrange(5), tuple(rng.choices(range(6), k=rng.randrange(4))))
                          for _ in range(8))
            stream = []
            for _ in range(64):
                edits = tuple(rng.choices(range(6), k=rng.randrange(5)))
                stream.append((edits, rng.randrange(len(edits), 70)))
            self.check_stream(rules, 2, (), stream)

    def check_stream(self, rules, goal, initial, stream):
        sessions = {mode: Session(rules, goal, initial, mode) for mode in MODES}
        facts = frozenset(initial)
        for edits, cap in stream:
            for atom in edits:
                facts ^= {atom}
            q = Query(facts, rules, goal)
            positive = oracle(q)
            answers = {}
            for mode, s in sessions.items():
                status, cert, ticks, hit = s.ask(edits, cap)
                answers[mode] = status
                self.assertEqual(s.facts, facts)
                self.assertLessEqual(ticks, cap)
                self.assertLessEqual(len(s.entries), 2 if mode == "repair" else 1)
                for e in s.entries:
                    missing = sum((a in facts) != e.positive for a in e.dependencies)
                    self.assertEqual(e.mismatches, missing)
                if status == "UNKNOWN":
                    self.assertIsNone(cert)
                    self.assertFalse(hit)
                else:
                    self.assertEqual(status, "VERIFIED" if positive else "NONDERIVED")
                    self.assertEqual(check_original(q, positive, cert, cap)[0], status)
            if answers["warm"] != "UNKNOWN":
                self.assertEqual(answers["warm"], answers["monotone"])
