"""S3 (#127) central run right. No test cell is generated or scored here.

Consumption is exercised against a temporary bare repository standing in for the
central remote, with a stub in place of the scorer.
"""
from contextlib import ExitStack
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from reproduction import s3_context as s3
from reproduction import s3_context_panel as panels
from reproduction import s3_run_right as rr

ROOT = Path(__file__).resolve().parents[1]


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def stub_score(calls):
    def score(split, right):
        calls.append((split, rr.is_consumed(right)))
        return {"decision": {"status": "STUB"}}
    return score


class CentralRunRight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.central = base / "central.git"
        git(base, "init", "-q", "--bare", "-b", "main", str(self.central))
        seed = base / "seed"
        git(base, "init", "-q", "-b", "main", str(seed))
        auth = dict(experiment_id=rr.EXPERIMENT_ID, repository=rr.REPOSITORY, result=rr.OFFICIAL, tag=rr.TAG,
                    responsible="tester", environment=rr.environment())
        (seed / "reproduction").mkdir()
        (seed / "results").mkdir()
        (seed / "results" / ".keep").write_text("")
        (seed / rr.AUTHORIZATION).write_text(json.dumps(auth) + "\n")
        for name in ("docs/s3-context-protocol.md", "reproduction/s3_context_panel.py",
                     "logistream/experiments/s3_context.py", "reproduction/s3_context.py",
                     "reproduction/s3_run_right.py", "docs/s3-run-right.md"):
            (seed / name).parent.mkdir(parents=True, exist_ok=True)
            (seed / name).write_bytes((ROOT / name).read_bytes())
        self._identity(seed)
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "seed")
        git(seed, "push", "-q", str(self.central), "main")
        self.a, self.b = self._clone("a"), self._clone("b")

    def tearDown(self):
        self.tmp.cleanup()

    def _identity(self, repo):
        git(repo, "config", "user.name", "tester")
        git(repo, "config", "user.email", "tester@example.invalid")

    def _clone(self, name):
        path = Path(self.tmp.name) / name
        git(self.tmp.name, "clone", "-q", str(self.central), str(path))
        self._identity(path)
        return path

    def _simulate(self, root, responsible="tester", out=rr.OFFICIAL, score=None):
        """Exercise only the cooperative state machine against this temporary repository."""
        auth, commit = rr.preflight(out, responsible, root, remote_is_central=lambda u: True)
        right = rr.consume(auth, commit, root)
        with (root / rr.OFFICIAL).open("x", encoding="utf-8") as stream:
            result = (score or stub_score([]))("synthetic", right)
            result.update(commit=commit, run_tag_object=right.tag_object, responsible=right.responsible)
            json.dump(result, stream)
        return result

    def _remote_tag(self):
        return git(self.a, "ls-remote", "--tags", "origin", f"refs/tags/{rr.TAG}")

    def test_one_consumption_across_clones(self):
        calls = []
        res = self._simulate(self.a, score=stub_score(calls))
        self.assertEqual(calls, [("synthetic", True)])
        self.assertEqual(res["commit"], git(self.a, "rev-parse", "HEAD"))
        saved = json.loads((self.a / rr.OFFICIAL).read_text())
        self.assertEqual((saved["run_tag_object"], saved["responsible"]), (res["run_tag_object"], "tester"))
        self.assertTrue(self._remote_tag().startswith(res["run_tag_object"]))
        message = git(self.a, "cat-file", "-p", res["run_tag_object"])
        body = json.loads(message.split("\n\n", 2)[2].strip())
        self.assertEqual((body["canonical_commit"], body["environment"]), (res["commit"], rr.environment()))
        # Another clone, before and after its own preflight, cannot consume again.
        with self.assertRaisesRegex(rr.RunRightError, "already consumed"):
            self._simulate(self.b)
        auth = rr.load_authorization(self.b)
        with self.assertRaisesRegex(rr.RunRightError, "central consumption refused"):
            rr.consume(auth, git(self.b, "rev-parse", "HEAD"), self.b)
        self.assertFalse((self.b / rr.OFFICIAL).exists())
        # The same clone refuses too, even after the result file is removed.
        (self.a / rr.OFFICIAL).unlink()
        with self.assertRaisesRegex(rr.RunRightError, "already consumed|local run tag"):
            self._simulate(self.a)

    def test_identical_attempts_from_two_clones_create_one_ref(self):
        # Both clones pass preflight before either pushes, and build byte-identical
        # tag objects (same commit, tagger, time and nonce). Only one may consume.
        pre = [rr.preflight(rr.OFFICIAL, "tester", r, remote_is_central=lambda u: True) for r in (self.a, self.b)]
        fixed = dict(now="2026-12-16T00:00:00+00:00")
        with mock.patch.object(rr, "_nonce", return_value="0" * 32), \
                mock.patch.dict("os.environ", GIT_COMMITTER_DATE="2026-12-16T00:00:00+00:00"):
            first = rr.consume(*pre[0], self.a, **fixed)
            with self.assertRaisesRegex(rr.RunRightError, "no new ref was created"):
                rr.consume(*pre[1], self.b, **fixed)
        self.assertEqual(git(self.b, "rev-parse", f"refs/tags/{rr.TAG}"), first.tag_object)  # identical object
        self.assertTrue(self._remote_tag().startswith(first.tag_object))

    def test_nonce_makes_attempts_distinct(self):
        self.assertNotEqual(rr._nonce(), rr._nonce())

    def test_push_url_must_be_the_single_central_url(self):
        other = Path(self.tmp.name) / "other.git"
        git(self.tmp.name, "init", "-q", "--bare", str(other))
        git(self.a, "remote", "set-url", "--push", "origin", str(other))
        with self.assertRaisesRegex(rr.RunRightError, "exactly one fetch and push URL"):
            self._simulate(self.a)
        git(self.a, "config", "--unset", "remote.origin.pushurl")
        git(self.a, "remote", "set-url", "--add", "origin", str(other))
        with self.assertRaisesRegex(rr.RunRightError, "exactly one fetch and push URL"):
            self._simulate(self.a)
        self.assertEqual(self._remote_tag(), "")

    def test_preconditions_refuse_before_consuming(self):
        cases = {
            "only official output": dict(out="results/other.json"),
            "not the responsible": dict(responsible="someone-else"),
        }
        for why, kw in cases.items():
            with self.subTest(why), self.assertRaisesRegex(rr.RunRightError, why):
                self._simulate(self.a, **kw)
        with mock.patch.object(rr, "environment", return_value={"python": "other"}), \
                self.assertRaisesRegex(rr.RunRightError, "environment differs"):
            self._simulate(self.a)
        with self.assertRaisesRegex(rr.RunRightError, "exactly one fetch and push URL, both xmeta/logistream"):
            rr.preflight(rr.OFFICIAL, "tester", self.a)
        (self.a / "stray.txt").write_text("x")
        with self.assertRaisesRegex(rr.RunRightError, "clean"):
            self._simulate(self.a)
        (self.a / "stray.txt").unlink()
        (self.b / "extra.txt").write_text("x")
        git(self.b, "add", "extra.txt")
        git(self.b, "commit", "-q", "-m", "local only")
        with self.assertRaisesRegex(rr.RunRightError, "fetched main tip"):
            self._simulate(self.b)
        self.assertEqual(self._remote_tag(), "")
        self.assertFalse((self.a / rr.OFFICIAL).exists())

    def test_missing_authorization_keeps_evaluation_disabled(self):
        git(self.a, "rm", "-q", rr.AUTHORIZATION)
        git(self.a, "commit", "-q", "-m", "drop authorization")
        git(self.a, "push", "-q", "origin", "main")
        with self.assertRaisesRegex(rr.RunRightError, "no committed authorization"):
            self._simulate(self.a)
        self.assertEqual(self._remote_tag(), "")

    def test_failure_after_consumption_is_not_retried(self):
        def broken(split, right):
            raise RuntimeError("scoring failed")
        with self.assertRaisesRegex(RuntimeError, "scoring failed"):
            self._simulate(self.a, score=broken)
        self.assertTrue((self.a / rr.OFFICIAL).exists())  # reserved file is kept
        self.assertNotEqual(self._remote_tag(), "")
        with self.assertRaisesRegex(rr.RunRightError, "do not rerun"):
            self._simulate(self.b)


class Guards(unittest.TestCase):
    def test_official_and_cli_stop_before_side_effects(self):
        with ExitStack() as stack:
            untouched = [
                stack.enter_context(mock.patch.object(module, name))
                for module, names in (
                    (rr, ("_git", "preflight", "consume")),
                    (s3, ("evaluate", "panel", "train_ranker", "run", "check_scope")),
                    (Path, ("mkdir", "open")),
                )
                for name in names
            ]
            for entry, args in (
                (s3.official, (rr.OFFICIAL, "xmeta")),
                (s3.main, ([rr.OFFICIAL, "--responsible", "xmeta"],)),
            ):
                with self.subTest(entry=entry.__name__), self.assertRaisesRegex(SystemExit, "official evaluation disabled"):
                    entry(*args)
            for operation in untouched:
                operation.assert_not_called()

    def test_test_split_stops_before_sampling_or_scoring(self):
        with mock.patch.object(panels, "Random") as random:
            with self.assertRaisesRegex(ValueError, "train/dev only"):
                panels.panel("test", "id")
            random.assert_not_called()

        with ExitStack() as stack:
            untouched = [
                stack.enter_context(mock.patch.object(s3, name))
                for name in ("panel", "base_snapshot", "train_ranker", "run", "check_scope")
            ]
            for entry, args in (
                (s3.run_cell, ("test", "id", object())),
                (s3.run_scope, ("test",)),
                (s3.evaluate, ("test",)),
            ):
                with self.subTest(entry=entry.__name__), self.assertRaisesRegex(ValueError, "train/dev only"):
                    entry(*args)
            for operation in untouched:
                operation.assert_not_called()

    def test_dev_diagnostics_reach_only_diagnostic_panels_with_stubs(self):
        with (
            mock.patch.object(s3, "panel", return_value=[]) as panel,
            mock.patch.object(s3, "base_snapshot"),
            mock.patch.object(s3, "train_ranker") as train,
            mock.patch.object(s3, "decision", return_value={}),
            mock.patch.object(s3, "run") as run,
            mock.patch.object(s3, "check_scope") as check_scope,
        ):
            train.return_value.weights = []
            self.assertEqual(s3.evaluate("dev")["split"], "dev")
            self.assertEqual(panel.call_args_list, [
                mock.call("train", "id"), mock.call("dev", "id"), mock.call("dev", "load"),
                mock.call("dev", "pair"), mock.call("dev", "scope"),
            ])
            run.assert_not_called()
            check_scope.assert_not_called()

    def test_activation_is_not_committed_with_the_mechanism(self):
        # Activation (responsible, environment) is a separate owner decision.
        self.assertFalse((ROOT / rr.AUTHORIZATION).exists())
        with self.assertRaisesRegex(rr.RunRightError, "no committed authorization"):
            rr.load_authorization(ROOT)

    def test_push_flags(self):
        ref = f"refs/tags/{rr.TAG}:refs/tags/{rr.TAG}"
        self.assertEqual(rr.push_flags(f"To /x\n*\t{ref}\t[new tag]\nDone\n"), ["*"])
        self.assertEqual(rr.push_flags(f"To /x\n=\t{ref}\t[up to date]\nDone\n"), ["="])
        self.assertEqual(rr.push_flags("Done\n"), [])

    def test_github_slug(self):
        for url in ("https://github.com/xmeta/LogiStream", "https://github.com/xmeta/LogiStream.git",
                    "git@github.com:xmeta/logistream.git", "ssh://git@github.com/xmeta/LogiStream"):
            self.assertEqual(rr.github_slug(url), "xmeta/logistream")
        for url in ("https://example.com/xmeta/LogiStream", "/tmp/central.git",
                    "https://github.com/xmeta/LogiStream/../other"):
            self.assertNotEqual(rr.github_slug(url), "xmeta/logistream")


if __name__ == "__main__":
    unittest.main()
