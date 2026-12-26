from copy import deepcopy
from dataclasses import replace
from itertools import product
from random import Random
import unittest
from unittest.mock import patch

from logistream.experiments.adaptive_audit import AdaptiveAudit, GraceAudit
from logistream.experiments.branch_suffix import BranchAudit, RepeatedForkAudit
from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.proof_budget import BudgetAudit, PrefixAudit
from logistream.experiments.reachability_shortcuts import RowFirst
from logistream.experiments.retention_control import ControlledAudit
from logistream.experiments.shared_suffix import SuffixAudit
from logistream.experiments.unified_audit import FORMAT, RETENTION, SHARING, UnifiedAudit
from reproduction import unified_audit as study
from reproduction.unified_audit_decision import SINGLES, decide, planned
from reproduction.unseen_ontologies import SOURCES, project


def updates(seed, steps, nodes=8, slots=25):
    rng = Random(seed)
    m = RowFirst()
    for _ in range(steps):
        base, lo = m.tip, len(m.history)
        for _ in range(rng.randrange(1, 4)):
            fact = None if rng.randrange(6) == 0 else (
                rng.randrange(5) == 0, rng.randrange(nodes), rng.randrange(nodes))
            m.update(rng.randrange(slots), fact)
        # Recurring and changing roots exercise the retention horizons.
        roots = rng.sample(range(nodes), 3)
        claims = [((x, y), m.ask(x, y)) for x in roots for y in range(nodes)]
        yield base, m.history[lo:], m.tip, claims


class CacheTests(unittest.TestCase):
    def test_every_combination_agrees_within_budget(self):
        stages = list(updates(1061, 60))
        for retention, form, sharing in product(RETENTION, FORMAT, SHARING):
            for budget in (0, 700, 8192):
                with self.subTest(retention=retention, form=form, sharing=sharing, budget=budget):
                    audit = UnifiedAudit(budget, retention=retention, form=form, sharing=sharing)
                    ref = audit._reference
                    for base, records, tip, claims in stages:
                        self.assertTrue(audit.advance(base, records, tip))
                        self.assertTrue(audit.verify(tip, claims))
                        self.assertLessEqual(ref.used, budget)
                        self.assertEqual(ref.used, sum(e.size for e in ref.trees.values()))
                        for q, a in claims[::5]:
                            for bad in study.forge(a, base):
                                self.assertFalse(audit.verify(tip, [(q, bad)]))

    def test_components_match_the_published_classes(self):
        big = 1 << 20
        pairs = [
            (lambda b: BudgetAudit(b, compact=False), dict(retention="lru", form="flat", sharing="none")),
            (BudgetAudit, dict(retention="lru", form="compact", sharing="none")),
            (lambda b: BudgetAudit(b, policy="repeat"),
             dict(retention="repeat", form="compact", sharing="none")),
            (PrefixAudit, dict(retention="lru", form="prefix", sharing="none")),
            (SuffixAudit, dict(retention="lru", form="compact", sharing="single")),
            (BranchAudit, dict(retention="lru", form="compact", sharing="binary")),
            (RepeatedForkAudit, dict(retention="lru", form="compact", sharing="repeatfork"))]
        unlimited = [
            (IncrementalAudit, dict(retention="flush", form="flat", sharing="none")),
            (AdaptiveAudit, dict(retention="demand", form="flat", sharing="none")),
            (GraceAudit, dict(retention="grace", form="flat", sharing="none")),
            (ControlledAudit, dict(retention="auto", form="flat", sharing="none"))]
        cases = [(make, parts, b) for make, parts in pairs for b in (450, 8192)]
        cases += [(lambda b, make=make: make(), parts, big) for make, parts in unlimited]
        for seed in (1062, 1063):
            stages = list(updates(seed, 80, nodes=12, slots=30))
            for make, parts, budget in cases:
                with self.subTest(parts=parts, budget=budget, seed=seed):
                    old, new = make(budget), UnifiedAudit(budget, **parts)
                    for base, records, tip, claims in stages:
                        for audit in (old, new):
                            self.assertTrue(audit.advance(base, records, tip))
                            self.assertTrue(audit.verify(tip, claims))
                        self.assertEqual(new.counts, old.counts)
                    if hasattr(old._reference, "peak"):
                        self.assertEqual(new._reference.peak, old._reference.peak)

    def test_unknown_component(self):
        for bad in (dict(retention="x"), dict(form="x"), dict(sharing="x")):
            with self.assertRaises(ValueError):
                UnifiedAudit(1, **bad)


class HarnessTests(unittest.TestCase):
    def test_configurations(self):
        self.assertEqual(len(study.CONFIGS), 42)
        self.assertEqual(study.CONFIGS["PFX"], replace(study.CONFIGS[study.FULL],
                                                       incremental=False, retention="flush"))
        for name, config in study.CONFIGS.items():
            if not config.incremental:
                self.assertEqual(config.retention, "flush", name)
        for on in ("VRFX", "PFX", "PVFX", "PVRX", "PVRF", "PV", "VF", "VX", *SINGLES):
            self.assertIn(on, study.CONFIGS)

    def test_workload_and_all_configurations(self):
        rng = Random(1064)
        nodes = list(range(100))
        draw = lambda first: {(x, rng.randrange(x)) for x in range(first, 100) for _ in range(2)}
        old = draw(1)
        new = set(sorted(old)[25:]) | draw(70)
        for kind in study.KINDS:
            history, work = study.workload((nodes, old), (nodes, new), 1064, kind)
            self.assertEqual([len(w) for *_, w in work], [32] * study.VERSIONS)
            self.assertTrue(any(f is None for _, _, u, _ in work[1:] for _, f in u))
            for name, config in study.CONFIGS.items():
                with self.subTest(kind=kind, name=name):
                    self.assertTrue(study.run(config, history, work, 8192)[1])
                    found = study.check(config, history, work, 8192)
                    self.assertEqual((found["questions"], found["forged"]), planned(name))
                    self.assertEqual([found[k] for k in ("wrong", "rejected_valid",
                                                         "accepted_forged", "errors")], [0] * 4)

    def test_synthetic_checks_reach_the_planned_counts(self):
        for kind in study.SYNTHETIC:
            history, work = study.inputs("synthetic", kind, 0, False)
            for name in (study.FULL, "ref/IncrementalAudit", "ref/verify_batch"):
                with self.subTest(kind=kind, name=name):
                    found = study.check(study.CONFIGS[name], history, work, 8192)
                    self.assertEqual((found["questions"], found["forged"]), planned(name))

    def test_check_counts_a_wrong_expectation(self):
        history, work = study.inputs("synthetic", "chain", 0, False)
        end, tip, changes, claims = work[-1]
        q, a = claims[0]
        work = work[:-1] + [(end, tip, changes, [(q, replace(a, path=(1,)))])]
        found = study.check(study.CONFIGS[study.FULL], history, work, 8192)
        self.assertEqual((found["wrong"], found["rejected_valid"]), (1, 1))

    def test_exceptions_are_recorded(self):
        history, work = study.inputs("synthetic", "chain", 0, False)
        with patch.object(study, "CONFIGS", {study.FULL: study.CONFIGS[study.FULL]}), \
                patch.object(study.UnifiedAudit, "verify", side_effect=TypeError):
            cell = study.measure(history, work[:2], 8192, "x")[study.FULL]
        self.assertEqual(cell["times_ns"], [None] * study.REPEATS)
        self.assertFalse(cell["ok"])
        self.assertEqual(cell["check"]["errors"], 1)

    def test_projection(self):
        text = ("format-version: 1.2\ndata-version: v1\n\n[Term]\nid: X:01\n\n"
                "[Term]\nid: X:02\nis_a: X:01 {source=\"a\"} ! one\nis_a: Y:1\nis_a: X:03\n\n"
                "[Term]\nid: X:03\nis_obsolete: true\n\n[Typedef]\nid: X:04\n")
        self.assertEqual(project(text, "X"), ("v1", [101, 102], {(102, 101)}))


class DecisionTests(unittest.TestCase):
    @staticmethod
    def clean(name):
        questions, forged = planned(name)
        return dict(questions=questions, wrong=0, rejected_valid=0, forged=forged,
                    accepted_forged=0, errors=0)

    def rows(self, speed=lambda graph, name: 100):
        env = dict(commit="c", dirty=False, confirm=True, python="3", platform="p")
        return [dict(environment=env, graph=g, kind=k, seed=s, budget=b, configs={
            n: dict(ok=True, check=self.clean(n),
                    times_ns=[[0, 0, 0, speed(g, n)]] * (
                        study.REPEATS if c.incremental else len(study.GENESIS_REPEATS)))
            for n, c in study.CONFIGS.items()})
            for g, k, s in self.keys() for b in study.BUDGETS]

    @staticmethod
    def keys():
        yield from product(SOURCES, study.KINDS, study.CONFIRM_SEEDS)
        yield from (("synthetic", k, 0) for k in study.SYNTHETIC)

    def test_verdicts(self):
        full = lambda name: name.startswith(study.FULL)
        self.assertEqual(decide(self.rows())["status"], "REFUTED")
        self.assertEqual(decide(self.rows(lambda g, n: 90 if full(n) else 100))["status"],
                         "SUPPORTED")
        some = decide(self.rows(lambda g, n: 90 if full(n) and g != "cl" else 100))
        self.assertEqual(some["status"], "UNRESOLVED")
        noisy = decide(self.rows(lambda g, n: 80 if n == study.FULL else 90 if full(n) else 100))
        self.assertEqual(noisy["status"], "UNRESOLVED")

    def test_cancellation_and_regressions(self):
        def speed(graph, name):
            return 50 if name in ("P", "PV", "VR") else 110 if name.startswith(study.FULL) else 100
        result = decide(self.rows(speed))["total"]
        self.assertTrue(result["components"]["P"]["hp"]["cancelled"])
        self.assertFalse(result["components"]["F"]["hp"]["cancelled"])
        self.assertEqual(len(result["regressions"]), 104)
        self.assertEqual(result["replay_only"]["P"]["hp"], 0.5)

    def test_synthetic_cells_are_listed_only(self):
        rows = self.rows(lambda g, n: 300 if g == "synthetic" and n.startswith(study.FULL)
                         else 90 if n.startswith(study.FULL) else 100)
        result = decide(rows)
        self.assertEqual(result["status"], "SUPPORTED")
        self.assertEqual(len(result["total"]["regressions"]), 8)
        rows[-1]["configs"]["V"]["check"]["wrong"] = 1
        self.assertEqual(decide(rows)["status"], "INVALID")

    def test_failures_leave_the_speed_tables(self):
        rows = self.rows()
        rows[0]["configs"]["VX"]["check"]["accepted_forged"] = 2
        result = decide(rows)
        self.assertEqual(result["failures"], {"VX": 2})
        self.assertNotIn("VX", result["total"]["over_full"])
        # An error at the first version leaves nothing else counted, and no times.
        cell = rows[0]["configs"]["VX"]
        cell["check"] = dict.fromkeys(self.clean("VX"), 0) | dict(errors=1)
        cell.update(ok=False, times_ns=[None] * study.REPEATS)
        self.assertEqual(decide(rows)["failures"], {"VX": 2})
        rows[0]["configs"]["V"]["ok"] = False
        self.assertEqual(decide(rows)["status"], "INVALID")

    def test_partial_checks_are_refused(self):
        self.assertEqual(planned(study.FULL), (1536, 6144))
        self.assertEqual(planned("ref/verify_batch"), (1536, 192))
        rows = self.rows()
        self.assertEqual(rows[-1]["graph"], "synthetic")
        for row in (rows[0], rows[-1]):
            for name in (study.FULL, "0", "VX", "ref/verify_batch"):
                for field in ("questions", "forged"):
                    for value in (0, 1, row["configs"][name]["check"][field] - 1,
                                  row["configs"][name]["check"][field] + 1):
                        with self.subTest(graph=row["graph"], name=name, field=field, value=value):
                            check = row["configs"][name]["check"]
                            with patch.dict(check, {field: value}), self.assertRaises(ValueError):
                                decide(rows)
        self.assertEqual(decide(rows)["status"], "REFUTED")

    def test_incomplete_input(self):
        rows = self.rows()
        for broken in (rows[1:], rows + rows[:1]):
            with self.assertRaises(ValueError):
                decide(broken)
        for change in (lambda r: r["configs"].pop("V"),
                       lambda r: r["configs"]["V"]["times_ns"].pop(),
                       lambda r: r["environment"].update(confirm=False)):
            broken = deepcopy(rows)
            change(broken[0])
            with self.assertRaises(ValueError):
                decide(broken)


if __name__ == "__main__":
    unittest.main()
