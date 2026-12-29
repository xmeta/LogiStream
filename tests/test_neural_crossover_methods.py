"""#69: the compared methods and the measured run (dev split only)."""
import importlib.util
import unittest

from logistream.core.proof_tasks import oracle
from logistream.core.semantic_core import Snapshot
from logistream.core.proof_tasks import Task
from reproduction import neural_crossover_methods as M
from reproduction import neural_crossover_run as R
from reproduction import neural_crossover_tasks as nc

HAS_TORCH = importlib.util.find_spec("torch") is not None
SYMBOLIC = ("S-demand", "S-cut", "H-order", "H-slice")


def sample(conditions=("C00", "C08", "C12", "C13", "C14", "C10", "G", "H"), n=8):
    for name in conditions:
        for i in list(nc.index_range(name, "dev"))[:n]:
            yield name, nc.task(name, "dev", i)


def gold(t):
    return "VERIFIED" if oracle(t.snapshot, t.query) else "NONDERIVED"


class Methods(unittest.TestCase):
    def test_symbolic_and_heuristic_methods_decide_correctly(self):
        for name, t in sample():
            for m in SYMBOLIC:
                o = M.answer(m, t)
                self.assertEqual(o.status, gold(t), (name, t.seed, m))
                self.assertGreater(o.check_ticks, 0)

    def test_s_cut_matches_the_solver_route(self):
        from reproduction.horn_budget_solver import run
        for name, t in sample(n=4):
            q = M.Checker(t).q
            self.assertEqual(M._goal_cut_or_indexed(q)[0], run(q, "goal_cut_or_indexed", 10 ** 9)["status"],
                             (name, t.seed))

    def test_small_budget_falls_back(self):
        name, t = next(iter(sample(("C04",), 1)))
        o = M.answer("H-order", t, budget=0)
        self.assertEqual(o.status, gold(t))
        self.assertEqual(o.route, ["guided", "fallback"])

    def test_pre_score_route(self):
        q = ("likes", "c0", "c1")
        for snap in (Snapshot(0, frozenset({q}), ()), Snapshot(0, frozenset(), ()),
                     Snapshot(0, frozenset({q}), ((q, (("likes", "c1", "c0"),)),))):
            t = Task("dev", 0, None, snap, q)
            for m in ("H-order", "H-slice"):
                o = M.answer(m, t)
                self.assertEqual(o.status, gold(t), (snap, m))
                self.assertEqual(o.route, ["pre_score_exact"], (snap, m))

    def test_rejected_evidence_is_counted_and_not_published(self):
        """Positive and negative evidence that the original check rejects are handled alike."""
        pos = next(t for _, t in sample(n=8) if gold(t) == "VERIFIED")
        neg = next(t for _, t in sample(n=8) if gold(t) == "NONDERIVED")
        for t, wrong, evidence in ((pos, "NONDERIVED", lambda c: c.negative({pos.query})),
                                   (neg, "VERIFIED", lambda c: c.positive([0]))):
            out = M.Outcome("UNKNOWN")
            M._publish(out, wrong, evidence(M.Checker(t)))
            self.assertEqual((out.status, out.rejected), ("UNKNOWN", 1), wrong)

    def test_guided_falls_back_after_rejected_evidence_either_way(self):
        real = M._publish
        def reject(out, status, checked):
            out.check_ticks += checked[1]
            out.status, out.rejected = "UNKNOWN", out.rejected + 1
            return out
        try:
            M._publish = lambda out, status, checked: reject(out, status, checked) \
                if "guided" in out.route and "fallback" not in out.route else real(out, status, checked)
            for want in ("VERIFIED", "NONDERIVED"):
                t = next(t for _, t in sample(n=8) if gold(t) == want)
                o = M.answer("H-order", t, budget=10 ** 6)
                self.assertEqual((o.status, o.rejected, o.route), (want, 1, ["guided", "fallback"]), want)
        finally:
            M._publish = real

    def test_closure_refuses_empty_bodies(self):
        q = ("likes", "c0", "c1")
        self.assertEqual(M._closure(((q, (("likes", "c1", "c0"),)),), [0], {("likes", "c1", "c0")}),
                         {q, ("likes", "c1", "c0")})
        with self.assertRaises(ValueError):
            M._closure(((q, ()),), [0], set())

    def test_learned_methods_need_a_scorer(self):
        name, t = next(iter(sample(("C00",), 1)))
        with self.assertRaises(ValueError):
            M.answer("N-guided", t)

    @unittest.skipUnless(HAS_TORCH, "PyTorch is not installed")
    def test_learned_methods_decide_correctly(self):
        scorer = M.LearnedScorer()
        for name, t in sample(n=3):
            for m in M.LEARNED:
                self.assertEqual(M.answer(m, t, scorer).status, gold(t), (name, t.seed, m))

    @unittest.skipUnless(HAS_TORCH, "PyTorch is not installed")
    def test_unknown_or_changed_weights_are_refused(self):
        with self.assertRaises(ValueError):
            M.LearnedScorer(seed=99)
        from logistream.experiments import stage_a_model as A
        real = A.weights_sha
        try:
            A.weights_sha = lambda model: "0" * 64
            with self.assertRaises(ValueError):
                M.LearnedScorer(seed=0)
        finally:
            A.weights_sha = real


class Run(unittest.TestCase):
    def test_spawned_run_records_every_query(self):
        indices = list(nc.index_range("C00", "dev"))[:4]
        rows, abnormal, wall = R.spawn("S-demand", "C00", "dev", indices)
        self.assertIsNone(abnormal)
        s = R.summarize(rows, abnormal, indices, wall)
        self.assertEqual(s["prepare_source"], "child")
        self.assertGreater(wall, s["measured_query_ns"])
        self.assertEqual((s["decided"], s["unreached"], s["false_acceptances"], s["penalty_ns"]),
                         (4, 0, 0, 0))
        self.assertGreater(rows[-1]["peak_rss_kib"], 0)

    def test_run_timeout_keeps_finished_queries_and_charges_the_rest(self):
        indices = list(nc.index_range("C00", "dev"))[:50]
        rows, abnormal, wall = R.spawn("S-cut", "C00", "dev", indices, timeout=2.5)
        s = R.summarize(rows, abnormal, indices, wall)
        if abnormal is None:  # the machine was fast enough to finish; nothing to charge
            self.assertEqual(s["unreached"], 0)
        else:
            self.assertEqual(abnormal, "run timeout")
            self.assertEqual(s["penalty_ns"], R.QUERY_NS * s["unreached"])
            self.assertEqual(s["unreached"] + len([r for r in rows if r["kind"] == "query"]), 50)

    def test_only_dev(self):
        with self.assertRaises(SystemExit):
            R.child("S-demand", "C00", "test", [20000], 0, 16, "/dev/null")
        with self.assertRaises(SystemExit):
            R.main(["test", "--out", "/dev/null"])

    def test_summary_of_abnormal_run_without_rows(self):
        s = R.summarize([{"kind": "start"}], "exit -9: []", [1, 2, 3], wall_ns=12345)
        self.assertEqual((s["unreached"], s["penalty_ns"], s["decided"]), (3, 3 * R.QUERY_NS, 0))
        self.assertEqual((s["prepare_ns"], s["prepare_source"], s["run_wall_ns"]), (12345, "parent_wall", 12345))

    def test_read_rows_keeps_complete_lines(self):
        good = '{"kind": "start"}\n{"kind": "query", "index": 1}\n'
        rows, damaged, partial = R.read_rows(good + '{"kind": "que')
        self.assertEqual((len(rows), damaged, partial), (2, None, True))
        rows, damaged, partial = R.read_rows(good)
        self.assertEqual((len(rows), damaged, partial), (2, None, False))
        rows, damaged, _ = R.read_rows('{"kind": "start"}\n{broken\n{"kind": "end"}\n')
        self.assertEqual((len(rows), damaged), (2, "damaged record on line 2"))
        self.assertEqual(R.read_rows(""), ([], None, False))

    def test_over_limit_return_is_not_a_decision(self):
        """A method that returns a decision after the limit (native code can delay the alarm) is
        UNKNOWN. Run in a separate process, since the child lowers the memory limit for good."""
        import json, subprocess, sys, tempfile
        indices = list(nc.index_range("C00", "dev"))[:3]
        with tempfile.TemporaryDirectory() as d:
            out = f"{d}/rows.jsonl"
            code = ("import sys; sys.path.insert(0, sys.argv[2]); "
                    "from reproduction import neural_crossover_run as R; R.QUERY_NS = 1; "
                    f"R.child('S-demand', 'C00', 'dev', {indices!r}, 0, 16, sys.argv[1])")
            subprocess.run([sys.executable, "-I", "-c", code, out, str(R.ROOT)], cwd=R.ROOT,
                           check=True, env={"PATH": "/usr/bin:/bin"})
            rows, damaged, partial = R.read_rows(open(out, encoding="utf-8").read())
        qs = [r for r in rows if r["kind"] == "query"]
        self.assertEqual((len(qs), damaged, partial), (3, None, False))
        self.assertTrue(all(r["status"] == "UNKNOWN" and (r["over_limit"] or r["timeout"]) for r in qs))
        self.assertTrue(any(r["over_limit"] and r["returned"] in ("VERIFIED", "NONDERIVED") for r in qs)
                        or all(r["timeout"] for r in qs))


if __name__ == "__main__":
    unittest.main()
