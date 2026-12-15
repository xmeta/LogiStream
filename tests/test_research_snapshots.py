"""Disposable local Git fixtures: no fetch, dependencies or real evidence."""

from copy import deepcopy
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from reproduction import audit_research_snapshots as audit


def manifest(snapshot, blob, path="report.md"):
    return {"experiments": [{"id": "E-FIXTURE", "snapshot": snapshot,
                             "path": path, "blob_sha": blob,
                             "artifacts": [{"path": "never-read.json"}]}]}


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
