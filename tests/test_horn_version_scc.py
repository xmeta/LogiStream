import json
from random import Random
import unittest
from unittest.mock import patch

from reproduction.horn_version_scc import Session
from reproduction.horn_version_scc_dev import RESULT, report


def closure(rules, facts):
    known = set(facts)
    while True:
        step = {h for h, body in rules if known.issuperset(body)}
        if step <= known:
            return known
        known |= step


class VersionTests(unittest.TestCase):
    def test_all_tables_with_mixed_edits(self):
        rng = Random(568)
        for _ in range(300):
            rules = tuple((rng.randrange(8), tuple(rng.choices(range(8), k=rng.randrange(4))))
                          for _ in range(rng.randrange(20)))
            s = Session(rules, range(8))
            for h, body in rules:
                self.assertTrue(all(s.index[x] <= s.index[h] for x in body))
            facts = set()
            for mask in range(16):
                goal = rng.randrange(8)
                new = {j for j in range(4) if mask & (1 << j)}
                edits = tuple(new ^ facts)
                before = s.snapshot
                self.assertEqual(s.ask(edits, goal, check_cap=0).status, "UNKNOWN")
                self.assertIs(before, s.snapshot)
                a = s.ask(edits, goal)
                facts = new
                oracle = closure(rules, facts)
                self.assertEqual(s.snapshot.facts, facts)
                self.assertEqual({x for table in s.snapshot.tables for x in table.proof}, oracle)
                self.assertEqual(a.status, "VERIFIED" if goal in oracle else "NONDERIVED")

    def test_new_proof_through_old_consumer(self):
        rules = ((2, (0,)), (3, (2,)), (2, (3,)), (3, (1,)), (4, (2, 3)))
        s = Session(rules, (0, 1))
        self.assertEqual(s.ask((0,), 4).certificate, (0, 1, 4))
        first = s.snapshot
        self.assertEqual(s.ask((0, 1), 4, check_cap=1).status, "UNKNOWN")
        self.assertIs(s.snapshot, first)
        a = s.ask((0, 1), 4)
        self.assertEqual((a.version, a.certificate), (2, (3, 2, 4)))
        self.assertIs(s.snapshot.tables[s.index[4]], first.tables[s.index[4]])
        self.assertEqual(s.snapshot.tables[s.index[2]].stamp, 2)
        self.assertEqual(s.ask((1,), 4).status, "NONDERIVED")
        self.assertEqual(s.ask((0, 0), 2).status, "NONDERIVED")
        self.assertEqual(s.visited, 0)

    def test_invalid_update_or_bad_certificate_cannot_publish(self):
        s = Session(((1, (0,)),), (0,))
        s.ask((), 1)
        before = s.snapshot
        for edits in ((0, 2), (True,)):
            with self.assertRaises(ValueError):
                s.ask(edits, 1)
        with patch.object(s, "_candidate", return_value=(True, ())):
            with self.assertRaises(ValueError):
                s.ask((0,), 1)
        self.assertIs(before, s.snapshot)
        with self.assertRaises(TypeError):
            before.tables[0].proof[1] = 0

    def test_deep_and_duplicate_premises(self):
        s = Session(((i+1, (i, i)) for i in range(1200)), (0,))
        self.assertEqual(s.ask((0,), 1200).certificate, tuple(range(1200)))
        self.assertEqual(len(s.ask((0,), 1200).certificate), 1201)

    def test_saved_counts_and_density_counterexample(self):
        rows = list(map(json.loads, RESULT.read_text().splitlines()))
        self.assertEqual(len(list(report(rows))), 6)
        dense = next(r["stats"] for r in rows if r["name"] == "dense")
        local = dense["local"]
        self.assertLess(local["peak"] / local["groups"], .1)
        self.assertLess(local["largest"] / 257, .2)
        self.assertGreater(local["scans"] / dense["full"]["scans"], .7)
