"""Resuming the #505 confirmatory run after a kernel change (#578)."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from reproduction import unified_audit as study
from reproduction import unified_audit_resume as resume
from reproduction.unified_audit_decision import decide, same_platform, same_run
from tests import test_unified_audit as base

OLD = "Linux-6.18.44-fc-v5705-x86_64-with-glibc2.39"
NEW = "Linux-6.18.44-fc-v5796-x86_64-with-glibc2.39"


def env(**change):
    return dict(dict(commit="c", dirty=False, confirm=True, python="3.13.18", platform=OLD),
                **change)


class PlatformTests(unittest.TestCase):
    def test_only_the_kernel_release_may_differ(self):
        self.assertTrue(same_platform(OLD, NEW))
        self.assertTrue(same_platform(OLD, "Linux-7.0.1-x86_64-with-glibc2.39"))
        for other in ("Linux-6.18.44-fc-v5705-aarch64-with-glibc2.39",
                      "Linux-6.18.44-fc-v5705-x86_64-with-glibc2.40",
                      "Darwin-6.18.44-fc-v5705-x86_64-with-glibc2.39",
                      "Linux-6.18.44-fc-v5705-x86_64"):
            self.assertFalse(same_platform(OLD, other), other)
        self.assertTrue(same_platform("p", "p"))
        self.assertFalse(same_platform("p", "q"))

    def test_every_other_field_must_match(self):
        self.assertTrue(same_run(env(), env(platform=NEW)))
        for change in (dict(commit="d"), dict(dirty=True), dict(confirm=False),
                       dict(python="3.13.5"), dict(extra=1)):
            self.assertFalse(same_run(env(), env(**change)), change)


class DecisionAcrossKernels(unittest.TestCase):
    def test_kernel_change(self):
        cells = base.DecisionTests().rows
        rows = cells()
        for i, row in enumerate(rows):
            row["environment"] = env(platform=NEW if i % 2 else OLD)
        found = decide(rows)
        self.assertEqual(found["status"], "REFUTED")
        self.assertEqual(found["platforms"], sorted((OLD, NEW)))
        self.assertNotIn("platforms", decide(cells()))
        for change in (dict(platform=NEW.replace("x86_64", "aarch64")), dict(commit="d"),
                       dict(python="3.13.5")):
            broken = deepcopy(rows)
            broken[1]["environment"] = env(**change)
            with self.assertRaisesRegex(ValueError, "mixed runs"):
                decide(broken)


class ResumeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.output = Path(directory.name) / "rows.jsonl"

    def write(self, *rows, tail=""):
        self.output.write_text("".join(json.dumps(r) + "\n" for r in rows) + tail,
                               encoding="utf8")

    def test_written_cells(self):
        row = dict(environment=env(), kind="mixed", seed=1051, budget=8192)
        self.write(row, tail='{"half')
        self.assertEqual(resume.written(self.output, env(platform=NEW)),
                         {("mixed", 1051, 8192)})
        self.assertEqual(self.output.read_text(encoding="utf8"), json.dumps(row) + "\n")
        for other in (env(commit="d"), env(python="3.13.5"),
                      env(platform=NEW.replace("glibc2.39", "glibc2.40"))):
            with self.assertRaisesRegex(SystemExit, "another run"):
                resume.written(self.output, other)

    def test_drive_measures_only_missing_cells(self):
        cells = [("mixed", 1051, 8192), ("mixed", 1051, 32768)]
        self.write(dict(environment=env(), kind="mixed", seed=1051, budget=8192))
        measured = []
        with patch.object(study, "plan", return_value=cells), \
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


if __name__ == "__main__":
    unittest.main()
