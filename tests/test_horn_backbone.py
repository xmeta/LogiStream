import json
from random import Random
import unittest

from reproduction.horn_backbone import Session, Shortcuts, omissions
from reproduction.horn_backbone_dev import fixture, report, RESULT
from reproduction.horn_version_scc import Session as Original


def closure(rules, facts):
    known = set(facts)
    while True:
        new = {h for h, body in rules if known.issuperset(body)} - known
        if not new:
            return known
        known.update(new)


class BackboneTests(unittest.TestCase):
    def test_final_program_entails_each_removed_rule(self):
        rng = Random(569)
        for n in range(400):
            rules = tuple((rng.randrange(7), tuple(rng.choices(range(7), k=rng.randrange(5))))
                          for _ in range(18))
            t = Shortcuts(rules, range(7), threshold=1, work=rng.choice((0, 8, 32, 10000)))
            kept = [rule for i, rule in enumerate(rules) if i not in t.omitted]
            for i in t.omitted:
                h, body = rules[i]
                self.assertIn(h, closure(kept, body))
            facts = set()
            for mask in range(16):
                target = {i for i in range(4) if mask & (1 << i)}
                goal = rng.randrange(7)
                answer = t.ask(facts ^ target, goal)
                facts = target
                expected = closure(rules, facts)
                self.assertEqual({x for table in t.snapshot.tables for x in table.proof}, expected)
                self.assertEqual(answer.status, "VERIFIED" if goal in expected else "NONDERIVED")

    def test_circular_justifications_cannot_delete_each_other(self):
        rules = ((2, (0, 1)), (3, (0, 1)), (3, (2,)), (2, (3,)))
        self.assertEqual(omissions(rules, threshold=1), {1})
        self.assertEqual(omissions(rules, threshold=1, work=0), set())
        s = Session(rules, (0, 1), threshold=1)
        self.assertEqual(s.ask((0, 1), 3).certificate, (0, 2))
        self.assertEqual(s.ask((0,), 3).status, "NONDERIVED")

    def test_proof_shortcut_can_restore_a_decision(self):
        rules = ((3, (0, 1)), (2, (0,)), (3, (2,)))
        self.assertEqual(Original(rules, (0, 1)).ask((0, 1), 3, check_cap=4).status, "VERIFIED")
        s = Session(rules, (0, 1), threshold=1)
        self.assertEqual(s.ask((0, 1), 3, check_cap=4).status, "UNKNOWN")
        self.assertEqual(s.snapshot.version, 0)
        t = Shortcuts(rules, (0, 1), threshold=1)
        self.assertEqual(t.ask((0, 1), 3, check_cap=4).certificate, (0,))
        self.assertEqual(t.ask((1,), 3, check_cap=4).status, "UNKNOWN")
        self.assertEqual(t.snapshot.version, 1)
        self.assertEqual(t.ask((1,), 3).certificate, (1, 2))

    def test_splitting_false_cycle_and_preserving_cuts(self):
        rules, goal, inputs, _ = fixture("bridges")
        self.assertEqual(max(map(len, Original(rules, inputs).groups)), 256)
        t = Session(rules, inputs)
        self.assertEqual(max(map(len, t.groups)), 8)
        self.assertEqual(t.ask((0,), goal).status, "VERIFIED")
        self.assertEqual(t.ask((0,), goal).status, "NONDERIVED")
        self.assertEqual(t.visited, 2)

    def test_essential_rules(self):
        rules, _, _, _ = fixture("essential")
        self.assertFalse(omissions(rules))

    def test_records(self):
        rows = list(map(json.loads, RESULT.read_text().splitlines()))
        self.assertEqual(len(list(report(rows))), 11)
