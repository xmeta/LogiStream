import json
from random import Random
import unittest

from reproduction.horn_budget_solver import Query
from reproduction.horn_cdph import Session
from reproduction.horn_cdph_dev import RESULT, fixture, report
from reproduction.horn_original_check import check_original


def closure(rules, facts):
    known = set(facts)
    while True:
        n = len(known)
        for head, body in rules:
            if known.issuperset(body):
                known.add(head)
        if len(known) == n:
            return known


class CDPHTests(unittest.TestCase):
    def test_all_subsets_and_minimality(self):
        # Draw programs, then exhaust every assignment of the four input atoms.
        # Heads may be inputs. Empty/duplicate bodies and cycles are intentional.
        rng = Random(566)
        inputs = range(4)
        states = [frozenset(i for i in inputs if mask & (1 << i)) for mask in range(16)]
        for _ in range(500):
            rules = tuple((rng.randrange(7), tuple(rng.choices(range(7), k=rng.randrange(4))))
                          for _ in range(rng.randrange(18)))
            goal = rng.randrange(7)
            truth = {s: closure(rules, s) for s in states}
            session = Session(rules, goal, inputs, (), width=16)
            self.assertIsNone(session.fallback)
            for atom, supports in session.supports.items():
                exact = {s for s in states if atom in truth[s] and
                         all(atom not in truth[s - {i}] for i in s)}
                self.assertEqual(set(supports), exact)
            for s, proof in zip(session.supports[goal], session.proofs, strict=True):
                self.assertEqual(check_original(Query(s, rules, goal), True, proof, 10000)[0],
                                 "VERIFIED")
            compact = Session(rules, goal, inputs, (), width=16, compact=True)
            narrow = Session(rules, goal, inputs, (), width=1, work=8)
            for version, facts in enumerate(states, 1):
                yes = goal in truth[facts]
                for t in (session, narrow, compact):
                    result = t.ask(t.facts ^ facts)
                    self.assertEqual((t.facts, result.version), (facts, version))
                    self.assertEqual(result.status, "VERIFIED" if yes else "NONDERIVED")
                    self.assertEqual(check_original(Query(facts, rules, goal), yes,
                                                    result.certificate, 10000)[0], result.status)
                    self.assertEqual(t.missing, tuple(len(s - facts)
                                                      for s in t.supports.get(goal, ())))

    def test_terminal_factorization(self):
        rules, goal, inputs, _ = fixture("product")
        t = Session(rules, goal, inputs, (), factor=True)
        self.assertIsNone(t.fallback)
        self.assertEqual(len(t.proofs), 16)
        # All 256 minimal supports, each followed by deletion of a required leaf.
        for mask in range(256):
            facts = {2*i + ((mask >> i) & 1) for i in range(8)}
            positive = t.ask(t.facts ^ facts)
            self.assertEqual(positive.status, "VERIFIED")
            self.assertEqual(len(positive.certificate), 9)
            self.assertEqual(t.ask((min(facts),)).status, "NONDERIVED")
        rules, goal, inputs, _ = fixture("product32")
        t = Session(rules, goal, inputs, (), factor=True)
        self.assertEqual((t.fallback, len(t.proofs)), (None, 64))
        self.assertEqual(t.ask(range(0, 64, 2)).status, "VERIFIED")

    def test_cut_size_and_check_budget(self):
        rules, goal, inputs, _ = fixture("product32")
        broad = Session(rules, goal, inputs, (), factor=True)
        compact = Session(rules, goal, inputs, (), factor=True, compact=True)
        answer = compact.ask(())
        self.assertEqual(answer.certificate, frozenset((200, 100, 0, 1)))
        self.assertEqual(broad.ask((), check_cap=answer.check_ticks).status, "UNKNOWN")
        self.assertEqual(broad.version, 0)
        self.assertEqual(len(broad.ask(()).certificate), 97)

    def test_shared_premises_and_goal_feedback(self):
        rules = ((3, (0,)), (4, (3, 1)), (5, (3, 2)), (6, (4, 5, 4)))
        t = Session(rules, 6, (0, 1, 2, 6), (), factor=True)
        self.assertEqual(t.ask((0, 1, 2)).certificate, (0, 1, 2, 3))
        self.assertEqual(t.ask((0,)).status, "NONDERIVED")
        self.assertEqual(t.ask((6,)).certificate, ())
        for extra in (((3, (6,)),), ((6, (2,)),)):
            t = Session(rules + extra, 6, (0, 1, 2), (), factor=True)
            self.assertIsNone(t.split)
            self.assertEqual(t.ask((1,)).status, "NONDERIVED")
            self.assertEqual(t.ask((0, 2)).status, "VERIFIED")

    def test_factored_truth_tables(self):
        rng = Random(567)
        inputs = range(4)
        for _ in range(120):
            rules = tuple((rng.randrange(7), tuple(rng.choices(range(7), k=rng.randrange(4))))
                          for _ in range(12)) + ((7, tuple(rng.choices(range(7), k=4))),)
            t = Session(rules, 7, inputs, (), factor=True)
            for mask in range(16):
                facts = frozenset(i for i in inputs if mask & (1 << i))
                yes = 7 in closure(rules, facts)
                result = t.ask(t.facts ^ facts)
                self.assertEqual(result.status, "VERIFIED" if yes else "NONDERIVED")

    def test_withdraw_external_seeds_from_cycle(self):
        rules = ((2, (3,)), (3, (2,)), (2, (0,)), (3, (1,)))
        t = Session(rules, 3, (0, 1), (0, 1))
        self.assertEqual(t.ask((0,)).status, "VERIFIED")
        cut = t.ask((1,))
        self.assertEqual(cut.status, "NONDERIVED")
        self.assertEqual(cut.certificate, frozenset(range(4)))
        self.assertEqual(t.ask((0,)).status, "VERIFIED")

    def test_fallback_discards_partial_tables(self):
        for name, why, work in (("wide", "width", 10000), ("product", "width", 10000),
                                ("chain", "work", 1)):
            rules, goal, inputs, batches = fixture(name)
            t = Session(rules, goal, inputs, (), work=work)
            self.assertEqual(t.fallback, why)
            self.assertFalse(t.supports or t.proofs or t.reverse or t.missing)
            for edits in batches[:12]:
                result = t.ask(edits)
                self.assertEqual(result.status == "VERIFIED", goal in closure(rules, t.facts))

    def test_atomic_edits_and_recheck(self):
        t = Session(((2, (0, 1)),), 2, (0, 1), (0,))
        initial = (t.version, t.facts, t.missing)
        for edits in ((1, 3), (1, True)):
            with self.assertRaises(ValueError):
                t.ask(edits)
            self.assertEqual((t.version, t.facts, t.missing), initial)
        for edits in ((1,), (1, 1)):
            ans = t.ask(edits, check_cap=1)
            self.assertEqual((ans.status, ans.certificate), ("UNKNOWN", None))
            self.assertEqual((t.version, t.facts, t.missing), initial)
        t.proofs = ((9,),)
        with self.assertRaises(ValueError):
            t.ask((1,))
        self.assertEqual((t.version, t.facts, t.missing), initial)

    def test_negative_candidate_must_pass_original_rules(self):
        t = Session(((2, (0,)),), 2, (0,), (0,))
        t.missing = (1,)
        with self.assertRaises(ValueError):
            t.ask(())
        self.assertEqual(t.version, 0)

    def test_low_budget_fact_and_generator_snapshot(self):
        t = Session(((1, ()),), 1, (0, 1), ())

        def edits():
            yield 0
            t.ask((1,))

        ans = t.ask(edits(), check_cap=1)
        self.assertEqual((ans.version, t.facts, ans.certificate), (2, frozenset((0, 1)), ()))

    def test_long_chain_no_recursive_traversal(self):
        t = Session(((i+1, (i,)) for i in range(1500)), 1500, (0,), ())
        self.assertEqual(t.ask((0,)).certificate, tuple(range(1500)))

    def test_paired_records(self):
        _, *rows = map(json.loads, RESULT.read_text().splitlines())
        self.assertEqual(len(list(report(rows))), 9)
        rows[0]["audit"]["cdph"][0]["VERIFIED"] += 1
        with self.assertRaises(ValueError):
            next(report(rows))
