"""Resuming the #505 confirmatory run after a kernel change (#578)."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from reproduction import unified_audit as study
from reproduction import unified_audit_resume as resume
from reproduction.unified_audit_decision import decide, same_platform, same_run
from tests import test_unified_audit as base

OLD = "Linux-6.18.44-fc-v5705-x86_64-with-glibc2.39"
NEW = "Linux-6.18.44-fc-v5796-x86_64-with-glibc2.39"
ROOT = Path(__file__).resolve().parent.parent


def env(**change):
    return dict(dict(commit="c", dirty=False, confirm=True, python="3.13.18", platform=OLD),
                **change)


class PlatformTests(unittest.TestCase):
    def test_only_the_recorded_kernel_change(self):
        self.assertTrue(same_platform(OLD, NEW))
        self.assertTrue(same_platform(NEW, OLD))
        self.assertTrue(same_platform("p", "p"))
        for other in ("Linux-6.18.44-fc-v5797-x86_64-with-glibc2.39",
                      "Linux-7.0.1-x86_64-with-glibc2.39",
                      "Linux-6.18.44-fc-v5705-aarch64-with-glibc2.39",
                      "Linux-6.18.44-fc-v5705-x86_64-with-glibc2.40", "p"):
            self.assertFalse(same_platform(OLD, other), other)

    def test_every_other_field_must_match(self):
        self.assertTrue(same_run(env(), env(platform=NEW)))
        for change in (dict(commit="d"), dict(dirty=True), dict(confirm=False),
                       dict(python="3.13.5"), dict(extra=1), dict(platform="p")):
            self.assertFalse(same_run(env(), env(**change)), change)


class DecisionAcrossKernels(unittest.TestCase):
    def test_kernel_change(self):
        cells = base.DecisionTests().rows
        rows = cells()
        for i, row in enumerate(rows):
            row["environment"] = env(platform=NEW if i % 2 else OLD)
        found = decide(rows)
        self.assertEqual(found["status"], "REFUTED")
        self.assertEqual(set(found["platforms"]), {OLD, NEW})
        self.assertEqual(sum(n for g in found["platforms"].values() for n in g.values()),
                         len(rows))
        self.assertNotIn("platforms", decide(cells()))
        for change in (dict(platform=NEW.replace("v5796", "v5797")), dict(commit="d"),
                       dict(python="3.13.5")):
            broken = deepcopy(rows)
            broken[1]["environment"] = env(**change)
            with self.assertRaisesRegex(ValueError, "mixed runs"):
                decide(broken)


CELL = dict(graph="doid", kind="mixed", seed=1051, budget=8192)


class WrittenTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "rows.jsonl"

    def write(self, *rows, tail=""):
        self.output.write_text("".join(json.dumps(r) + "\n" for r in rows) + tail,
                               encoding="utf8")

    def test_written_cells(self):
        row = dict(CELL, environment=env(), configs={})
        self.write(row, tail='{"half')
        self.assertEqual(resume.written(self.output, env(platform=NEW), "doid", False),
                         {("mixed", 1051, 8192)})
        self.assertEqual(self.output.read_text(encoding="utf8"), json.dumps(row) + "\n")
        memory = dict(CELL, environment=env(), memory={})
        self.write(memory)
        self.assertEqual(resume.written(self.output, env(), "doid", True),
                         {("mixed", 1051, 8192)})

    def test_refusals(self):
        row = dict(CELL, environment=env(), configs={})
        cases = {
            "another run": [dict(row, environment=env(commit="d"))],
            "another graph": [dict(row, graph="cl")],
            "another mode": [dict(CELL, environment=env(), memory={})],
            "unplanned": [dict(row, seed=1041)],
            "twice": [row, row],
        }
        for message, rows in cases.items():
            self.write(*rows, tail='{"half')
            with self.assertRaisesRegex(SystemExit, message):
                resume.written(self.output, env(), "doid", False)
            self.assertTrue(self.output.read_text(encoding="utf8").endswith('{"half'),
                            "a refused file is left as it was")
        self.write(dict(CELL, kind="moving", environment=env(), memory={}))
        with self.assertRaisesRegex(SystemExit, "unplanned"):  # Memory runs only mixed.
            resume.written(self.output, env(), "doid", True)

    def test_drive_measures_only_missing_cells(self):
        planned = [("mixed", 1051, 8192), ("mixed", 1051, 32768)]
        self.write(dict(CELL, environment=env(), configs={}))
        measured = []
        with patch.object(study, "plan", return_value=planned), \
                patch.object(study, "inputs", return_value=([1, 2], [])), \
                patch.object(study, "measure",
                             side_effect=lambda h, w, b, name: measured.append(name) or {}):
            resume.drive("doid", self.output, False, env(platform=NEW))
        self.assertEqual(measured, ["doid/mixed/1051/32768"])
        rows = [json.loads(x) for x in self.output.read_text(encoding="utf8").splitlines()]
        self.assertEqual([r["budget"] for r in rows], [8192, 32768])
        self.assertEqual(rows[1]["environment"], env(platform=NEW))
        self.assertEqual(rows[1]["records"], 2)

    def test_environment_keys_match_the_runner(self):
        with patch.object(study.subprocess, "run") as git:
            git.return_value.stdout = ""
            runner = study.environment(False)
        self.assertEqual(list(resume.environment("c")), list(runner))


# A recorded tree whose runner marks every row, so the test sees which code measured.
OLD_RUNNER = textwrap.dedent('''
    import os
    from pathlib import Path

    def plan(graph, confirm):
        assert graph == "synthetic" and confirm
        return [("chain", 0, 8192), ("chain", 0, 32768), ("fork", 0, 8192)]

    def inputs(graph, kind, seed, confirm):
        return [1, 2, 3], []

    def measure(history, work, budget, label):
        cache = Path("reproduced").resolve()
        return dict(old=Path(__file__).resolve().parent.parent.as_posix(),
                    label=label, cache=cache.is_dir())

    def memory(history, work, budget):
        return dict(old=True)
''')


class ResumeEndToEnd(unittest.TestCase):
    """git archive, the child process and the recorded tree's runner, on fake inputs."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.top = Path(directory.name)
        self.repository = self.top / "recorded"
        package = self.repository / "reproduction"
        package.mkdir(parents=True)
        # A namespace package, as in this repository.
        (package / "unified_audit.py").write_text(OLD_RUNNER)
        git = lambda *a: subprocess.run(("git", *a), cwd=self.repository, check=True,
                                        capture_output=True)
        git("init", "-q")
        git("add", ".")
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
            "commit", "-q", "-m", "recorded")
        self.commit = subprocess.run(("git", "rev-parse", "HEAD"), cwd=self.repository,
                                     check=True, capture_output=True,
                                     text=True).stdout.strip()

    def run_resume(self, output, *extra):
        # The checkout and the git commands are the fake repository's; the
        # resume module and its checks come from this repository.
        command = (sys.executable, "-c",
                   "import sys; sys.path.insert(0, sys.argv.pop(1)); "
                   "from reproduction.unified_audit_resume import main; main()",
                   str(ROOT), self.commit, "synthetic", str(output), *extra)
        environ = dict(os.environ, GIT_DIR=str(self.repository / ".git"),
                       GIT_WORK_TREE=str(self.repository))
        return subprocess.run(command, cwd=self.repository, env=environ,
                              capture_output=True, text=True)

    def test_resume_runs_the_recorded_code(self):
        output = self.top / "synthetic.jsonl"
        mine = resume.environment(self.commit)
        first = dict(environment=mine, graph="synthetic", kind="chain", seed=0,
                     budget=8192, configs={"written": True})
        output.write_text(json.dumps(first) + "\n" + '{"half', encoding="utf8")
        done = self.run_resume(output)
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = [json.loads(x) for x in output.read_text(encoding="utf8").splitlines()]
        self.assertEqual([(r["kind"], r["budget"]) for r in rows],
                         [("chain", 8192), ("chain", 32768), ("fork", 8192)])
        self.assertEqual(rows[0], first)  # Not measured again.
        for row in rows[1:]:
            self.assertEqual(row["environment"], mine)
            self.assertNotEqual(row["configs"]["old"], self.repository.as_posix())
            self.assertNotEqual(row["configs"]["old"], ROOT.as_posix())
            self.assertTrue(row["configs"]["cache"])
        self.assertEqual(rows[1]["configs"]["label"], "synthetic/chain/0/32768")
        again = self.run_resume(output)  # Nothing left: nothing is measured.
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(len(output.read_text(encoding="utf8").splitlines()), 3)

    def test_refuses_a_dirty_checkout_and_another_commit(self):
        output = self.top / "synthetic.jsonl"
        (self.repository / "reproduction" / "unified_audit.py").write_text("changed")
        dirty = self.run_resume(output)
        self.assertNotEqual(dirty.returncode, 0)
        self.assertIn("clean checkout", dirty.stderr)
        subprocess.run(("git", "checkout", "-q", "--", "."), cwd=self.repository, check=True)
        row = dict(environment=resume.environment("0" * 40), graph="synthetic",
                   kind="chain", seed=0, budget=8192, configs={})
        output.write_text(json.dumps(row) + "\n", encoding="utf8")
        other = self.run_resume(output)
        self.assertNotEqual(other.returncode, 0)
        self.assertIn("another run", other.stderr)
        self.assertEqual(len(output.read_text(encoding="utf8").splitlines()), 1)


class CommittedResult(unittest.TestCase):
    """The committed #505 decision follows from the committed rows."""

    def test_decision_matches_the_rows(self):
        folder = ROOT / "results" / "unified-audit"
        rows = [json.loads(line) for g in ("doid", "cl", "hp", "obi", "synthetic")
                for line in (folder / f"{g}.jsonl").read_text(encoding="utf8").splitlines()]
        committed = json.loads((folder / "decision.json").read_text(encoding="utf8"))
        self.assertEqual(json.loads(json.dumps(decide(rows))), committed)
        self.assertEqual((committed["total"]["status"], committed["after_first"]["status"]),
                         ("REFUTED", "SUPPORTED"))
        self.assertEqual(committed["failures"], {})


if __name__ == "__main__":
    unittest.main()
