from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from reproduction.evidence_cost import ARMS, CONDITIONS, CONFIRM_SEEDS, DEV_SEEDS, REPEATS, resume
from reproduction.evidence_cost_decision import CHANCE, TIMES, decide, dominates

ENV = dict(commit="c", dirty=False, confirm=True)


def rows(time=None, memory=None):
    """A complete run in which every arm costs 100 unless given otherwise."""
    time, memory = time or {}, memory or {}
    checks, times = [], []
    for condition in CONDITIONS:
        kinds = dict(certain=condition[2], supported=64 * condition[2], not_derived=0)
        for seed in CONFIRM_SEEDS:
            key = dict(environment=ENV, condition=list(condition), seed=seed)
            checks.append(dict(key, audit=dict(answers=65 * condition[2], arms=len(ARMS), **kinds),
                               memory={a: dict(peak_bytes=memory.get(a, 100)) for a in ARMS}))
            runs = {a: [dict(kinds, **dict.fromkeys(TIMES, time.get(a, 100) / 4))] * REPEATS
                    for a in ARMS}
            runs["chance"] = [dict.fromkeys(CHANCE, 1)] * REPEATS
            times.append(dict(key, runs=runs))
    return deepcopy(checks), deepcopy(times)


class DecisionTests(unittest.TestCase):
    def test_dominance_needs_no_gain_and_one_loss(self):
        self.assertTrue(dominates(1.05, 1.0))
        self.assertTrue(dominates(1.0, 1.05))
        self.assertFalse(dominates(1.0, 1.0))
        self.assertFalse(dominates(0.95, 9.0))
        self.assertFalse(dominates(9.0, 0.95))

    def test_status_follows_the_conditions(self):
        result = decide(*rows(time={"incremental": 50}, memory={"incremental": 300}))
        self.assertEqual((result["status"], result["fastest"]), ("SUPPORTED", len(CONDITIONS)))
        result = decide(*rows(memory={"incremental": 300}))
        self.assertEqual((result["status"], result["adopt"]), ("REFUTED", []))
        checks, times = rows(time={"incremental": 50})
        for row in times[:len(CONFIRM_SEEDS)]:
            for run in row["runs"]["incremental"]:
                run["query_ns"] = 1000
        result = decide(checks, times)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["counts"], dict(undominated=71, dominated=1, unresolved=0))

    def test_noisy_control_blocks_adoption(self):
        result = decide(*rows(time={"incremental": 50, "rebind-again": 106}))
        self.assertEqual(result["counts"]["unresolved"], len(CONDITIONS))
        self.assertEqual((result["adopt"], result["fastest"]), ([], 0))
        self.assertEqual(result["status"], "PARTIAL")

    def test_any_wrong_answer_invalidates_the_run(self):
        checks, times = rows()
        checks[5]["audit"] = dict(error="cache, atom 3")
        self.assertEqual(decide(checks, times)["status"], "INVALID")
        checks, times = rows()
        times[5]["runs"]["closure"][2]["certain"] += 1
        self.assertEqual(decide(checks, times)["status"], "INVALID")
        checks, times = rows()
        checks[5]["memory"]["cache"] = dict(error="exit 101")
        self.assertEqual(decide(checks, times)["status"], "INVALID")

    def test_incomplete_or_mixed_runs_are_refused(self):
        def broken(change):
            checks, times = rows()
            change(checks, times)
            with self.assertRaises(ValueError):
                decide(checks, times)
        broken(lambda c, t: t.pop())
        broken(lambda c, t: t.append(t[0]))
        broken(lambda c, t: t[3]["runs"]["rebuild"].pop())
        broken(lambda c, t: t[3]["runs"].pop("cache"))
        broken(lambda c, t: c[3]["audit"].update(answers=1))
        broken(lambda c, t: t[3].update(environment=dict(ENV, commit="d")))
        broken(lambda c, t: [r.update(environment=dict(ENV, commit="d")) for r in t])
        broken(lambda c, t: [r.update(environment=dict(ENV, dirty=True)) for r in c])


class RunnerTests(unittest.TestCase):
    def test_seeds_are_separate(self):
        self.assertFalse(set(DEV_SEEDS) & set(CONFIRM_SEEDS))
        self.assertEqual(len(CONDITIONS), 72)

    def test_resume_drops_an_interrupted_row_and_refuses_another_run(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "rows.jsonl"
            self.assertEqual(resume(path, ENV), set())
            line = json.dumps(dict(environment=ENV, condition=list(CONDITIONS[0]), seed=1)) + "\n"
            path.write_text(line + line[:9], encoding="utf8")
            self.assertEqual(resume(path, ENV), {(CONDITIONS[0], 1)})
            self.assertEqual(path.read_text(encoding="utf8"), line)
            with self.assertRaises(SystemExit):
                resume(path, dict(ENV, commit="d"))


if __name__ == "__main__":
    unittest.main()
