import json
from random import Random
import unittest

from reproduction import horn_choice_live as live
from reproduction.horn_choice import ARMS, Choice, dispatch, signature
from reproduction.horn_choice_dev import RESULT, cases, execute, report


class ChoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = dict(cases())

    def test_density_distinguishes_identical_rules(self):
        a, b = self.data["stable24"], self.data["toggle24"]
        self.assertEqual(a[:3], b[:3])
        self.assertEqual(signature(a, False), signature(b, False))
        self.assertNotEqual(signature(a, True), signature(b, True))

    def test_bounded_noise(self):
        rng = Random(567)
        for p in ("all", "pair", "density"):
            for _ in range(40):
                model = Choice(p)
                base = {a: rng.randrange(100, 200) for a in model.arms}
                for n in range(40):
                    costs = {a: x + rng.randint(-5, 5) for a, x in base.items()}
                    d = model.select(self.data["chain"])
                    if n < 2*len(base):
                        self.assertEqual(d[1], model.arms[n % len(base)])
                    else:
                        self.assertLessEqual(base[d[1]] - min(base.values()), 10)
                        self.assertLessEqual(costs[d[1]] - min(costs.values()), 20)
                    model.observe(d, costs[d[1]])
                self.assertTrue(all(len(x) <= 5 for x in model.history[d[0]].values()))

    def test_unseen_improvement_can_remain_hidden(self):
        m = Choice("pair")
        for i in range(50):
            d = m.select(self.data["wide"])
            if i >= 4:
                self.assertEqual(d[1], "compact")
            # After the probes, repair becomes faster but is never observed.
            m.observe(d, 10 if d[1] == "compact" else (20 if i < 4 else 1))

    def test_lru_and_bad_feedback(self):
        m = Choice("all", capacity=2)
        for n in ("chain", "short", "chain", "mixed"):
            d = m.select(self.data[n])
            m.observe(d, 10)
        self.assertEqual(len(m.history), 2)
        self.assertEqual(m.select(self.data["short"])[1], "rebuild")
        self.assertEqual(m.select(self.data["chain"])[1], ARMS[2])
        for x in (-1, 0, True):
            with self.assertRaises(ValueError):
                m.observe(d, x)

    def test_dispatch_is_single_arm(self):
        model = Choice("all")
        called = []

        def checked(case, arm):
            called.append(arm)
            return execute(case, arm, audit=True)

        def failed(case, arm):
            raise ValueError("invalid certificate")

        with self.assertRaises(ValueError):
            dispatch(model, self.data["withdraw"], failed)
        self.assertFalse(model.history)
        for expected in ARMS:
            arm, (counts, _) = dispatch(model, self.data["withdraw"], checked)
            self.assertEqual(arm, expected)
            self.assertEqual((counts["VERIFIED"], counts["NONDERIVED"]), (256, 128))
        self.assertEqual(tuple(called), ARMS)

    def test_saved_online_choices(self):
        records = list(map(json.loads, RESULT.read_text().splitlines()))
        self.assertEqual(len(list(report(records))), 21)
        records[1]["steps"][0][2]["pair"][0] = "repair"
        with self.assertRaises(ValueError):
            list(report(records))

    def test_probe_aliasing(self):
        # Even jobs: compact=1 vs repair=2. Odd: compact=3 vs repair=20.
        # Reverse the stream so pair samples compact only at 3, repair only at 2.
        for p, expected in (("pair", "repair"), ("balanced", "compact")):
            model = Choice(p)
            for i in range(4):
                d = model.select(self.data["chain"])
                costs = (3, 20) if i % 2 == 0 else (1, 2)
                model.observe(d, costs[model.arms.index(d[1])])
            self.assertEqual(model.select(self.data["chain"])[1], expected)

    def test_live_records(self):
        rows = list(map(json.loads, live.RESULT.read_text().splitlines()))
        self.assertEqual(len(list(live.report(iter(rows)))), 3)
        rows[0]["block"]["pair"][1][0][1] = 0
        with self.assertRaises(ValueError):
            list(live.report(iter(rows)))
