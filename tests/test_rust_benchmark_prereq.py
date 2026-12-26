"""#516: the Rust benchmarks stop before building unless GNU time is present."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from reproduction import rust_kernel_benchmark, rust_revision_benchmark

GNU = "time (GNU Time) 1.9\nCopyright (C) 2018 Free Software Foundation, Inc.\n"


def completed(stdout, returncode=0):
    return subprocess.CompletedProcess(["time", "--version"], returncode, stdout, "")


class GnuTimePrerequisite(unittest.TestCase):
    # os.access and the --version call are mocked, so these tests behave the
    # same on POSIX and on Windows, where chmod cannot clear the execute bit.
    def setUp(self):
        handle = tempfile.NamedTemporaryFile(delete=False)
        handle.close()
        self.path = handle.name
        self.addCleanup(os.unlink, self.path)

    def check(self, *, executable=True, run=None):
        with mock.patch.object(rust_kernel_benchmark.os, "access",
                               return_value=executable) as access, \
                mock.patch.object(rust_kernel_benchmark.subprocess, "run",
                                  side_effect=run) as called:
            rust_kernel_benchmark.require_gnu_time(self.path)
        access.assert_called_once_with(self.path, os.X_OK)
        return called

    def test_missing_path_names_gnu_time(self):
        missing = os.path.join(os.path.dirname(self.path), "no-such-time")
        with self.assertRaisesRegex(RuntimeError, "GNU time is required"):
            rust_kernel_benchmark.require_gnu_time(missing)

    def test_non_executable_file_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "GNU time is required"):
            self.check(executable=False, run=AssertionError("must not run"))

    def test_gnu_version_is_accepted(self):
        called = self.check(run=[completed(GNU)])
        called.assert_called_once()
        self.assertEqual(called.call_args.args[0], [self.path, "--version"])

    def test_non_gnu_time_is_rejected(self):
        for result in (completed(""), completed("time 1.0\n"), completed(GNU, 1),
                       OSError("exec format error"),
                       subprocess.TimeoutExpired("time", 10)):
            with self.subTest(result=result), \
                    self.assertRaisesRegex(RuntimeError, "GNU time is required"):
                self.check(run=[result])

    def test_benchmarks_stop_before_cargo(self):
        for module in (rust_kernel_benchmark, rust_revision_benchmark):
            with self.subTest(module=module.__name__), \
                    mock.patch.object(module.os.path, "isfile", return_value=False), \
                    mock.patch.object(module.subprocess, "run") as run:
                with self.assertRaisesRegex(RuntimeError, "GNU time is required"):
                    module.main()
                run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
