"""Hand audit of the two fixed traces."""
import unittest

from reproduction.paired_worlds_dev import _trace
from reproduction.selective_replay_dev import produce, report


class SelectiveTests(unittest.TestCase):
    def test_decisions(self):
        clean = {"ancestor(b,c)", "ancestor(b,e)", "ancestor(d,c)"}
        disputed = {"ancestor(a,b)", "ancestor(a,c)", "ancestor(a,e)"}
        for right, correction in enumerate((("a", "b"), ("a", "d"))):
            trace = produce(correction)
            self.assertEqual(tuple(f for f, _ in trace[:4]), _trace(correction))
            self.assertEqual(len(trace), 8)
            for step, (_, decisions) in enumerate(trace, 1):
                base = clean.copy()
                if right and step >= 4:
                    base.add("ancestor(a,d)")
                if right and step in (4, 8):
                    base.add("ancestor(a,c)")
                allow = {
                    "all": not (right and step in (4, 8)),
                    "rows": step in ((1, 2, 6) if right else (1, 2, 5, 6, 7)),
                    "sources": step in ((1,) if right else (1, 5, 6, 7)),
                }
                for name, yes in allow.items():
                    self.assertEqual(decisions[name], base | disputed if yes else base)

    def test_denominators(self):
        result = report()
        self.assertEqual(sum(r["stale_rejected"] for r in result["rows"]), 86)
        for name, answered, wrong, lucky in (("all", 97, 12, 6), ("rows", 79, 6, 3),
                                            ("sources", 70, 2, 1)):
            self.assertEqual(result["totals"][name], dict(queries=1024, answered=answered,
                             wrong=wrong, lucky=lucky, held=97-answered, absent=927))
