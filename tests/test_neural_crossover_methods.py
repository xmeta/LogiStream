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


def _rust():
    """The Rust example, built once. None only where the pinned toolchain is not installed, and
    not even then when NEURAL_CROSSOVER_RUST=required (the CI job that has it sets this, so the
    integration tests cannot be skipped there). A build that fails with the toolchain present
    is an error, not a skip."""
    import os, shutil, subprocess
    have = shutil.which("rustup") is not None and "1.85.1" in subprocess.run(
        ("rustup", "toolchain", "list"), capture_output=True, text=True).stdout
    if not have:
        if os.environ.get("NEURAL_CROSSOVER_RUST") == "required":
            raise RuntimeError("NEURAL_CROSSOVER_RUST=required, but Rust 1.85.1 is not installed")
        return None
    return M.rust_binary()


RUST = _rust()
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

    def _child_rows(self, prelude, n=3, method="S-demand", keep=("query",), ok=True, stop=None):
        """Run ``child`` in a separate process after ``prelude`` (the child lowers the memory
        limit for good, so never in this one). ``ok``: the child must end normally; ``stop``:
        seconds after which the child and what it started are killed, as the parent does."""
        import os, signal, subprocess, sys, tempfile
        from pathlib import Path
        indices = list(nc.index_range("C00", "dev"))[:n]
        with tempfile.TemporaryDirectory() as d:
            out = f"{d}/rows.jsonl"
            code = ("import sys; sys.path.insert(0, sys.argv[2]); "
                    "from reproduction import neural_crossover_run as R; " + prelude + "; "
                    f"R.child({method!r}, 'C00', 'dev', {indices!r}, 0, 16, sys.argv[1])")
            p = subprocess.Popen([sys.executable, "-I", "-c", code, out, str(R.ROOT)], cwd=R.ROOT,
                                 env={"PATH": "/usr/bin:/bin"}, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
            try:
                p.wait(timeout=stop if stop is not None else 300)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
            if ok:
                self.assertEqual(p.returncode, 0)
            else:
                self.assertNotEqual(p.returncode, 0)
            rows, damaged, _ = R.read_rows(Path(out).read_text(encoding="utf-8"))
        self.assertIsNone(damaged)
        return [r for r in rows if r["kind"] in keep]

    def test_late_return_is_not_a_decision(self):
        """A decision returned after the limit (native code can delay the alarm) is UNKNOWN. The
        alarm is switched off, so every query takes the late-return path, not the interruption."""
        qs = self._child_rows("import signal; R.signal.setitimer = lambda *a: None; R.QUERY_NS = 1")
        self.assertEqual(len(qs), 3)
        for r in qs:
            self.assertEqual((r["status"], r["over_limit"], r["timeout"]), ("UNKNOWN", True, False))
            self.assertIn(r["returned"], ("VERIFIED", "NONDERIVED"))
            self.assertGreaterEqual(r["ns"], 1)
            self.assertEqual(r["rejected"], 0)
        s = R.summarize(qs, None, [r["index"] for r in qs])
        self.assertEqual((s["decided"], s["over_limit"], s["timeouts"]), (0, 3, 0))

    def test_interrupted_query_leaves_no_outcome(self):
        """Every query is interrupted: the method sleeps far past a 10 ms limit, and the sleep
        returns to Python at once when the alarm comes. No check work or rejections are known."""
        qs = self._child_rows("import time; R.QUERY_NS = 10_000_000; "
                              "from reproduction import neural_crossover_methods as M; "
                              "M.answer = lambda *a, **k: time.sleep(30)")
        self.assertEqual(len(qs), 3)
        for r in qs:
            self.assertEqual((r["status"], r["timeout"], r["over_limit"]), ("UNKNOWN", True, False))
            self.assertEqual((r["rejected"], r["check_ticks"], r["returned"]), (None, None, None))
            self.assertLess(r["ns"], 5 * 10 ** 9)
        s = R.summarize(qs, None, [r["index"] for r in qs])
        self.assertEqual((s["timeouts"], s["rejected_unknown"], s["rejected_evidence"]), (3, 3, 0))

@unittest.skipIf(RUST is None, "needs cargo +1.85.1")
class Rust(unittest.TestCase):
    def test_s_rust_decides_correctly(self):
        solver = M.RustSolver(RUST)
        try:
            for name, t in sample():
                o = M.answer("S-rust", t, solver, line=M.encode(t))
                self.assertEqual((o.status, o.rejected), (gold(t), 0), (name, t.fingerprint))
                self.assertEqual(set(o.ns) >= {"transfer", "search", "check"}, True)
        finally:
            solver.close()

    def test_s_rust_needs_its_solver(self):
        _, t = next(iter(sample(("C00",), 1)))
        with self.assertRaises(ValueError):
            M.answer("S-rust", t)

    def test_rust_refuses_a_bad_line(self):
        solver = M.RustSolver(RUST)
        try:
            self.assertEqual(solver.ask("q knows a b 0 0")["status"], "ERROR")
            _, t = next(iter(sample(("C00",), 1)))
            with self.assertRaises(RuntimeError):
                M.s_rust(t, M.Outcome("UNKNOWN"), M._Clock(M.Outcome("UNKNOWN")), M.Checker(t),
                         solver, "q likes a b 1")
        finally:
            solver.close()

    def test_spawned_s_rust_run(self):
        indices = list(nc.index_range("C10", "dev"))[:6]
        rows, abnormal, wall = R.spawn("S-rust", "C10", "dev", indices)
        self.assertIsNone(abnormal)
        s = R.summarize(rows, abnormal, indices, wall)
        self.assertEqual((s["decided"], s["false_acceptances"], s["restarts"]), (6, 0, 0))
        self.assertGreater(rows[-1]["children_peak_rss_kib"], 0)

    def test_failed_restart_keeps_the_interrupted_query(self):
        """A restart that fails ends the run, but the interrupted query is already on record as
        measured and UNKNOWN, and the failure is recorded; the rest is charged as unreached."""
        rows = Run._child_rows(self, "R.QUERY_NS = 10_000_000; import time; "
                                     "from reproduction import neural_crossover_methods as M; "
                                     "M.RustSolver.ask = lambda self, line: time.sleep(30); "
                                     "M.RustSolver.restart = lambda self: 1 / 0",
                               method="S-rust", keep=("query", "restart_start", "restart_failed"),
                               ok=False)
        self.assertEqual([r["kind"] for r in rows], ["query", "restart_start", "restart_failed"])
        self.assertEqual((rows[0]["status"], rows[0]["timeout"]), ("UNKNOWN", True))
        self.assertIn("ZeroDivisionError", rows[2]["error"])
        indices = list(nc.index_range("C00", "dev"))[:3]
        s = R.summarize(rows, "exit 1", indices)
        self.assertEqual((s["unreached"], s["timeouts"], s["restart_failures"]), (2, 1, 1))
        self.assertEqual(s["penalty_ns"], 2 * R.QUERY_NS)
        self.assertGreater(s["measured_query_ns"], 0)

    def test_stop_during_restart_keeps_the_interrupted_query(self):
        rows = Run._child_rows(self, "R.QUERY_NS = 10_000_000; import time; "
                                     "from reproduction import neural_crossover_methods as M; "
                                     "M.RustSolver.ask = lambda self, line: time.sleep(30); "
                                     "M.RustSolver.restart = lambda self: time.sleep(60)",
                               method="S-rust", keep=("query", "restart_start", "restart"),
                               ok=False, stop=8)
        self.assertEqual([r["kind"] for r in rows], ["query", "restart_start"])
        s = R.summarize(rows, "run timeout", list(nc.index_range("C00", "dev"))[:3])
        self.assertEqual((s["unreached"], s["timeouts"], s["restart_unfinished"]), (2, 1, 1))

    def test_interrupted_s_rust_query_restarts_the_process(self):
        qs = Run._child_rows(self, "R.QUERY_NS = 1", method="S-rust", keep=("query", "restart"))
        timed_out = [r for r in qs if r["kind"] == "query" and r["timeout"]]
        restarts = [r for r in qs if r["kind"] == "restart"]
        self.assertEqual([r["index"] for r in restarts], [r["index"] for r in timed_out])
        self.assertTrue(all(r["status"] == "UNKNOWN" for r in qs if r["kind"] == "query"))


class Rounds(unittest.TestCase):
    def fake(self, log):
        def run(method, condition, split, indices, seed, budget):
            log.append(method)
            rows = [{"kind": "query", "index": i, "status": "VERIFIED", "gold": "VERIFIED", "ns": 1,
                     "timeout": False, "false_acceptance": False} for i in indices]
            return rows, None, 10
        return run

    def test_every_method_once_per_round_in_a_new_order(self):
        log, methods = [], list(M.METHODS)
        runs = R.rounds("C00", [1, 2], methods, 0, 16, run=self.fake(log))
        self.assertEqual(len(runs), 5 * len(methods))
        orders = [log[i:i + len(methods)] for i in range(0, len(log), len(methods))]
        self.assertTrue(all(sorted(o) == sorted(methods) for o in orders))
        self.assertGreater(len({tuple(o) for o in orders}), 1)
        self.assertEqual(orders, [R.round_order("C00", r, methods) for r in range(5)])
        self.assertEqual([(s["round"], s["position"]) for s in runs[:2]], [(0, 0), (0, 1)])

    def test_environment_is_stable_and_complete(self):
        a, b = R.environment(), R.environment()
        self.assertEqual(a, b)
        for k in ("commit", "changes", "host", "kernel", "python", "executable", "numpy", "torch",
                  "rustc", "binary", "processors", "memory"):
            self.assertIn(k, a)

    def _resume(self, lines, env, setting, indices=lambda c: [1, 2]):
        import json, tempfile
        from pathlib import Path
        d = tempfile.mkdtemp()
        p = Path(d) / "out.jsonl"
        p.write_text("".join(json.dumps(x) + "\n" for x in lines) + '{"environment": {"a": 1}, "cond',
                     encoding="utf-8")
        before = p.read_text(encoding="utf-8")
        return p, before, (lambda: R.written(p, env, setting, indices))

    def test_written_resumes_only_the_same_run(self):
        setting = R.settings(["S-demand", "S-cut"], 5, 2, 0, 16)
        line = {"environment": {"a": 1}, "settings": setting, "condition": "C00", "indices": [1, 2],
                "runs": [{"round": r, "method": m, "queries": 2} for r in range(5)
                         for m in ("S-demand", "S-cut")]}
        p, before, call = self._resume([line], {"a": 1}, setting)
        self.assertEqual(call(), {"C00"})
        self.assertTrue(p.read_text(encoding="utf-8").endswith("\n"))
        self.assertEqual(R.settings(["S-cut", "S-demand"], 5, 2, 0, 16), setting)

    def test_written_refuses_another_run_and_leaves_the_file(self):
        setting = R.settings(["S-demand", "S-cut"], 5, 2, 0, 16)
        line = {"environment": {"a": 1}, "settings": setting, "condition": "C00", "indices": [1, 2]}
        other = {"limit": R.settings(["S-demand", "S-cut"], 5, 200, 0, 16),
                 "rounds": R.settings(["S-demand", "S-cut"], 2, 2, 0, 16),
                 "seed": R.settings(["S-demand", "S-cut"], 5, 2, 1, 16),
                 "budget": R.settings(["S-demand", "S-cut"], 5, 2, 0, 32),
                 "methods": R.settings(["S-demand"], 5, 2, 0, 16),
                 "schema": {**setting, "schema": R.SCHEMA + 1}}
        cases = [("environment", {"a": 2}, setting, lambda c: [1, 2]),
                 ("indices", {"a": 1}, setting, lambda c: [1, 3]),
                 *((k, {"a": 1}, s, lambda c: [1, 2]) for k, s in other.items())]
        for name, env, s, indices in cases:
            p, before, call = self._resume([line], env, s, indices)
            with self.assertRaises(SystemExit, msg=name):
                call()
            self.assertEqual(p.read_text(encoding="utf-8"), before, name)

    def test_changes_read_names_with_spaces_and_other_letters(self):
        import os
        path = R.ROOT / "nc changes \u00e9 test.txt"
        try:
            path.write_bytes(b"one")
            first = R.changes()
            path.write_bytes(b"two")
            second = R.changes()
        finally:
            path.unlink()
        self.assertNotEqual(first, second)

    def test_changes_refuse_what_cannot_be_hashed(self):
        import os
        link = R.ROOT / "nc-changes-link"
        os.symlink("/nonexistent", link)
        try:
            with self.assertRaises(SystemExit):
                R.changes()
        finally:
            link.unlink()

    def test_main_refuses_bad_arguments_before_anything_runs(self):
        bad = (["--conditions", "C00,C00"], ["--conditions", "C99"], ["--methods", "S-cut,S-cut"],
               ["--methods", "X"], ["--rounds", "0"], ["--limit", "0"], ["--limit", "201"],
               ["--budget", "-1"])
        for args in bad:
            with self.assertRaises(SystemExit, msg=args):
                R.main(["dev", "--out", "/nonexistent-dir/never/out.jsonl", *args])

    def test_written_refuses_incomplete_records(self):
        setting = R.settings(["S-demand", "S-cut"], 2, 2, 0, 16)
        runs = [{"round": r, "method": m, "queries": 2} for r in range(2) for m in ("S-demand", "S-cut")]
        line = {"environment": {"a": 1}, "settings": setting, "condition": "C00", "indices": [1, 2]}
        for name, broken in (("missing", runs[:-1]), ("repeated", runs[:-1] + runs[:1]),
                             ("short", runs[:-1] + [{**runs[-1], "queries": 1}])):
            p, before, call = self._resume([{**line, "runs": broken}], {"a": 1}, setting)
            with self.assertRaises(SystemExit, msg=name):
                call()
            self.assertEqual(p.read_text(encoding="utf-8"), before, name)
        p, _, call = self._resume([{**line, "runs": runs}], {"a": 1}, setting)
        self.assertEqual(call(), {"C00"})

    def test_changes_tell_one_dirty_tree_from_another(self):
        import os, tempfile
        clean = R.changes()
        fd, path = tempfile.mkstemp(dir=R.ROOT, prefix="nc-changes-")
        try:
            os.write(fd, b"one")
            first = R.changes()
            os.lseek(fd, 0, 0)
            os.write(fd, b"two")
            second = R.changes()
        finally:
            os.close(fd)
            os.unlink(path)
        self.assertIsNotNone(first)
        self.assertNotEqual(first, second)
        self.assertNotEqual(first, clean)
        self.assertEqual(R.changes(), clean)

if __name__ == "__main__":
    unittest.main()
