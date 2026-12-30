"""#69: generator horn-tasks-v2 and the fixed conditions of docs/neural-crossover-protocol.md."""
import ast
from dataclasses import replace
from pathlib import Path
import re
import unittest

from logistream.core import proof_tasks as v1
from logistream.core import proof_tasks_v2 as v2
from logistream.core.demand_core import Index
from reproduction import neural_crossover_tasks as nc

ROOT = Path(__file__).resolve().parents[1]
DEV = range(30000, 30040)


def sample(config, n=40):
    return [v2.generate("dev", i, config) for i in DEV[:n]]


def target_rules(t):
    """Rules on the query's backward slice whose body is fully derivable (the live proof part)."""
    model = v1.least_model(t.snapshot)
    relevant = set(Index(t.snapshot).slice(t.query)[1])
    return [t.snapshot.rules[i] for i in relevant
            if all(a in model for a in t.snapshot.rules[i][1])]


class Generator(unittest.TestCase):
    def test_deterministic_and_namespaced(self):
        a, b = v2.generate("dev", 30000), v2.generate("dev", 30000)
        self.assertEqual(a.fingerprint, b.fingerprint)
        self.assertNotEqual(a.fingerprint, v2.generate("dev", 30001).fingerprint)
        self.assertNotEqual(a.fingerprint, v2.generate("test", 30000).fingerprint)

    def test_rejects_bad_input(self):
        for bad in (dict(relevant=1.5), dict(depth=0), dict(alternatives=-1), dict(cycle=1)):
            with self.assertRaises(ValueError):
                v2.ConfigV2(**bad)
        with self.assertRaises(ValueError):
            v2.generate("dev", 0, v1.Config())
        with self.assertRaises(ValueError):
            v2.generate("valid", 0)

    def test_negative_share(self):
        for neg, lo, hi in ((0.0, 40, 40), (1.0, 0, 0), (0.5, 10, 30)):
            pos = sum(v1.oracle(t.snapshot, t.query) for t in sample(v2.ConfigV2(negative=neg)))
            self.assertTrue(lo <= pos <= hi, (neg, pos))

    def test_cycle_on_target_proof(self):
        """With cycle=True a two-atom cycle lies on the derivable backward slice of a positive query."""
        found = 0
        for t in sample(v2.ConfigV2(cycle=True, negative=0.0)):
            rules = set(target_rules(t))
            if any((b[0], (h,)) in rules for h, b in rules if len(b) == 1):
                found += 1
        self.assertEqual(found, 40)
        none = sum(any((b[0], (h,)) in set(target_rules(t)) for h, b in target_rules(t) if len(b) == 1)
                   for t in sample(v2.ConfigV2(cycle=False, negative=0.0, distractors=0)))
        self.assertEqual(none, 0)

    def test_shared_subproofs(self):
        """shared > 0 makes some atom the body of two different target rules (a DAG)."""
        def dag(t):
            uses = {}
            for h, b in target_rules(t):
                for a in set(b):
                    uses.setdefault(a, set()).add(h)
            return any(len(hs) > 1 for hs in uses.values())
        cfg = dict(negative=0.0, distractors=0, alternatives=0, branch=3)
        self.assertGreater(sum(dag(t) for t in sample(v2.ConfigV2(shared=0.5, **cfg))), 20)
        self.assertEqual(sum(dag(t) for t in sample(v2.ConfigV2(shared=0.0, **cfg))), 0)

    def test_target_proof_height(self):
        """The target proof is exactly ``depth`` high, with or without sharing: the least
        derivation level of the query equals the configured depth."""
        def level(t):
            known, rounds = set(t.snapshot.facts), 0
            while t.query not in known:
                new = {h for h, b in t.snapshot.rules if h not in known and all(a in known for a in b)}
                if not new:
                    return None
                known |= new
                rounds += 1
            return rounds
        for shared in (0.0, 0.5, 1.0):
            for depth in (1, 3, 6):
                cfg = v2.ConfigV2(depth=depth, branch=3, shared=shared, alternatives=0,
                                  distractors=0, negative=0.0)
                for i in DEV[:20]:
                    task, stats = v2.generate_with_stats("dev", i, cfg)
                    self.assertEqual(stats["height"], depth, (shared, depth, i))
                    self.assertEqual(level(task), depth, (shared, depth, i))

    def test_stats_count_rules(self):
        task, stats = v2.generate_with_stats("dev", 30000, v2.ConfigV2(cycle=True))
        made = sum(stats[k] for k in ("target", "alternative", "cycle", "relevant", "irrelevant"))
        self.assertGreaterEqual(made, len(task.snapshot.rules))  # duplicates are removed
        self.assertEqual(stats["cycle"], 2)
        self.assertEqual(v2.generate("dev", 30000, v2.ConfigV2(cycle=True)).fingerprint, task.fingerprint)

    def test_alternatives_add_target_rules(self):
        def n(alts):
            return sum(len(target_rules(t)) for t in
                       sample(v2.ConfigV2(alternatives=alts, negative=0.0, distractors=0)))
        self.assertLess(n(0), n(1))
        self.assertLess(n(1), n(3))

    def test_relevant_share(self):
        """Relevant distractors are dead ends on the query's backward slice: with every target
        premise kept, a slice rule with an underivable body can only be one of them."""
        def dead(rel):
            n = 0
            for t in sample(v2.ConfigV2(relevant=rel, negative=0.0)):
                model = v1.least_model(t.snapshot)
                rules = t.snapshot.rules
                n += sum(not all(a in model for a in rules[i][1])
                         for i in Index(t.snapshot).slice(t.query)[1])
            return n
        self.assertEqual(dead(0.0), 0)
        self.assertGreater(dead(1.0), dead(0.5))
        self.assertGreater(dead(0.5), 0)

    def test_v1_is_unchanged(self):
        """Values recorded at main 550ad1b, before v2 existed."""
        self.assertEqual(v1.GENERATOR_VERSION, "horn-tasks-v1")
        self.assertEqual(v1.generate("test", 0, v1.Config()).fingerprint,
                         "6baf90ce8ea215cb5ce7d5b1888d528aeb04ad797d8eb9d772ecbbcdbb61b324")
        self.assertEqual(v1.generate("dev", 200, nc.V1_CONDITIONS["H"]).fingerprint,
                         "3ba813b2a8b7248eeac4827d73661eb3897a9ce077647aa7cce3d96825b8457e")


class Conditions(unittest.TestCase):
    def test_counts_and_centre(self):
        names = [n for n, _, _ in nc.conditions()]
        self.assertEqual(len(names), 20)
        self.assertEqual(len(nc.V2_CONDITIONS), 17)
        for name, cfg in nc.V2_CONDITIONS.items():
            diff = [k for k in v2.ConfigV2.__dataclass_fields__
                    if getattr(cfg, k) != getattr(nc.CENTER, k)]
            self.assertEqual(len(diff), 0 if name == "C00" else 1, name)

    def test_table_matches_protocol(self):
        """Every row of the protocol's table names the same config and test range."""
        text = (ROOT / "docs" / "neural-crossover-protocol.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\|(C\d\d|[GHI])\|(v[12])\|([^\n]*)\|(\d+)〜(\d+)\|$", text, re.M)
        self.assertEqual([r[0] for r in rows], [n for n, _, _ in nc.conditions()])
        shared = {"なし": 0.0, "半分": 0.5}
        for name, gen, middle, lo, hi in rows:
            cells = [c.replace("**", "") for c in middle.split("|")]
            r = nc.index_range(name, "test")
            self.assertEqual((r.start, r.stop - 1), (int(lo), int(hi)), name)
            cfg = dict((n, c) for n, _, c in nc.conditions())[name]
            self.assertEqual((int(cells[0]), int(cells[1]), int(cells[2]), int(cells[3])),
                             (cfg.constants, cfg.depth, cfg.branch, cfg.distractors), name)
            if gen == "v2":
                frac = {"0": 0.0, "1": 1.0, "1/2": 0.5, "1/4": 0.25, "3/4": 0.75}
                self.assertEqual(frac[cells[4]], cfg.relevant, name)
                self.assertEqual(int(cells[5]), cfg.alternatives, name)
                self.assertEqual(shared[cells[6]], cfg.shared, name)
                self.assertEqual(cells[7] != "なし", cfg.cycle, name)
                self.assertEqual(frac[cells[8]], cfg.negative, name)

    def test_v1_cells_match_stage_b_source(self):
        """stage_b imports PyTorch, so compare with its source rather than importing it."""
        tree = ast.parse((ROOT / "logistream" / "experiments" / "stage_b.py").read_text(encoding="utf-8"))
        cells = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                     and any(getattr(t, "id", None) == "CELLS" for t in n.targets))
        for key, call in zip(cells.keys, cells.values):
            kw = {k.arg: ast.literal_eval(k.value) for k in call.keywords}
            self.assertEqual(nc.V1_CONDITIONS[key.value], replace(v1.Config(), **kw), key.value)

    def test_index_plan(self):
        self.assertEqual(nc.overlaps(), [])
        self.assertEqual(nc.index_range("C00", "test"), range(40000, 40810))
        self.assertEqual(nc.index_range("C16", "test"), range(52960, 53770))
        self.assertEqual(nc.index_range("G", "test"), range(60000, 60810))
        self.assertEqual(nc.index_range("I", "test"), range(61620, 62430))
        self.assertEqual(nc.index_range("I", "dev"), range(34400, 34600))
        # the confirmation split has enough problems for the -1 point interval with no
        # discordant pairs (the dev estimate); the dev split keeps 200
        from reproduction import neural_crossover_power as P
        self.assertGreaterEqual(nc.PER_CONDITION["test"], P.needed(0, 0))
        self.assertEqual(nc.PER_CONDITION["dev"], 200)
        self.assertEqual(nc.index_range("C00", "dev"), range(30000, 30200))
        self.assertEqual(nc.index_range("G", "dev"), range(34000, 34200))

    def test_overlap_detection(self):
        old = nc.V1_USED["dev"]
        try:
            nc.V1_USED["dev"] = old + [(34100, 34101)]
            self.assertTrue(any("G overlaps used" in p for p in nc.overlaps()))
        finally:
            nc.V1_USED["dev"] = old
        t = v2.generate("dev", 30000)
        self.assertEqual([k for k, _, _ in nc.duplicates([("a", t), ("b", t)])], ["fingerprint", "shape"])

    def test_dev_sample_has_no_duplicates(self):
        n, problems = nc.check_dev(limit=10)
        self.assertEqual((n, problems), (200, []))

    def test_collision_with_used_task_is_reported(self):
        used = list(nc.used_tasks({"dev"}, limit=1))
        self.assertEqual(nc._fingerprint_problems([("new", used[0][1])], used)[0][:12], "fingerprint:")
        self.assertEqual(nc._fingerprint_problems([], used + used), [])  # repeats among used only

    def test_relevant_profile(self):
        self.assertEqual(nc.relevant_profile("C09", limit=10), 0.0)
        self.assertEqual(nc.relevant_profile("C10", limit=10), 1.0)
        self.assertTrue(0.3 < nc.relevant_profile("C00", limit=20) < 0.6)


class Ledger(unittest.TestCase):
    def test_every_generator_call_site_is_in_the_ledger(self):
        """Every module outside tests/ that builds v1 tasks is a source of some ledger entry."""
        sources = {s for *_, srcs in nc.LEDGER for s in srcs}
        callers = set()
        for path in [*ROOT.glob("logistream/**/*.py"), *ROOT.glob("reproduction/**/*.py")]:
            rel = path.relative_to(ROOT).as_posix()
            if rel in ("logistream/core/proof_tasks.py", "logistream/core/proof_tasks_v2.py",
                       "reproduction/neural_crossover_tasks.py"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module in (
                        "logistream.core.proof_tasks", "reproduction.horn_suspension_dev") and \
                        any(a.name == "generate" for a in node.names):
                    callers.add(rel)
                elif isinstance(node, ast.Attribute) and node.attr == "generate" and \
                        isinstance(node.value, ast.Name) and node.value.id in ("proof_tasks", "PT"):
                    callers.add(rel)
        self.assertGreaterEqual(len(callers), 18)
        self.assertEqual(sorted(callers - sources), [])
        self.assertEqual(sorted(s for s in sources if not (ROOT / s).exists()), [])

    def test_used_configs_match_their_sources(self):
        tree = ast.parse((ROOT / "logistream" / "experiments" / "stage_a_baselines.py").read_text(encoding="utf-8"))
        grid = next(n.value for n in tree.body if isinstance(n, ast.Assign)
                    and any(getattr(x, "id", None) == "GRID" for x in n.targets))
        configs = [replace(v1.Config(), **{k.arg: ast.literal_eval(k.value) for k in c.keywords})
                   for c in grid.elts]
        self.assertEqual(configs, [nc.USED_CONFIGS[k] for k in "ABCDEF"])
        import json
        p = json.loads((ROOT / "reproduction" / "timed_horn_protocol.json").read_text(encoding="utf-8"))
        self.assertEqual(replace(v1.Config(), **p["config"]), nc.USED_CONFIGS["R"])
        self.assertIn("CONFIG = Config(depth=7, branch=2, distractors=4, constants=32)",
                      (ROOT / "reproduction" / "index_reuse.py").read_text(encoding="utf-8"))

    def test_every_condition_builds(self):
        for name, _, _ in nc.conditions():
            for i in list(nc.index_range(name, "dev"))[:5]:
                t = nc.task(name, "dev", i)
                self.assertTrue(t.snapshot.rules, name)


if __name__ == "__main__":
    unittest.main()
