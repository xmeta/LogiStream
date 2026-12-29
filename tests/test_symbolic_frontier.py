from hashlib import sha256
import json
from pathlib import Path
import sys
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


def cell(t, fail=0, timeout=False, repeats=sd.REPEATS, errors=0):
    return dict(times_ns=[[0, 0, t, 0]] * repeats, ok=True, timeout=timeout, errors=errors,
                check=dict(questions=QUESTIONS, wrong=fail, rejected_valid=0, forged=4 * QUESTIONS,
                           accepted_forged=0, still_valid=0, errors=0))


def rows(time=None, rss=None, broken=(), graphs=GRAPHS):
    """L takes 100 and 10 MiB; comparators 200 and 20 MiB, unless overridden."""
    env = dict(confirm=True, dirty=False, commit="c", l=ua.FULL, python="3", platform="p",
               machine="m")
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
                    times.append(dict(environment=dict(env), graph=g, mode="time", kind=k,
                                      seed=s, budget=b, routes=routes))
                    m = dict(L=10, **{"L/again": 10}, D=20, B1c=20, B2c=20, B3c=20)
                    m.update((rss or {}).get(key, {}))
                    memory.append(dict(environment=dict(env), graph=g, mode="memory", kind=k,
                                       seed=s, budget=b,
                                       rss={n: [sample(v * 2**20)] * sd.RSS_REPEATS
                                            for n, v in m.items()}))
    for k in ua.SYNTHETIC:
        for b in ua.BUDGETS:
            routes = {n: cell(100) for n in (*sd.REQUIRED, *sd.REFERENCES)}
            times.append(dict(environment=dict(env), graph="synthetic", mode="time", kind=k,
                              seed=0, budget=b, routes=routes))
    return times, memory


def sample(peak, ok=True, elapsed=10**9, error=False):
    return dict(before=0, peak=peak, ok=ok, error=error, elapsed_ns=elapsed)


def decide(times, memory, graphs=GRAPHS):
    return sd.decide(times, memory, graphs, expected_l=ua.FULL)


def every(value):
    return {(g, k, b): value for g in GRAPHS for k in ua.KINDS for b in ua.BUDGETS}


class Decision(unittest.TestCase):
    first = ("g1", "mixed", ua.BUDGETS[0])

    def test_not_dominated_anywhere_is_supported(self):
        self.assertEqual(decide(*rows())["status"], "SUPPORTED")

    def test_dominated_everywhere_is_refuted(self):
        result = decide(*rows(time=every(dict(B3c=90)), rss=every(dict(B3c=10))))
        self.assertEqual(result["status"], "REFUTED")

    def test_memory_within_the_band_counts_against_l(self):
        result = decide(*rows(time={self.first: dict(B1c=95)}, rss={self.first: dict(B1c=10.2)}))
        self.assertEqual(result["status"], "UNRESOLVED")
        self.assertEqual(result["dominated"], ["g1/mixed/%d" % ua.BUDGETS[0]])

    def test_a_faster_but_larger_comparator_does_not_dominate(self):
        result = decide(*rows(time=every(dict(B1c=10))))
        self.assertEqual(result["status"], "SUPPORTED")

    def test_a_failed_comparator_leaves_the_cell_undecidable(self):
        times, memory = rows(broken=[("B2c", self.first)])
        result = decide(times, memory)
        self.assertEqual(result["status"], "UNRESOLVED")
        self.assertEqual(len(result["undecidable"]), 1)
        # Even if every comparator fails everywhere, L is never supported.
        times, memory = rows(broken=[(n, None) for n in sd.COMPARATORS])
        self.assertEqual(decide(times, memory)["status"], "UNRESOLVED")

    def test_a_failure_of_l_invalidates_before_anything_else(self):
        times, memory = rows(time=every({"L/again": 150}), broken=[("L", self.first)])
        self.assertEqual(decide(times, memory)["status"], "INVALID")

    def test_the_aa_control_is_required_and_must_agree(self):
        result = decide(*rows(time={self.first: {"L/again": 103}}))
        self.assertEqual((result["status"], result["aa_out_of_band"]),
                         ("UNRESOLVED", ["g1/mixed/%d" % ua.BUDGETS[0]]))
        times, memory = rows()
        times[0]["routes"]["L/again"]["errors"] = 1  # not measured: uncovered
        self.assertEqual(decide(times, memory)["status"], "UNRESOLVED")
        times, memory = rows(broken=[("L/again", self.first)])  # the same L answered wrongly
        self.assertEqual(decide(times, memory)["status"], "INVALID")

    def test_missing_rows_and_unsteady_memory_are_undecidable(self):
        times, memory = rows()
        result = decide(times[1:], memory)
        self.assertEqual(result["status"], "UNRESOLVED")
        self.assertTrue(result["missing"])
        times, memory = rows()
        memory[0]["rss"]["D"] = [sample(100), sample(100), sample(120)]
        self.assertEqual(decide(times, memory)["status"], "UNRESOLVED")

    def test_a_timeout_is_not_covered(self):
        times, memory = rows()
        times[0]["routes"]["B1c"]["timeout"] = True
        self.assertEqual(decide(times, memory)["status"], "UNRESOLVED")

    def test_three_graphs_are_enough_and_two_are_not(self):
        self.assertEqual(decide(*rows(graphs=GRAPHS[:3]), GRAPHS[:3])["status"], "SUPPORTED")
        with self.assertRaises(ValueError):
            decide(*rows(graphs=GRAPHS[:2]), GRAPHS[:2])

    def test_rows_must_share_commit_l_interpreter_and_machine(self):
        for key in ("commit", "l", "python", "machine"):
            times, memory = rows()
            memory[5]["environment"][key] = "other"
            with self.subTest(key), self.assertRaises(ValueError):
                decide(times, memory)
        times, memory = rows()
        times[3]["environment"]["platform"] = "other kernel"  # same graph as row 0
        with self.assertRaises(ValueError):
            decide(times, memory)
        with self.assertRaises(ValueError):  # measured an L other than the pinned one
            sd.decide(*rows(), GRAPHS, expected_l="V")
        with self.assertRaises(ValueError):
            sd.decide(*rows(), GRAPHS)

    def test_a_memory_sample_must_come_from_a_verified_run_in_time(self):
        for bad in (sample(10 * 2**20, ok=False), sample(10 * 2**20, elapsed=sf.TIMEOUT_NS + 1), None):
            times, memory = rows()
            memory[0]["rss"]["B2c"] = [sample(20 * 2**20)] * 2 + [bad]
            with self.subTest(bad=bad):
                result = decide(times, memory)
                self.assertEqual(result["status"], "UNRESOLVED")
                self.assertEqual(len(result["undecidable"]), 1)

    def test_environment_fields_must_be_present_typed_and_not_empty(self):
        for key, bad in (("commit", None), ("machine", ""), ("python", 3), ("dirty", "no"),
                         ("l", "unknown"), ("platform", None)):
            times, memory = rows()
            for r in times + memory:  # missing everywhere would look consistent
                if bad is None:
                    del r["environment"][key]
                else:
                    r["environment"][key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                decide(times, memory)

    def test_a_verification_failure_of_l_in_a_memory_run_is_invalid(self):
        times, memory = rows()
        memory[0]["rss"]["L"] = [sample(10 * 2**20, ok=False)] * sd.RSS_REPEATS
        self.assertEqual(decide(times, memory)["status"], "INVALID")
        times, memory = rows()
        memory[0]["rss"]["L"] = [sample(10 * 2**20, ok=None, error=True)] * sd.RSS_REPEATS
        self.assertEqual(decide(times, memory)["status"], "UNRESOLVED")

    def test_synthetic_rows_are_required(self):
        times, memory = rows()
        times = [r for r in times if not (r["graph"] == "synthetic" and r["kind"] == "chain")]
        result = decide(times, memory)
        self.assertEqual(result["status"], "UNRESOLVED")
        self.assertTrue(result["synthetic_gaps"])
        times, memory = rows()
        times[-1]["routes"]["B3c"]["timeout"] = True
        self.assertEqual(decide(times, memory)["status"], "UNRESOLVED")
        times, memory = rows()
        times[-1]["routes"]["L"]["check"]["wrong"] = 1
        self.assertEqual(decide(times, memory)["status"], "INVALID")

    def test_an_execution_failure_of_l_is_unresolved_not_invalid(self):
        times, memory = rows()
        times[0]["routes"]["L"]["errors"] = 1
        self.assertEqual(decide(times, memory)["status"], "UNRESOLVED")
        times, memory = rows()
        times[0]["routes"]["L"]["check"]["errors"] = 1
        self.assertEqual(decide(times, memory)["status"], "UNRESOLVED")
        times, memory = rows()
        times[0]["routes"]["L"]["ok"] = False  # a valid answer rejected while timed
        self.assertEqual(decide(times, memory)["status"], "INVALID")

    def test_regressions_list_every_slow_condition(self):
        result = decide(*rows(time={self.first: dict(D=90)}))
        self.assertEqual(len(result["regressions"]), len(sf.SEEDS))


class Runner(unittest.TestCase):
    def main(self, *argv):
        with patch.object(sys, "argv", ["symbolic_frontier", *argv]):
            sf.main()

    def test_memory_records_success_and_time(self):
        history, work = ua.decode(*ua.SYNTHETIC["chain"]())
        found = sf.memory(history, work, ua.BUDGETS[0], ua.FULL)
        self.assertEqual(set(found), set(sf.REQUIRED))
        for samples in found.values():
            self.assertEqual(len(samples), sf.RSS_REPEATS)
            for x in samples:
                self.assertTrue(x["ok"])
                self.assertFalse(x["error"])
                self.assertGreater(x["peak"], 0)
                self.assertGreater(x["elapsed_ns"], 0)

    def test_confirm_needs_the_pinned_l(self):
        with patch.object(sf.symbolic_sources, "SOURCES", dict.fromkeys(GRAPHS)), \
                self.assertRaises(SystemExit):
            self.main("g1", "out.jsonl", "--confirm")

    def test_resume_refuses_other_graph_mode_condition_or_duplicates(self):
        env = dict(commit="c")
        with tempfile.TemporaryDirectory() as d, patch.object(sf, "environment", lambda *a: env):
            out = Path(d) / "rows.jsonl"
            good = dict(environment=env, graph="synthetic", mode="durable", kind="chain",
                        seed=0, budget=ua.BUDGETS[0])
            for bad in (dict(good, graph="other"), dict(good, mode="time"),
                        dict(good, kind="nowhere")):
                out.write_text(json.dumps(bad) + "\n")
                with self.subTest(bad=bad), self.assertRaises(SystemExit):
                    self.main("synthetic", str(out), "--mode", "durable")
            out.write_text((json.dumps(good) + "\n") * 2)
            with self.assertRaises(SystemExit):
                self.main("synthetic", str(out), "--mode", "durable")


class PinnedL(unittest.TestCase):
    def test_hashes_are_checked_before_choosing(self):
        with tempfile.TemporaryDirectory() as d:
            decision, data = Path(d) / "decision.json", Path(d) / "rows.jsonl"
            decision.write_text(json.dumps(dict(status="SUPPORTED")))
            data.write_text("")
            digest = lambda p: sha256(p.read_bytes()).hexdigest()
            pin = dict(decision=(str(decision), digest(decision)), rows=[(str(data), digest(data))])
            with patch.object(sd.symbolic_sources, "L_SOURCE", pin):
                self.assertEqual(sd.pinned_l(), ua.FULL)
                decision.write_text(json.dumps(dict(status="INVALID")))
                with self.assertRaises(ValueError):
                    sd.pinned_l()  # the file changed after pinning
                pin["decision"] = (str(decision), digest(decision))
                with self.assertRaises(ValueError):
                    sd.pinned_l()  # #505 INVALID: no run
        with self.assertRaises(ValueError):
            sd.pinned_l()  # nothing pinned yet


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
