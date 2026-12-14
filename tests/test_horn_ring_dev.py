import unittest

from reproduction.horn_budget_solver import oracle, run
from reproduction.horn_ring_dev import CAPS, ROUTES, cases, compare


class RingTests(unittest.TestCase):
    def test_structure_and_pairs(self):
        rows = dict(cases())
        self.assertEqual(len(rows), 12)
        for (size, shared, support), q in rows.items():
            pair = rows[size, shared, not support]
            self.assertEqual(q.rules, pair.rules)
            self.assertEqual(q.facts ^ pair.facts, {30, 31})
            self.assertEqual(len(q.facts), 9)
            self.assertEqual(oracle(q), support)
            self.assertEqual(len(q.rules), 17)
            self.assertEqual(sum(len(body) for _, body in q.rules), 25)
            self.assertEqual(len({body[0] for _, body in q.rules[:8]}),
                             1 if shared else 8)
            edges = {(h, b) for h, body in q.rules for b in body}
            for mid in range(32):
                heads = {a for a, b in edges if b == mid}
                deps = {b for a, b in edges if a == mid}
                edges.update((a, b) for a in heads for b in deps)
            self.assertEqual({a for a, b in edges if a == b}, set(range(8 - size, 8)))

    def test_last_check_tick_required(self):
        for (_, _, support), q in cases():
            for route in ROUTES:
                row = run(q, route, 320)
                self.assertEqual(row["status"], "VERIFIED" if support else "NONDERIVED")
                self.assertEqual(row["index"], 42)
                self.assertGreater(row["check"], 0)
                self.assertEqual(row["used"], sum(row[k] for k in
                                                  ("index", "slice", "search", "check")))
                short = run(q, route, row["used"] - 1)
                self.assertEqual((short["status"], short["stop"]), ("UNKNOWN", "check"))

    def test_paired_changes(self):
        for cap, expected in zip(CAPS, ((0, 0), (0, 0), (2, 2), (4, 2),
                                        (6, 0), (2, 0), (0, 0), (0, 0)), strict=True):
            report = compare(cap)
            self.assertEqual((len(report["recovered"]), len(report["lost"])), expected)
            for row in report["routes"].values():
                self.assertEqual(row["positive"] + row["negative"] + row["unknown"], 12)
        self.assertEqual(compare(160)["lost"], [(0, False, False), (0, False, True)])
        self.assertEqual(compare(160)["recovered"],
                         [(n, True, p) for n in (2, 8) for p in (False, True)])
