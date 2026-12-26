"""#516: the Rust benchmarks stop before building when GNU time is missing."""
import os
import tempfile
import unittest
from unittest import mock

from reproduction import rust_kernel_benchmark, rust_revision_benchmark


class GnuTimePrerequisite(unittest.TestCase):
    def test_missing_path_names_gnu_time(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = os.path.join(directory, "time")
            with self.assertRaisesRegex(RuntimeError, "GNU time is required"):
                rust_kernel_benchmark.require_gnu_time(missing)

    def test_non_executable_file_is_rejected(self):
        with tempfile.NamedTemporaryFile() as handle:
            os.chmod(handle.name, 0o600)
            with self.assertRaisesRegex(RuntimeError, "GNU time is required"):
                rust_kernel_benchmark.require_gnu_time(handle.name)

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
