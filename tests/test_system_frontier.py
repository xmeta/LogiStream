from dataclasses import replace
from pathlib import Path
import unittest

from logistream.core.ledger import GENESIS, RULES
from logistream.core.semantic_core import Snapshot
from logistream.core.witness import WitnessSession
from reproduction.system_frontier import audit, execute, scenario


class Reuse(unittest.TestCase):
    def test_archive(self):
        folder = Path(__file__).resolve().parents[1] / "results/system-frontier"
        report = audit(folder)
        self.assertEqual(sum(r["n"] for v in report.values() for r in v["routes"].values()), 15000)
        for load in report.values():
            for route in load["routes"].values():
                self.assertEqual((route["correct"], route["false_accept"]), (route["n"], 0))
        followup = audit(folder.parent / "frontier-fast")
        self.assertEqual(sum(r["correct"] for v in followup.values() for r in v["routes"].values()), 5000)

    def test_never_trust_old_answer(self):
        snap = Snapshot(1, frozenset({("parent", "a", "b")}), RULES)
        session = WitnessSession()
        text = "ancestor(a,b)"
        first = session.query(snap, GENESIS, text)
        self.assertEqual(session.hits, 0)
        self.assertTrue(session.query(snap, GENESIS, text).recheck(snap, GENESIS, text))
        self.assertEqual(session.hits, 1)
        session._last = replace(first, proof=first.proof[:-1])
        self.assertEqual(session.query(snap, GENESIS, text), first)
        self.assertEqual(session.hits, 1)
        new_pin = "a" * 64
        self.assertEqual(session.query(snap, new_pin, text).tip, new_pin)
        self.assertEqual(session.hits, 1)
        self.assertEqual(session.query(snap, new_pin, "ancestor(a,c)").status, "NONDERIVED")
        self.assertIsNone(session._last)
        session.query(snap, new_pin, text)
        withdrawn = replace(snap, facts=frozenset())
        self.assertEqual(session.query(withdrawn, new_pin, text).status, "NONDERIVED")
        self.assertEqual(session.hits, 1)
        with self.assertRaises(ValueError):
            session.query(snap, None, text)

    def test_replay_with_retractions(self):
        for load, expected_hits in (("single", 0), ("repeat", 7), ("vary", 0), ("revoke", 3)):
            for case in range(7):
                raw, expected = scenario(13, case, load)
                actual, hits = execute("reuse", None, raw)
                self.assertEqual(hits, expected_hits)
                self.assertEqual([s[1] for s in actual], expected)
                self.assertEqual(actual, execute("witness", None, raw)[0])
                if load == "revoke":
                    self.assertEqual(expected, [True]*4 + [False]*4)
