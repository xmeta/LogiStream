import tempfile
import unittest
from unittest.mock import patch

from reproduction import symbolic_frontier as sf
from reproduction import symbolic_frontier_decision as sd
from reproduction import unified_audit as ua

GRAPHS = ("g1", "g2", "g3")
QUESTIONS = ua.VERSIONS * ua.QUESTIONS


class Measurement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = {k: ua.decode(*ua.SYNTHETIC[k]()) for k in ua.SYNTHETIC}

    def test_every_route_is_correct_on_every_synthetic_workload(self):
        for kind, (history, work) in self.inputs.items():
            for name, route in sf.routes(ua.FULL).items():
                with self.subTest(kind=kind, route=name):
                    times, ok = sf.run(route, history, work, ua.BUDGETS[0])
                    self.assertTrue(ok)
                    self.assertEqual(len(times), 4)
                    c = sf.check(route, history, work, ua.BUDGETS[0])
                    self.assertEqual(sd.failures(dict(check=c, ok=ok)), 0, c)
                    self.assertEqual(c["questions"], QUESTIONS)
                    if route.proofs:
                        self.assertEqual(c["forged"], 4 * QUESTIONS)

    def test_measure_keeps_every_repeat_and_the_check(self):
        history, work = self.inputs["chain"]
        with patch.object(sf, "REPEATS", 2):
            cells = sf.measure(sf.routes("V"), history, work, ua.BUDGETS[0], "test")
        for name, cell in cells.items():
            self.assertEqual(len(cell["times_ns"]), 2, name)
            self.assertTrue(cell["ok"] and not cell["timeout"], name)

    def test_normal_restart_restores_every_route(self):
        history, work = self.inputs["fork"]
        for name, route in sf.routes(ua.FULL).items():
            with tempfile.TemporaryDirectory() as d, self.subTest(route=name):
                found = sf.durable(route, history, work, ua.BUDGETS[0], d)
                self.assertTrue(found["same"])
                self.assertGreater(found["bytes"], 0)

    def test_the_confirmatory_run_needs_pinned_sources(self):
        self.assertEqual(sf.graphs(False), ())
        with self.assertRaises(KeyError):
            sf.symbolic_sources.load("go")


def cell(t, fail=0, timeout=False, repeats=sd.REPEATS):
    return dict(times_ns=[[0, 0, t, 0]] * repeats, ok=True, timeout=timeout,
                check=dict(questions=QUESTIONS, wrong=fail, rejected_valid=0, forged=4 * QUESTIONS,
                           accepted_forged=0, still_valid=0, errors=0))


def rows(time=None, rss=None, broken=(), graphs=GRAPHS):
    """L takes 100 and 10 MiB; comparators 200 and 20 MiB, unless overridden."""
    env = dict(confirm=True, dirty=False, commit="c", l=ua.FULL, python="3", platform="p")
    times, memory = [], []
    for g in graphs:
        for k in ua.KINDS:
            for s in sf.SEEDS:
                for b in ua.BUDGETS:
                    key = g, k, b
                    t = dict(L=100, **{"L/again": 100}, D=200, B1c=200, B2c=200, B3c=200,
                             B1=50, B2=60, B3=70)
                    t.update((time or {}).get(key, {}))
                    routes = {n: cell(v) for n, v in t.items()}
                    for n, c in broken:
                        if c == key or c is None:
                            routes[n] = cell(t[n], fail=1)
                    times.append(dict(environment=env, graph=g, kind=k, seed=s, budget=b,
                                      routes=routes))
                    m = dict(L=10, **{"L/again": 10}, D=20, B1c=20, B2c=20, B3c=20)
                    m.update((rss or {}).get(key, {}))
                    memory.append(dict(environment=env, graph=g, kind=k, seed=s, budget=b,
                                       rss={n: [[0, v * 2**20]] * sd.RSS_REPEATS
                                            for n, v in m.items()}))
    return times, memory


def every(value):
    return {(g, k, b): value for g in GRAPHS for k in ua.KINDS for b in ua.BUDGETS}


class Decision(unittest.TestCase):
    first = ("g1", "mixed", ua.BUDGETS[0])

    def test_not_dominated_anywhere_is_supported(self):
        self.assertEqual(sd.decide(*rows(), GRAPHS)["status"], "SUPPORTED")

    def test_dominated_everywhere_is_refuted(self):
        result = sd.decide(*rows(time=every(dict(B3c=90)), rss=every(dict(B3c=10))), GRAPHS)
        self.assertEqual(result["status"], "REFUTED")

    def test_memory_within_the_band_counts_against_l(self):
        result = sd.decide(*rows(time={self.first: dict(B1c=95)}, rss={self.first: dict(B1c=10.2)}),
                           GRAPHS)
        self.assertEqual(result["status"], "UNRESOLVED")
        self.assertEqual(result["dominated"], ["g1/mixed/%d" % ua.BUDGETS[0]])

    def test_a_faster_but_larger_comparator_does_not_dominate(self):
        result = sd.decide(*rows(time=every(dict(B1c=10))), GRAPHS)
        self.assertEqual(result["status"], "SUPPORTED")

    def test_a_failed_comparator_leaves_the_cell_undecidable(self):
        times, memory = rows(broken=[("B2c", self.first)])
        result = sd.decide(times, memory, GRAPHS)
        self.assertEqual(result["status"], "UNRESOLVED")
        self.assertEqual(len(result["undecidable"]), 1)
        # Even if every comparator fails everywhere, L is never supported.
        times, memory = rows(broken=[(n, None) for n in sd.COMPARATORS])
        self.assertEqual(sd.decide(times, memory, GRAPHS)["status"], "UNRESOLVED")

    def test_a_failure_of_l_invalidates_before_anything_else(self):
        times, memory = rows(time=every({"L/again": 150}), broken=[("L", self.first)])
        self.assertEqual(sd.decide(times, memory, GRAPHS)["status"], "INVALID")

    def test_the_aa_control_is_required_and_must_agree(self):
        result = sd.decide(*rows(time={self.first: {"L/again": 103}}), GRAPHS)
        self.assertEqual((result["status"], result["aa_out_of_band"]),
                         ("UNRESOLVED", ["g1/mixed/%d" % ua.BUDGETS[0]]))
        times, memory = rows(broken=[("L/again", self.first)])
        self.assertEqual(sd.decide(times, memory, GRAPHS)["status"], "UNRESOLVED")

    def test_missing_rows_and_unsteady_memory_are_undecidable(self):
        times, memory = rows()
        result = sd.decide(times[1:], memory, GRAPHS)
        self.assertEqual(result["status"], "UNRESOLVED")
        self.assertTrue(result["missing"])
        times, memory = rows()
        memory[0]["rss"]["D"] = [[0, 100], [0, 100], [0, 120]]
        self.assertEqual(sd.decide(times, memory, GRAPHS)["status"], "UNRESOLVED")

    def test_a_timeout_is_not_covered(self):
        times, memory = rows()
        times[0]["routes"]["B1c"]["timeout"] = True
        self.assertEqual(sd.decide(times, memory, GRAPHS)["status"], "UNRESOLVED")

    def test_three_graphs_are_enough_and_two_are_not(self):
        self.assertEqual(sd.decide(*rows(graphs=GRAPHS[:3]), GRAPHS[:3])["status"], "SUPPORTED")
        with self.assertRaises(ValueError):
            sd.decide(*rows(graphs=GRAPHS[:2]), GRAPHS[:2])

    def test_regressions_list_every_slow_condition(self):
        result = sd.decide(*rows(time={self.first: dict(D=90)}), GRAPHS)
        self.assertEqual(len(result["regressions"]), len(sf.SEEDS))


class ChooseL(unittest.TestCase):
    def rows(self, times):
        return [dict(graph=g, configs={n: dict(times_ns=[[t, 0, 0, 0]]) for n, t in times.items()})
                for g in ("a", "b", "synthetic")]

    def test_rules(self):
        times = dict.fromkeys(sd.SINGLES, 10)
        self.assertEqual(sd.choose_l(dict(status="SUPPORTED"), []), ua.FULL)
        self.assertIsNone(sd.choose_l(dict(status="INVALID"), []))
        self.assertEqual(sd.choose_l(dict(status="REFUTED"), self.rows(times)), sd.SINGLES[0])
        times["VR"] = 5
        self.assertEqual(sd.choose_l(dict(status="UNRESOLVED"), self.rows(times)), "VR")


if __name__ == "__main__":
    unittest.main()
