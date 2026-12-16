"""S3 (#127) central run right. No test cell is generated or scored here.

Consumption is exercised against a temporary bare repository standing in for the
central remote, with a stub in place of the scorer.
"""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from reproduction import s3_run_right as rr
from reproduction.s3_context import official
from reproduction.s3_context_panel import panel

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

    def _official(self, root, responsible="tester", out=rr.OFFICIAL, score=None):
        return official(out, responsible, root=root, remote_is_central=lambda u: True,
                        score=score or stub_score([]))

    def _remote_tag(self):
        return git(self.a, "ls-remote", "--tags", "origin", f"refs/tags/{rr.TAG}")

    def test_one_consumption_across_clones(self):
        calls = []
        res = self._official(self.a, score=stub_score(calls))
        self.assertEqual(calls, [("test", True)])
        self.assertEqual(res["commit"], git(self.a, "rev-parse", "HEAD"))
        self.assertIn(rr.AUTHORIZATION, res["sha256"])
        saved = json.loads((self.a / rr.OFFICIAL).read_text())
        self.assertEqual((saved["run_tag_object"], saved["responsible"]), (res["run_tag_object"], "tester"))
        self.assertTrue(self._remote_tag().startswith(res["run_tag_object"]))
        message = git(self.a, "cat-file", "-p", res["run_tag_object"])
        body = json.loads(message.split("\n\n", 2)[2].strip())
        self.assertEqual((body["canonical_commit"], body["environment"]), (res["commit"], rr.environment()))
        # Another clone, before and after its own preflight, cannot consume again.
        with self.assertRaisesRegex(rr.RunRightError, "already consumed"):
            self._official(self.b)
        auth = rr.load_authorization(self.b)
        with self.assertRaisesRegex(rr.RunRightError, "central consumption refused"):
            rr.consume(auth, git(self.b, "rev-parse", "HEAD"), self.b)
        self.assertFalse((self.b / rr.OFFICIAL).exists())
        # The same clone refuses too, even after the result file is removed.
        (self.a / rr.OFFICIAL).unlink()
        with self.assertRaisesRegex(rr.RunRightError, "already consumed|local run tag"):
            self._official(self.a)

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
            self._official(self.a)
        git(self.a, "config", "--unset", "remote.origin.pushurl")
        git(self.a, "remote", "set-url", "--add", "origin", str(other))
        with self.assertRaisesRegex(rr.RunRightError, "exactly one fetch and push URL"):
            self._official(self.a)
        self.assertEqual(self._remote_tag(), "")

    def test_preconditions_refuse_before_consuming(self):
        cases = {
            "only official output": dict(out="results/other.json"),
            "not the responsible": dict(responsible="someone-else"),
        }
        for why, kw in cases.items():
            with self.subTest(why), self.assertRaisesRegex(rr.RunRightError, why):
                self._official(self.a, **kw)
        with mock.patch.object(rr, "environment", return_value={"python": "other"}), \
                self.assertRaisesRegex(rr.RunRightError, "environment differs"):
            self._official(self.a)
        with self.assertRaisesRegex(rr.RunRightError, "exactly one fetch and push URL, both xmeta/logistream"):
            official(rr.OFFICIAL, "tester", root=self.a, score=stub_score([]))
        (self.a / "stray.txt").write_text("x")
        with self.assertRaisesRegex(rr.RunRightError, "clean"):
            self._official(self.a)
        (self.a / "stray.txt").unlink()
        (self.b / "extra.txt").write_text("x")
        git(self.b, "add", "extra.txt")
        git(self.b, "commit", "-q", "-m", "local only")
        with self.assertRaisesRegex(rr.RunRightError, "fetched main tip"):
            self._official(self.b)
        self.assertEqual(self._remote_tag(), "")
        self.assertFalse((self.a / rr.OFFICIAL).exists())

    def test_missing_authorization_keeps_evaluation_disabled(self):
        git(self.a, "rm", "-q", rr.AUTHORIZATION)
        git(self.a, "commit", "-q", "-m", "drop authorization")
        git(self.a, "push", "-q", "origin", "main")
        with self.assertRaisesRegex(rr.RunRightError, "no committed authorization"):
            self._official(self.a)
        self.assertEqual(self._remote_tag(), "")

    def test_failure_after_consumption_is_not_retried(self):
        def broken(split, right):
            raise RuntimeError("scoring failed")
        with self.assertRaisesRegex(RuntimeError, "scoring failed"):
            self._official(self.a, score=broken)
        self.assertTrue((self.a / rr.OFFICIAL).exists())  # reserved file is kept
        self.assertNotEqual(self._remote_tag(), "")
        with self.assertRaisesRegex(rr.RunRightError, "do not rerun"):
            self._official(self.b)


class Guards(unittest.TestCase):
    def test_test_split_needs_the_consumed_right(self):
        class RunRight:  # same name, not consumed
            consumed, experiment_id = False, rr.EXPERIMENT_ID
        for right in (None, object(), RunRight()):
            with self.subTest(right=right), self.assertRaisesRegex(ValueError, "run right"):
                panel("test", "id", right)

    def test_committed_authorization_is_the_approved_one(self):
        # Owner decision recorded in #376 and docs/s3-run-right.md.
        auth = rr.load_authorization(ROOT)
        self.assertEqual(auth["responsible"], "xmeta")
        self.assertEqual(auth["environment"], {"python": "CPython 3.13.18", "numpy": "2.5.3",
                                               "system": "Linux", "machine": "x86_64"})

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
