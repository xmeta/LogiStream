"""Disposable local Git fixtures: no fetch, dependencies or real evidence."""

from copy import deepcopy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from reproduction import audit_research_snapshots as audit


def manifest(snapshot, blob, path="report.md", artifacts=None):
    if artifacts is None:
        artifacts = [{"path": "never-read.json"}]
    return {"experiments": [{"id": "E-FIXTURE", "snapshot": snapshot,
                             "path": path, "blob_sha": blob,
                             "artifacts": list(artifacts)}]}


@unittest.skipUnless(shutil.which("git"), "local Git required for tree fixtures")
class LocalHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.git("init", "--quiet", "--template=", "--object-format=sha1")
        (self.root / "report.md").write_bytes(b"old synthetic report\n")
        self.git("add", "--", "report.md")
        self.git("commit", "--quiet", "-m", "old")
        self.old = self.git("rev-parse", "HEAD")
        self.old_blob = self.git("rev-parse", "HEAD:report.md")
        (self.root / "report.md").write_bytes(b"corrected synthetic report\n")
        self.git("add", "--", "report.md")
        self.git("commit", "--quiet", "-m", "new")
        self.new = self.git("rev-parse", "HEAD")
        self.new_blob = self.git("rev-parse", "HEAD:report.md")

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_ALLOW_PROTOCOL="", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.run(
            ["git", "-c", "user.name=Synthetic", "-c", "user.email=synthetic@example.invalid",
             "-c", "commit.gpgsign=false", *args], cwd=self.root, env=env,
            check=True, capture_output=True, text=True, timeout=5,
        ).stdout.strip()

    def test_old_report_and_corrected_pin_are_distinct(self):
        tracked = [self.root / name for name in
                   ("report.md", ".git/HEAD", ".git/index", ".git/config")]
        before = [p.read_bytes() for p in tracked]
        self.assertEqual(audit.audit(self.root, manifest(self.old, self.old_blob)), 1)
        with self.assertRaisesRegex(ValueError, "not the pinned regular blob"):
            audit.audit(self.root, manifest(self.old, self.new_blob))
        self.assertEqual(audit.audit(self.root, manifest(self.new, self.new_blob)), 1)
        self.assertEqual([p.read_bytes() for p in tracked], before)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.new)

    def test_missing_history_and_absent_report_are_distinct(self):
        with self.assertRaisesRegex(audit.Incomplete, "snapshot commit unavailable"):
            audit.audit(self.root, manifest("f" * 40, self.new_blob))
        with self.assertRaisesRegex(ValueError, "report path absent"):
            audit.audit(self.root, manifest(self.new, self.new_blob, "absent.md"))

    def test_matching_tree_entry_without_local_blob_is_incomplete(self):
        before = self.git("ls-tree", self.old, "--", "report.md")
        self.assertEqual(before, f"100644 blob {self.old_blob}\treport.md")
        loose_blob = self.root / ".git" / "objects" / self.old_blob[:2] / self.old_blob[2:]
        loose_blob.unlink()  # Remove only the disposable fixture's old object.
        self.assertEqual(self.git("ls-tree", self.old, "--", "report.md"), before)
        self.assertEqual(audit.audit(self.root, manifest(self.new, self.new_blob)), 1)
        with self.assertRaisesRegex(audit.Incomplete, "local report blob unavailable"):
            audit.audit(self.root, manifest(self.old, self.old_blob))

    def result_history(self):
        path = "results/probe.json"
        (self.root / "results").mkdir()
        (self.root / path).write_bytes(b'{"result":"registered"}\n')
        self.git("add", "--", path)
        self.git("commit", "--quiet", "-m", "synthetic result")
        old = self.git("rev-parse", "HEAD")
        old_blob = self.git("rev-parse", "HEAD:" + path)
        (self.root / path).write_bytes(b'{"result":"different"}\n')
        self.git("add", "--", path)
        self.git("commit", "--quiet", "-m", "changed result, same report")
        new = self.git("rev-parse", "HEAD")
        new_blob = self.git("rev-parse", "HEAD:" + path)
        self.assertNotEqual(old_blob, new_blob)
        self.assertEqual(self.git("rev-parse", "HEAD:report.md"), self.new_blob)
        return path, old, old_blob, new, new_blob

    def cli(self, data, *, check_results=True):
        (self.root / "research").mkdir(exist_ok=True)
        (self.root / audit.REGISTRY).write_text(json.dumps(data), encoding="utf-8")
        # Use the same entry and registry loader with an isolated repository root.
        run = ("from pathlib import Path; import sys; "
               "from reproduction import audit_research_snapshots as audit; "
               "audit.ROOT = Path(sys.argv[1]); raise SystemExit(audit.main(sys.argv[2:]))")
        args = ["--check-results"] if check_results else []
        return subprocess.run(
            [sys.executable, "-B", "-E", "-S", "-c", run, str(self.root), *args],
            cwd=Path(audit.__file__).resolve().parents[1], capture_output=True,
            text=True, timeout=20,
        )

    def test_default_cli_ignores_results_and_preserves_report_status_and_stdout(self):
        path, old, _, _, new_blob = self.result_history()
        item = {"path": path, "blob_sha": new_blob}
        normal = manifest(old, self.new_blob, artifacts=(item,))
        plan = manifest(old, self.new_blob, artifacts=())
        plan["experiments"][0]["kind"] = "PLAN"
        report_only = "research snapshot audit PASS: 1 registered report blobs\n"
        for data, expected, out in (
            (normal, 0, report_only),
            (plan, 0, report_only),
            (manifest(old, self.old_blob, artifacts=(item,)), 1, ""),
            (manifest("f" * 40, self.new_blob, artifacts=(item,)), 2, ""),
        ):
            proc = self.cli(data, check_results=False)
            self.assertEqual((proc.returncode, proc.stdout), (expected, out), proc.stderr)
        self.assertEqual(self.cli(normal).returncode, 1)
        proc = self.cli(plan)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("0 registered result blobs", proc.stdout)

    def test_result_blob_belongs_to_registered_tree_not_worktree_or_execution_commit(self):
        path, old, old_blob, new, new_blob = self.result_history()
        for snapshot, result, expected in ((old, old_blob, 0), (old, new_blob, 1), (new, new_blob, 0)):
            with self.subTest(snapshot=snapshot, result=result):
                item = {"path": path, "blob_sha": result, "execution_commit": new, "version_source": "REPORT"}
                proc = self.cli(manifest(snapshot, self.new_blob, artifacts=(item,)))
                self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
                if expected:
                    self.assertIn("result is not the pinned regular blob in snapshot", proc.stderr)
                    self.assertEqual(proc.stdout, "")
                else:
                    self.assertIn("1 registered result blobs", proc.stdout)
        self.assertEqual(self.git("rev-parse", "HEAD"), new)
        self.assertEqual(self.git("rev-parse", "HEAD:" + path), new_blob)

    def test_result_absent_nonregular_and_missing_object_remain_distinct(self):
        path, old, old_blob, _, new_blob = self.result_history()
        item = {"path": path, "blob_sha": old_blob}
        proc = self.cli(manifest(self.new, self.new_blob, artifacts=(item,)))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("result path absent in snapshot", proc.stderr)

        self.git("update-index", "--cacheinfo", f"120000,{new_blob},{path}")
        self.git("commit", "--quiet", "-m", "synthetic symlink tree entry")
        symlink = self.git("rev-parse", "HEAD")
        proc = self.cli(manifest(symlink, self.new_blob,
                                 artifacts=({"path": path, "blob_sha": new_blob},)))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("result is not the pinned regular blob", proc.stderr)

        loose_blob = self.root / ".git" / "objects" / old_blob[:2] / old_blob[2:]
        loose_blob.unlink()  # Only this disposable fixture's result object.
        self.assertIn(old_blob, self.git("ls-tree", old, "--", path))
        proc = self.cli(manifest(old, self.new_blob, artifacts=(item,)))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("local result blob unavailable", proc.stderr)

    def test_report_errors_take_priority_and_unsafe_results_are_not_probed(self):
        path, old, old_blob, _, _ = self.result_history()
        item = {"path": path, "blob_sha": old_blob}
        malformed = (item, {"path": "results/../escape.json", "blob_sha": old_blob})
        with self.assertRaisesRegex(audit.Incomplete, "snapshot commit unavailable"):
            audit.audit(self.root, manifest("f" * 40, self.new_blob, artifacts=malformed),
                        check_results=True)
        with self.assertRaisesRegex(ValueError, "report is not the pinned regular blob"):
            audit.audit(self.root, manifest(old, self.old_blob, artifacts=malformed),
                        check_results=True)
        for bad in (malformed, (item, item), ({"path": path, "blob_sha": "--help"},), (None,)):
            with self.subTest(bad=bad), patch.object(audit.subprocess, "run",
                                                     wraps=subprocess.run) as runner:
                with self.assertRaisesRegex(ValueError, "invalid .*result"):
                    audit.audit(self.root, manifest(old, self.new_blob, artifacts=bad),
                                check_results=True)
                self.assertEqual([c.args[0][2] for c in runner.call_args_list],
                                 ["rev-parse", "config", "rev-parse", "ls-tree", "cat-file"])
                for c in runner.call_args_list:
                    self.assertEqual(c.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")
                    self.assertEqual(c.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
                    self.assertFalse(c.kwargs["shell"])

    def test_promisor_blocks_object_resolution_even_on_missing_commit(self):
        self.git("config", "--local", "remote.origin.promisor", "true")
        with patch.dict(os.environ, {"GIT_DIR": "/untrusted", "GIT_ALLOW_PROTOCOL": "https",
                                     "GIT_NO_LAZY_FETCH": "0"}), \
                patch.object(audit.subprocess, "run", wraps=subprocess.run) as runner:
            with self.assertRaisesRegex(audit.Incomplete, "partial/promisor"):
                audit.audit(self.root, manifest("f" * 40, self.new_blob))
        self.assertEqual([c.args[0][2] for c in runner.call_args_list], ["rev-parse", "config"])
        for c in runner.call_args_list:
            self.assertEqual(c.kwargs["cwd"], self.root)
            self.assertFalse(c.kwargs["shell"])
            self.assertEqual(c.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")
            self.assertEqual(c.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
            self.assertNotIn("GIT_DIR", c.kwargs["env"])


class GuardTests(unittest.TestCase):
    def test_all_manifest_fields_checked_before_git(self):
        root = Path(__file__).resolve().parents[1]
        good = manifest("a" * 40, "b" * 40)
        original, = good["experiments"]
        row = {**original, "id": "E-SECOND"}
        invalid = [
            original,  # Duplicate ID.
            {**row, "snapshot": "--help"}, {**row, "snapshot": "a" * 7},
            {**row, "blob_sha": "b" * 64}, {**row, "path": "../escape.md"},
            {**row, "path": ":(glob)report.md"}, {**row, "path": "bad/\nreport.md"},
            {**row, "id": "E-FIXTURE\nextra"},
        ]
        with patch.object(audit.subprocess, "run") as runner:
            for bad in invalid:
                data = deepcopy(good)
                data["experiments"].append(bad)
                with self.subTest(row=bad), self.assertRaises(ValueError):
                    audit.audit(root, data)
            runner.assert_not_called()

    def test_timeout_and_unavailable_git_exit_incomplete(self):
        for error in (subprocess.TimeoutExpired("git", 5), FileNotFoundError("git")):
            out = io.StringIO()
            with self.subTest(error=error), \
                    patch.object(audit, "_load_registry", return_value=manifest("a" * 40, "b" * 40)), \
                    patch.object(audit.subprocess, "run", side_effect=error), \
                    patch.object(audit.sys, "stderr", out):
                self.assertEqual(audit.main([]), 2)
                self.assertIn("INCOMPLETE", out.getvalue())

    def test_matched_oid_probe_wrong_type_and_timeout(self):
        root = Path(__file__).resolve().parents[1]
        stamp, blob = "a" * 40, "b" * 40

        def reply(code, stdout=b""):
            return subprocess.CompletedProcess((), code, stdout, b"")

        match = f"100644 blob {blob}\treport.md\0".encode("ascii")
        replies = [reply(0, os.fsencode(root) + b"\n"), reply(1),
                   reply(0, stamp.encode("ascii") + b"\n"), reply(0, match)]
        for end, error, message in (
            (reply(0, b"tree\n"), ValueError, "pinned report object is not a blob"),
            (subprocess.TimeoutExpired("cat-file", 5), audit.Incomplete, "cat-file timed out"),
        ):
            with self.subTest(error=error), \
                    patch.object(audit.subprocess, "run", side_effect=[*replies, end]) as runner:
                with self.assertRaisesRegex(error, message):
                    audit.audit(root, manifest(stamp, blob))
                self.assertEqual(runner.call_count, 5)
                self.assertEqual(runner.call_args.args[0],
                                 ["git", "--literal-pathspecs", "cat-file", "-t", "--", blob])
                self.assertEqual(runner.call_args.kwargs["cwd"], root)
                self.assertFalse(runner.call_args.kwargs["shell"])
                self.assertEqual(runner.call_args.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")
                self.assertEqual(runner.call_args.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
                self.assertEqual(runner.call_args.kwargs["timeout"], audit._GIT_TIMEOUT)

    def test_ls_tree_error_does_not_become_missing_path(self):
        root = Path(__file__).resolve().parents[1]
        stamp = "a" * 40
        def reply(code, stdout=b"", stderr=b""):
            return subprocess.CompletedProcess((), code, stdout, stderr)
        replies = [reply(0, os.fsencode(root) + b"\n"), reply(1),
                   reply(0, stamp.encode() + b"\n"), reply(128, stderr=b"missing tree")]
        with patch.object(audit.subprocess, "run", side_effect=replies) as runner:
            with self.assertRaisesRegex(audit.Incomplete, "snapshot tree unavailable"):
                audit.audit(root, manifest(stamp, "b" * 40))
        self.assertEqual(runner.call_count, 4)
