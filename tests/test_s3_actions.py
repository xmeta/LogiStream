"""S3 (#127, #515) official run on GitHub Actions. No test cell is generated or scored here.

The GitHub REST API is a fake held in memory; no real tag or setting is touched.
"""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from reproduction import s3_actions as sa
from reproduction import s3_run_right as rr

ROOT = Path(__file__).resolve().parents[1]


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class FakeAPI:
    """Holds main and tag refs and tag objects like the central repository would."""

    def __init__(self, main):
        self.refs = {"heads/main": ("commit", main)}
        self.tags, self.calls, self.fail, self.on_tag = {}, [], {}, None
        self.data = {}  # GET path -> (status, body) for protection reads

    def request(self, method, path, body=None):
        self.calls.append((method, path))
        if (method, path) in self.fail:
            return self.fail[(method, path)], None
        if method == "GET" and path in self.data:
            return self.data[path]
        if method == "GET" and path.startswith("compare/"):
            return 200, {"status": "identical"}
        if method == "GET" and path.startswith("git/ref/"):
            name = path[len("git/ref/"):]
            if name not in self.refs:
                return 404, {"message": "Not Found"}
            kind, sha = self.refs[name]
            return 200, {"ref": f"refs/{name}", "object": {"type": kind, "sha": sha}}
        if method == "GET" and path.startswith("git/tags/"):
            sha = path[len("git/tags/"):]
            return (200, self.tags[sha]) if sha in self.tags else (404, None)
        if method == "POST" and path == "git/tags":
            sha = f"{len(self.tags) + 1:040x}"
            self.tags[sha] = dict(sha=sha, tag=body["tag"], message=body["message"],
                                  object={"type": body["type"], "sha": body["object"]})
            if self.on_tag:
                self.on_tag()
            return 201, self.tags[sha]
        if method == "POST" and path == "git/refs":
            name = body["ref"][len("refs/"):]
            if name in self.refs:
                return 422, {"message": "Reference already exists"}
            self.refs[name] = ("tag", body["sha"])
            return 201, {"ref": body["ref"], "object": {"type": "tag", "sha": body["sha"]}}
        if method == "GET":
            return 404, {"message": "Not Found"}
        raise AssertionError((method, path))


class ActionsRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "config", "user.name", "tester")
        git(self.root, "config", "user.email", "tester@example.invalid")
        auth = dict(experiment_id=rr.EXPERIMENT_ID, repository=rr.REPOSITORY, result=rr.OFFICIAL, tag=rr.TAG,
                    responsible="xmeta", environment=rr.environment())
        (self.root / "reproduction").mkdir()
        (self.root / rr.AUTHORIZATION).write_text(json.dumps(auth) + "\n")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "seed")
        self.sha = git(self.root, "rev-parse", "HEAD")
        self.api = FakeAPI(self.sha)
        self.ctx = dict(event_name="workflow_dispatch", ref="refs/heads/main", sha=self.sha,
                        repository="xmeta/LogiStream", actor="xmeta", actor_id="12345", triggering_actor="xmeta",
                        run_id="777", run_attempt="1",
                        workflow_ref="xmeta/LogiStream/.github/workflows/s3-official.yml@refs/heads/main")
        self.open = mock.patch.object(sa, "ENTRY_OPEN", True)
        self.protected = mock.patch.object(sa, "check_protection", return_value=None)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, ctx=None):
        ctx = ctx or self.ctx
        auth = sa.preflight(self.api, self.root, ctx)
        return sa.consume(self.api, auth, ctx)

    def _consumed(self):
        return "tags/" + rr.TAG in self.api.refs

    def test_closed_entry_stops_before_any_api_call(self):
        for call in (lambda: sa.preflight(self.api, self.root, self.ctx),
                     lambda: sa.verify_receipt(self.api, self.root, self.ctx, "0" * 40),
                     lambda: sa.main(["consume"]),
                     lambda: sa.main(["score", "--tag-object", "0" * 40])):
            with self.subTest(call=call), self.assertRaisesRegex(SystemExit, "official evaluation disabled"):
                call()
        self.assertEqual(self.api.calls, [])

    def test_unverified_protection_consumes_nothing(self):
        with self.open, self.assertRaisesRegex(sa.ActionsRunError, "rulesets could not be read"):
            self._run()
        self.assertFalse(self._consumed())
        self.assertNotIn(("POST", "git/tags"), self.api.calls)

    def test_one_consumption_and_its_receipt(self):
        with self.open, self.protected:
            receipt = self._run()
            self.assertTrue(self._consumed())
            self.assertEqual(self.api.refs["tags/" + rr.TAG], ("tag", receipt["tag_object"]))
            self.assertEqual((receipt["run_id"], receipt["actor_id"], receipt["canonical_commit"]),
                             ("777", "12345", self.sha))
            got = sa.verify_receipt(self.api, self.root, self.ctx, receipt["tag_object"])
            self.assertEqual(got, receipt)
            # A new dispatch, and a direct second creation, are both refused.
            again = dict(self.ctx, run_id="778")
            with self.assertRaisesRegex(sa.ActionsRunError, "already consumed"):
                self._run(again)
            with self.assertRaisesRegex(sa.ActionsRunError, "already consumed"):
                sa.consume(self.api, rr.load_authorization(self.root), again)
            # A concurrent attempt that passed every read still gets 422 for the ref.
            with mock.patch.object(sa, "check_central"), \
                    self.assertRaisesRegex(sa.ActionsRunError, "already exists"):
                sa.consume(self.api, rr.load_authorization(self.root), again)
            # The other run cannot score with this receipt.
            with self.assertRaisesRegex(sa.ActionsRunError, "another attempt"):
                sa.verify_receipt(self.api, self.root, again, receipt["tag_object"])

    def test_preconditions_refuse_before_consuming(self):
        cases = {
            "workflow_dispatch": dict(event_name="push"),
            "on main": dict(ref="refs/heads/other"),
            "belongs to": dict(repository="someone/LogiStream"),
            "must come from": dict(workflow_ref="xmeta/LogiStream/.github/workflows/other.yml@refs/heads/main"),
            "not the responsible": dict(actor="someone"),
            "not the responsible ": dict(triggering_actor="someone"),
            "never retried": dict(run_attempt="2"),
            "actor and run ids": dict(actor_id=""),
        }
        with self.open, self.protected:
            for why, change in cases.items():
                with self.subTest(why), self.assertRaisesRegex(sa.ActionsRunError, why.strip()):
                    self._run(dict(self.ctx, **change))
            with mock.patch.object(rr, "environment", return_value={"python": "other"}), \
                    self.assertRaisesRegex(sa.ActionsRunError, "runner environment differs"):
                self._run()
            self.api.refs["heads/main"] = ("commit", "f" * 40)
            with self.assertRaisesRegex(sa.ActionsRunError, "no longer the tip"):
                self._run()
            self.api.refs["heads/main"] = ("commit", self.sha)
            (self.root / "results").mkdir()
            (self.root / rr.OFFICIAL).write_text("{}")
            with self.assertRaisesRegex(sa.ActionsRunError, "clean|already exists"):
                self._run()
        self.assertFalse(self._consumed())
        self.assertNotIn(("POST", "git/tags"), self.api.calls)

    def test_missing_authorization_keeps_evaluation_disabled(self):
        git(self.root, "rm", "-q", rr.AUTHORIZATION)
        git(self.root, "commit", "-q", "-m", "drop")
        ctx = dict(self.ctx, sha=git(self.root, "rev-parse", "HEAD"))
        with self.open, self.protected, self.assertRaisesRegex(rr.RunRightError, "no committed authorization"):
            self._run(ctx)
        self.assertEqual(self.api.calls, [])

    def test_unknown_answer_for_the_ref_stops_without_retry(self):
        self.api.fail[("POST", "git/refs")] = 502
        with self.open, self.protected, self.assertRaisesRegex(sa.ActionsRunError, "record the incident"):
            self._run()
        self.assertEqual(self.api.calls.count(("POST", "git/refs")), 1)

    def test_no_answer_for_the_ref_is_unknown_and_not_retried(self):
        self.api.fail[("POST", "git/refs")] = 0
        with self.open, self.protected, self.assertRaisesRegex(sa.ActionsRunError, r"unknown \(0\)"):
            self._run()
        self.assertEqual(self.api.calls.count(("POST", "git/refs")), 1)

    def test_network_errors_read_as_no_answer(self):
        import urllib.error
        for err in (urllib.error.URLError("down"), TimeoutError("slow"), ConnectionResetError()):
            with self.subTest(err=type(err).__name__), \
                    mock.patch("urllib.request.urlopen", side_effect=err):
                status, _ = sa.GitHubAPI("t").request("POST", "git/refs", {})
                self.assertEqual(status, 0)

    def test_main_moving_before_the_ref_is_created_consumes_nothing(self):
        def merge():
            self.api.refs["heads/main"] = ("commit", "c" * 40)
        self.api.on_tag = merge
        with self.open, self.protected, self.assertRaisesRegex(sa.ActionsRunError, "no longer the tip"):
            self._run()
        self.assertFalse(self._consumed())
        self.assertNotIn(("POST", "git/refs"), self.api.calls)

    def test_score_refuses_a_commit_dropped_from_main(self):
        with self.open, self.protected:
            receipt = self._run()
            self.api.data[f"compare/{self.sha}...main"] = (200, {"status": "diverged"})
            with self.assertRaisesRegex(sa.ActionsRunError, "no longer on main"):
                sa.verify_receipt(self.api, self.root, self.ctx, receipt["tag_object"])

    def test_unknown_central_tag_state_refuses(self):
        self.api.fail[("GET", f"git/ref/tags/{rr.TAG}")] = 500
        with self.open, self.protected, self.assertRaisesRegex(sa.ActionsRunError, "already consumed"):
            self._run()
        self.assertFalse(self._consumed())

    def test_score_refuses_a_rerun_or_a_tag_that_is_not_the_receipt(self):
        with self.open, self.protected:
            receipt = self._run()
            with self.assertRaisesRegex(sa.ActionsRunError, "never retried"):
                sa.verify_receipt(self.api, self.root, dict(self.ctx, run_attempt="2"), receipt["tag_object"])
            with self.assertRaisesRegex(sa.ActionsRunError, "does not match the receipt"):
                sa.verify_receipt(self.api, self.root, self.ctx, "e" * 40)
            # A central tag replaced by another attempt's object is not this run's receipt.
            other = sa.binding(rr.load_authorization(self.root), self.ctx, "f" * 32)
            sha = "d" * 40
            self.api.tags[sha] = dict(sha=sha, tag=rr.TAG, message=sa.tag_message(other),
                                      object={"type": "commit", "sha": self.sha})
            self.api.refs["tags/" + rr.TAG] = ("tag", sha)
            with self.assertRaisesRegex(sa.ActionsRunError, "does not match the receipt"):
                sa.verify_receipt(self.api, self.root, self.ctx, receipt["tag_object"])
            self.api.refs["tags/" + rr.TAG] = ("tag", receipt["tag_object"])
            self.api.tags[receipt["tag_object"]]["message"] = "S3 official evaluation run right\n\n{}\n"
            with self.assertRaisesRegex(sa.ActionsRunError, "not a run-right record"):
                sa.verify_receipt(self.api, self.root, self.ctx, receipt["tag_object"])


RULESET = {"id": 7, "target": "tag", "enforcement": "active", "bypass_actors": [],
           "conditions": {"ref_name": {"include": ["refs/tags/run/*"], "exclude": []}},
           "rules": [{"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}]}


class Protection(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI("a" * 40)
        self.auth = {"responsible": "xmeta"}
        self.ctx = {"run_id": "777"}
        self.serve(RULESET)
        self.api.data.update({
            "environments/s3-official": (200, {
                "protection_rules": [{"type": "required_reviewers",
                                      "reviewers": [{"type": "User", "reviewer": {"login": "xmeta"}}]}],
                "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}),
            "environments/s3-official/deployment-branch-policies?per_page=100": (
                200, {"branch_policies": [{"name": "main", "type": "branch"}]}),
            "actions/runs/777/approvals": (200, [{"state": "approved", "user": {"login": "xmeta"},
                                                  "environments": [{"name": "s3-official"}]}]),
        })

    def serve(self, ruleset):
        # The list shows a tag ruleset that is active; only the detail tells the truth.
        self.api.data["rulesets?includes_parents=true&targets=tag&per_page=100"] = (
            200, [{"id": ruleset["id"], "target": "tag", "enforcement": "active"}])
        self.api.data[f"rulesets/{ruleset['id']}"] = (200, ruleset)

    def test_confirmed_protection_passes(self):
        sa.check_protection(self.api, self.auth, self.ctx)
        for include in (["refs/tags/run/s3-context-v1"], ["~ALL"]):
            self.serve(dict(RULESET, conditions={"ref_name": {"include": include, "exclude": []}}))
            sa.check_protection(self.api, self.auth, self.ctx)

    def test_ruleset_that_does_not_hold_refuses(self):
        hidden = {k: v for k, v in RULESET.items() if k != "bypass_actors"}
        cases = {
            "bypass list is not visible": hidden,
            "allows bypass": dict(RULESET, bypass_actors=[{"actor_type": "Integration", "actor_id": 1}]),
            "restricts creating": dict(RULESET, rules=RULESET["rules"] + [{"type": "creation"}]),
            "no active tag ruleset": dict(RULESET, enforcement="evaluate"),
            "no active tag ruleset ": dict(RULESET, rules=[{"type": "update"}, {"type": "deletion"}]),
            "no active tag ruleset  ": dict(RULESET, conditions={"ref_name": {"include": ["refs/tags/v*"]}}),
            "no active tag ruleset   ": dict(RULESET, conditions={"ref_name": {
                "include": ["refs/tags/run/*"], "exclude": ["refs/tags/run/s3-*"]}}),
            # GitHub's "*" does not cross "/", so these do not cover refs/tags/run/s3-context-v1.
            "no active tag ruleset    ": dict(RULESET, conditions={"ref_name": {"include": ["refs/tags/*"]}}),
            "no active tag ruleset     ": dict(RULESET, conditions={"ref_name": {"include": ["*"]}}),
            "no active tag ruleset      ": dict(RULESET, conditions={"ref_name": {"include": ["refs/*/run/*"]}}),
            # An exclude whose meaning is not certain is not accepted either.
            "no active tag ruleset       ": dict(RULESET, conditions={"ref_name": {
                "include": ["refs/tags/run/*"], "exclude": ["refs/tags/*"]}}),
            "no active tag ruleset        ": dict(RULESET, target="branch"),
            "no active tag ruleset         ": dict(RULESET, enforcement="disabled"),
            "allows bypass ": dict(RULESET, bypass_actors=None),
        }
        for why, ruleset in cases.items():
            with self.subTest(why):
                self.serve(ruleset)
                with self.assertRaisesRegex(sa.ActionsRunError, why.strip()):
                    sa.check_protection(self.api, self.auth, self.ctx)
        self.api.data["rulesets?includes_parents=true&targets=tag&per_page=100"] = (0, None)
        with self.assertRaisesRegex(sa.ActionsRunError, "could not be read"):
            sa.check_protection(self.api, self.auth, self.ctx)

    def test_ruleset_read_uses_the_separate_token_when_given(self):
        other = FakeAPI("a" * 40)
        with self.assertRaisesRegex(sa.ActionsRunError, "could not be read"):
            sa.check_protection(self.api, self.auth, self.ctx, ruleset_api=other)
        self.assertTrue(other.calls)

    def test_environment_that_does_not_hold_refuses(self):
        env = self.api.data["environments/s3-official"][1]
        cases = {
            "could not be read": ("environments/s3-official", (404, None)),
            "require the responsible": ("environments/s3-official", (200, dict(env, protection_rules=[]))),
            "only selected branches": ("environments/s3-official", (200, dict(
                env, deployment_branch_policy=None))),
            "from main only": ("environments/s3-official/deployment-branch-policies?per_page=100",
                               (200, {"branch_policies": [{"name": "*", "type": "branch"}]})),
            "has not approved": ("actions/runs/777/approvals", (200, [{"state": "approved",
                                 "user": {"login": "someone"}, "environments": [{"name": "s3-official"}]}])),
            "has not approved ": ("actions/runs/777/approvals", (200, [])),
        }
        for why, (path, answer) in cases.items():
            with self.subTest(why), mock.patch.dict(self.api.data, {path: answer}), \
                    self.assertRaisesRegex(sa.ActionsRunError, why.strip()):
                sa.check_protection(self.api, self.auth, self.ctx)


class Workflow(unittest.TestCase):
    text = (ROOT / sa.WORKFLOW).read_text(encoding="utf-8")

    def test_dispatch_only_least_privilege_and_ci_environment(self):
        t = self.text
        self.assertIn("on:\n  workflow_dispatch:\npermissions: {}\n", t)
        self.assertNotIn("push:", t)
        self.assertNotIn("pull_request", t)
        self.assertIn("    environment: s3-official\n", t)
        self.assertEqual(t.count("contents: write"), 1)
        self.assertIn("  score:\n    needs: consume\n", t)
        score = t.split("  score:\n", 1)[1]
        self.assertIn("    permissions:\n      contents: read\n", score)
        self.assertNotIn("write", score)
        self.assertEqual(t.count("python-version: '3.13.5'"), 2)
        self.assertEqual(t.count("runs-on: ubuntu-24.04"), 2)
        self.assertIn("cancel-in-progress: false", t)
        self.assertEqual((ROOT / "requirements.txt").read_text().strip(), "numpy==2.3.5")
        consume = t.split("  consume:\n", 1)[1].split("  score:\n", 1)[0]
        self.assertIn("S3_RULESET_TOKEN: ${{ secrets.S3_RULESET_READ_TOKEN }}", consume)
        self.assertEqual(t.count("secrets."), 1)


if __name__ == "__main__":
    unittest.main()
