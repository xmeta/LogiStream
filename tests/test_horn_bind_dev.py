import unittest

from reproduction.horn_bind_dev import MODES, _external, compare, stream


class HornBindDev(unittest.TestCase):
    def test_visits_and_decisions(self):
        for n in (0, 64):
            size = 11 + 2*n
            for mode in MODES:
                result = compare(n, mode)
                a, b = result["rebuild"], result["reuse"]
                self.assertEqual(a["output"], 8)
                self.assertEqual(b["output"], 8)
                self.assertEqual(result["positives"], 2 if mode == "edit" else 4)
                self.assertEqual(a["index"], 8*size)
                self.assertEqual(b["index"], size if mode in ("shared", "copy") else 8*size)
                visits = {"copy": size, "edit": size, "reverse": 1, "shared": 0}[mode]
                self.assertEqual(b["bind"], 8 + 7*visits)

    def test_distinct_identity_and_changed_geometry(self):
        a, b, *_ = stream(0, "copy")
        self.assertIsNot(a.rules, b.rules)
        self.assertEqual(a.rules, b.rules)
        base = tuple(stream(0, "shared"))[1]
        changed = tuple(stream(0, "edit"))[1]
        self.assertEqual((base.facts, base.goal), (changed.facts, changed.goal))
        self.assertTrue(_external(base, True, [0, 1, 4]))
        self.assertFalse(_external(changed, True, [0, 1, 4]))
        self.assertTrue(_external(changed, False, {4, 5, 6}))
        self.assertFalse(_external(base, False, {4, 5, 6}))
