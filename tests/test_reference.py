import io
import os
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from reproduction import run
from reproduction.verify_reproduction import SAVED, compare


class ReferenceTests(unittest.TestCase):
    def test_catalog(self):
        jobs = run.JOBS
        self.assertEqual(len({j.name for j in jobs}), len(jobs))
        self.assertEqual(len({j.output for j in jobs}), len(jobs))
        for job in jobs:
            with self.subTest(job=job.name):
                self.assertIsNotNone(find_spec(job.module))
                self.assertEqual(
                    job.baseline is None,
                    job.module.startswith("logistream.benchmarks."),
                )
                if job.baseline:
                    self.assertTrue((SAVED / job.baseline).is_file())

    def test_selected_run_is_isolated(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(run, "REPRO", Path(tmp)),
            patch.object(run, "run_job") as execute,
            patch.object(run, "verify") as verify,
        ):
            run.main(["routing", "budget", "--run-id", "trial"])
            folder = Path(tmp) / "trial"
            self.assertTrue(folder.is_dir())
            jobs = [call.args[0] for call in execute.call_args_list]
            self.assertEqual([job.name for job in jobs], ["routing", "budget"])
            self.assertEqual(
                [call.args for call in verify.call_args_list],
                [(job, folder) for job in jobs],
            )
            for name in ("trial", "../results", ".."):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    run.main(["routing", "--run-id", name])
            self.assertEqual(execute.call_count, 2)

    @patch.dict(os.environ, LOGISTREAM_SKIP_TIMING="1")
    def test_ci_runs_tests_and_checks_only_deterministic_jobs(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(run, "REPRO", Path(tmp)),
            patch.object(run, "run_job") as execute,
            patch.object(run, "verify") as verify,
            patch.object(subprocess, "run") as tests,
        ):
            run.main(["all"])
            tests.assert_called_once()
            self.assertIn("unittest", tests.call_args.args[0])
            expected = [j for j in run.JOBS if j.baseline]
            self.assertEqual([c.args[0] for c in execute.call_args_list], expected)
            self.assertEqual([c.args[0] for c in verify.call_args_list], expected)

    def test_failed_process_preserves_previous_result(self):
        with TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            job = run.JOBS[0]
            output = Path(tmp) / job.output
            output.write_bytes(b"previous")
            error = subprocess.CalledProcessError(1, job.module)
            with (
                patch.object(subprocess, "run", side_effect=error),
                self.assertRaises(subprocess.CalledProcessError),
            ):
                run.run_job(job, Path(tmp), {})
            self.assertEqual(output.read_bytes(), b"previous")
            self.assertEqual(list(Path(tmp).iterdir()), [output])

    def test_comparison_contract(self):
        self.assertEqual(
            compare(
                {"environment": 1, "x": [1.0]}, {"environment": 2, "x": [1.0 + 1e-11]}
            ),
            1,
        )
        for other in (True, 1.0, 2):
            with self.assertRaisesRegex(AssertionError, r"\$\.x\[0\]"):
                compare({"x": [1]}, {"x": [other]})
        with self.assertRaises(AssertionError):
            compare({"environment": {}}, {})
