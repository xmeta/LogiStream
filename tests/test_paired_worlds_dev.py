import unittest

from reproduction.paired_worlds_dev import _trace, report


class PairedWorldsDev(unittest.TestCase):
    def test_formal_and_observation_denominators(self):
        counts = report()["totals"]
        self.assertEqual(counts, dict(queries=512, formal_matches=512, proofs=47,
                                     stale_rejected=36, active_reports=36, source_versions=32,
                                     wrong_reports=5, objections=6, wrong_objections=3,
                                     wrong_conclusions=6, true_via_wrong_premise=3,
                                     unproved_true=3))

    def test_prefix_invariance_and_changed_witness(self):
        left, right = _trace(("a", "b")), _trace(("a", "d"))
        self.assertEqual(left[:3], right[:3])
        self.assertNotEqual(left[3][0], right[3][0])
        self.assertEqual([len(f[1]) for f in left], [10, 11, 12, 15])
        for trace in (left, right):
            rows = [next(r for r in frame[2] if r.text == "ancestor(a,c)") for frame in trace]
            self.assertEqual([r.origins for r in rows[:3]], [(1, 5), (1, 5), (3, 5)])
            self.assertEqual([r.objections for r in rows[:3]], [(), (11,), (11,)])
            self.assertEqual(rows[3].origins, (5, 14) if trace is left else (9, 14))
            self.assertEqual(rows[3].objections, (11,) if trace is left else ())

    def test_conditional_success_is_not_empirical_truth(self):
        worlds = report()["worlds"]
        for frame in worlds["R"][:3]:
            self.assertEqual(frame["wrong"], ["ancestor(a,b)", "ancestor(a,e)"])
            self.assertEqual(frame["lucky"], ["ancestor(a,c)"])
            self.assertEqual(frame["missing"], ["ancestor(a,d)"])
        for frame in worlds["L"] + worlds["R"][3:]:
            self.assertEqual((frame["wrong"], frame["lucky"], frame["missing"]), ([], [], []))
