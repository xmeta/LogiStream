"""Order of explicit jobs around the optional stop-on-mismatch CLI flag."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import patch

from reproduction import run
from reproduction.reference import Job


class ReferenceFailFastTests(unittest.TestCase):
    def test_explicit_jobs_keep_default_order_and_opt_in_stops(self):
        jobs = tuple(Job(name, "fixture", name + ".json", name + "-baseline.json")
                     for name in ("a", "b"))
        folder = Path("synthetic") / "trial"
        cases = (
            (["a", "b"], True, ["run a", "run b", "verify a"]),
            (["a", "b", "--fail-fast"], True, ["run a", "verify a"]),
            (["a", "b", "--fail-fast"], False, ["run a", "verify a", "run b", "verify b"]),
        )
        for argv, mismatch, expected in cases:
            calls = []

            def execute(job, where, _env):
                self.assertEqual(where, folder)
                calls.append("run " + job.name)

            def verify(job, where):
                self.assertEqual(where, folder)
                calls.append("verify " + job.name)
                if mismatch and job.name == "a":
                    raise AssertionError("synthetic difference")

            with self.subTest(argv=argv, mismatch=mismatch), patch.object(
                Path, "mkdir", autospec=True
            ) as mkdir, patch.multiple(run, JOBS=jobs, REPRO=folder.parent,
                                      run_job=execute, verify=verify):
                if mismatch:
                    with self.assertRaisesRegex(AssertionError, "^synthetic difference$"):
                        run.main(argv + ["--run-id", "trial"])
                else:
                    run.main(argv + ["--run-id", "trial"])
                mkdir.assert_called_once_with(folder, parents=True, exist_ok=False)
            self.assertEqual(calls, expected)

    def test_fail_fast_cannot_be_used_with_all_or_list(self):
        for base in ("all", "--list"):
            with self.subTest(base=base), patch.object(Path, "mkdir") as mkdir, patch.object(
                run, "run_job"
            ) as execute, patch.object(run, "verify") as verify, redirect_stderr(StringIO()) as err:
                with self.assertRaises(SystemExit) as error:
                    run.main([base, "--fail-fast"])
            self.assertEqual(error.exception.code, 2)
            self.assertIn("--fail-fast requires explicitly named jobs", err.getvalue())
            mkdir.assert_not_called()
            execute.assert_not_called()
            verify.assert_not_called()
