import json
import unittest

from reproduction.horn_adaptive_reduction import prepare
from reproduction.horn_adaptive_reduction_dev import fixture, report, RESULT
from reproduction.horn_backbone import omissions
from reproduction.horn_budget_solver import Query, oracle
from reproduction.horn_version_scc import Session


class AdaptiveReductionTests(unittest.TestCase):
    def test_single_query_skips_compilation(self):
        rules, goal, inputs, edits = fixture("cold")
        session = prepare(rules, inputs, revisions=len(edits))
        self.assertIs(type(session), Session)
        self.assertEqual(session.ask(edits[0], goal).status, "VERIFIED")

    def test_late_redundancy_is_retained(self):
        rules, goal, inputs, edits = fixture("late")
        self.assertEqual(len(omissions(rules)), 256)
        self.assertFalse(omissions(rules, adaptive=True))
        self.assertEqual(len(omissions(rules, adaptive=True, spread=True)), 256)
        session = prepare(rules, inputs, revisions=len(edits))
        facts = frozenset()
        for batch in edits:
            facts = facts.symmetric_difference(batch)
            result = session.ask(batch, goal)
            self.assertEqual(result.status == "VERIFIED", oracle(Query(facts, rules, goal)))

    def test_groups_receive_independent_decisions(self):
        rules, _, _, _ = fixture("mixed")
        for spread in (False, True):
            omitted = omissions(rules, adaptive=True, spread=spread)
            self.assertEqual(len(omitted), 128)
            self.assertEqual({rules[i][0] for i in omitted}, set(range(20, 24)))
            kept = tuple(r for i, r in enumerate(rules) if i not in omitted)
            for i in omitted:
                head, body = rules[i]
                self.assertTrue(oracle(Query(frozenset(body), kept, head)))

    def test_measurement_records(self):
        self.assertEqual(len(list(report(map(json.loads, RESULT.read_text().splitlines())))), 13)
