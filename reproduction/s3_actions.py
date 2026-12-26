"""S3 (#127, #515): one-shot official run on GitHub Actions. The entry stays closed.

The workflow ``.github/workflows/s3-official.yml`` runs two jobs:

``consume`` (``contents: write``) checks, before anything is consumed, that the
run was dispatched on ``main`` by the responsible person named in the committed
authorization, that the runner matches the authorized environment, that the
dispatched commit is still the tip of ``main``, that no official result and no
central run tag exist, and that the server-side protection holds. It then
creates an annotated tag whose message binds the attempt (experiment, commit,
responsible, actor id, environment, run id, run attempt, workflow, nonce) and
creates the ref ``refs/tags/run/s3-context-v1`` through the REST API. Only a
``201 Created`` for that ref is the central receipt of a new creation; ``422``
(the ref exists) and every other answer stop without scoring.

``score`` (``contents: read``) re-reads the central ref and its tag object, and
proceeds only when they carry this run's own receipt on its first attempt.
A failed run is never retried: a re-run has ``run_attempt`` 2 or more and is
refused, and a new dispatch finds the ref already created.

Until the separate unlock PR sets ``ENTRY_OPEN``, every entry stops before any
API call. ``check_protection`` is implemented by the next PR of #515; until then
it refuses, so opening the entry alone cannot consume. See docs/s3-run-right.md.
"""

from argparse import ArgumentParser
import json
import os
from pathlib import Path
import re
import secrets
import sys
import urllib.error
import urllib.request

from reproduction import s3_run_right as rr

ENTRY_OPEN = False  # set only by the separate unlock PR of #515
ENVIRONMENT = "s3-official"
WORKFLOW = ".github/workflows/s3-official.yml"
TAG_REF = f"refs/tags/{rr.TAG}"
BOUND = ("experiment_id", "canonical_commit", "responsible", "actor_id", "environment",
         "run_id", "run_attempt", "workflow_ref", "attempt")


class ActionsRunError(rr.RunRightError):
    """A precondition, the consumption or the receipt failed; nothing is scored."""


class GitHubAPI:
    """Minimal REST client for one repository. Returns (status, decoded JSON or None)."""

    def __init__(self, token, repository=rr.REPOSITORY, base="https://api.github.com"):
        self.token, self.repository, self.base = token, repository, base

    def request(self, method, path, body=None):
        url = f"{self.base}/repos/{self.repository}/{path}"
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Accept": "application/vnd.github+json", "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "logistream-s3-official"})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as err:
            status, raw = err.code, err.read()
        try:
            return status, json.loads(raw) if raw else None
        except ValueError:
            return status, None


def run_context(env=None):
    """The GitHub Actions run, from the runner's environment variables."""
    env = os.environ if env is None else env
    keys = dict(event_name="GITHUB_EVENT_NAME", ref="GITHUB_REF", sha="GITHUB_SHA",
                repository="GITHUB_REPOSITORY", actor="GITHUB_ACTOR", actor_id="GITHUB_ACTOR_ID",
                triggering_actor="GITHUB_TRIGGERING_ACTOR", run_id="GITHUB_RUN_ID",
                run_attempt="GITHUB_RUN_ATTEMPT", workflow_ref="GITHUB_WORKFLOW_REF")
    return {k: env.get(v, "") for k, v in keys.items()}


def check_entry_open():
    if not ENTRY_OPEN:
        raise ActionsRunError("S3 official evaluation disabled: the entry opens only by the separate "
                              "unlock PR and the owner's explicit release")


def check_trigger(ctx, auth):
    """The run is the first attempt of a dispatch on main by the responsible person."""
    if ctx["event_name"] != "workflow_dispatch":
        raise ActionsRunError("the official run starts only by workflow_dispatch")
    if ctx["ref"] != "refs/heads/main":
        raise ActionsRunError("the official run must be dispatched on main")
    if ctx["repository"].lower() != rr.REPOSITORY:
        raise ActionsRunError(f"the official run belongs to {rr.REPOSITORY}")
    if ctx["workflow_ref"].lower() != f"{rr.REPOSITORY}/{WORKFLOW}@refs/heads/main":
        raise ActionsRunError(f"the official run must come from {WORKFLOW} on main")
    who = auth["responsible"].lower()
    if ctx["actor"].lower() != who or ctx["triggering_actor"].lower() != who:
        raise ActionsRunError("the authenticated actor is not the responsible person named in the authorization")
    if not ctx["actor_id"].isdigit() or not ctx["run_id"].isdigit():
        raise ActionsRunError("the run must carry GitHub's actor and run ids")
    if ctx["run_attempt"] != "1":
        raise ActionsRunError("a failed official run is never retried (run_attempt must be 1)")
    if not re.fullmatch(r"[0-9a-f]{40}", ctx["sha"]):
        raise ActionsRunError("the run must name one commit")


def check_runner(auth):
    if rr.environment() != auth["environment"]:
        raise ActionsRunError(f"runner environment differs from the authorized one: {rr.environment()}")


def check_checkout(root, ctx):
    head = rr._git(root, "rev-parse", "--verify", "HEAD").stdout.strip()
    if head != ctx["sha"]:
        raise ActionsRunError("the checkout must be the dispatched commit")
    if rr._git(root, "status", "--porcelain", "--untracked-files=all").stdout.strip():
        raise ActionsRunError("working tree must be clean")
    if rr._git(root, "cat-file", "-e", f"HEAD:{rr.AUTHORIZATION}", check=False).returncode != 0:
        raise ActionsRunError("authorization must be committed on the canonical commit")
    path = Path(root) / rr.OFFICIAL
    if path.exists() or path.is_symlink() or \
            rr._git(root, "cat-file", "-e", f"HEAD:{rr.OFFICIAL}", check=False).returncode == 0:
        raise ActionsRunError("official result already exists: do not rerun")


def check_central(api, ctx):
    status, ref = api.request("GET", "git/ref/heads/main")
    if status != 200 or (ref or {}).get("object", {}).get("sha") != ctx["sha"]:
        raise ActionsRunError("the dispatched commit is no longer the tip of main: dispatch again")
    status, _ = api.request("GET", f"git/ref/tags/{rr.TAG}")
    if status != 404:
        raise ActionsRunError("run right already consumed on the central repository (or unknown): do not rerun")


def check_protection(api, auth, ctx):
    """Server-side tag protection and environment approval; implemented by the next PR of #515."""
    raise ActionsRunError("tag protection and environment approval are not verified yet: do not consume")


def preflight(api, root, ctx):
    """Everything checked before consumption. Returns the authorization."""
    check_entry_open()
    auth = rr.load_authorization(root)
    check_trigger(ctx, auth)
    check_runner(auth)
    check_checkout(root, ctx)
    check_central(api, ctx)
    check_protection(api, auth, ctx)
    return auth


def binding(auth, ctx, nonce):
    return dict(experiment_id=rr.EXPERIMENT_ID, canonical_commit=ctx["sha"], responsible=auth["responsible"],
                actor_id=ctx["actor_id"], environment=dict(auth["environment"]), run_id=ctx["run_id"],
                run_attempt=ctx["run_attempt"], workflow_ref=ctx["workflow_ref"], attempt=nonce)


def tag_message(bound):
    return f"S3 official evaluation run right\n\n{json.dumps(bound, sort_keys=True, ensure_ascii=False)}\n"


def parse_message(message):
    head, sep, body = message.partition("\n\n")
    if head != "S3 official evaluation run right" or not sep:
        raise ActionsRunError("central tag is not an S3 run right")
    try:
        bound = json.loads(body)
    except ValueError:
        raise ActionsRunError("central tag message is not a run-right record") from None
    if not isinstance(bound, dict) or set(bound) != set(BOUND):
        raise ActionsRunError("central tag message is not a run-right record")
    return bound


def consume(api, auth, ctx):
    """Create the run tag once through the API. A 201 for the ref is the receipt; never retried."""
    bound = binding(auth, ctx, secrets.token_hex(16))
    message = tag_message(bound)
    status, tag = api.request("POST", "git/tags", dict(tag=rr.TAG, message=message, object=ctx["sha"], type="commit"))
    if status != 201 or not tag or tag.get("object", {}).get("sha") != ctx["sha"] or tag.get("tag") != rr.TAG:
        raise ActionsRunError(f"could not create the run tag object ({status}); nothing consumed")
    tag_object = tag["sha"]
    status, ref = api.request("POST", "git/refs", dict(ref=TAG_REF, sha=tag_object))
    if status == 422:
        raise ActionsRunError("central consumption refused: the run tag already exists; do not retry")
    if status != 201:
        raise ActionsRunError(f"central consumption unknown ({status}): stop, record the incident, do not retry")
    ref = ref or {}
    obj = ref.get("object", {})
    if ref.get("ref") != TAG_REF or obj.get("sha") != tag_object or obj.get("type") != "tag":
        raise ActionsRunError("central receipt does not match this attempt: stop, record the incident")
    return dict(bound, tag=rr.TAG, tag_object=tag_object)


def verify_receipt(api, root, ctx, tag_object):
    """In the scoring job: the central tag is this run's own receipt, on its first attempt."""
    check_entry_open()
    auth = rr.load_authorization(root)
    check_trigger(ctx, auth)
    check_runner(auth)
    check_checkout(root, ctx)
    status, ref = api.request("GET", f"git/ref/tags/{rr.TAG}")
    obj = (ref or {}).get("object", {})
    if status != 200 or obj.get("type") != "tag" or obj.get("sha") != tag_object:
        raise ActionsRunError("central run tag does not match the receipt of this run")
    status, tag = api.request("GET", f"git/tags/{tag_object}")
    if status != 200 or not tag or tag.get("tag") != rr.TAG or tag.get("object", {}).get("sha") != ctx["sha"]:
        raise ActionsRunError("central run tag does not point at the dispatched commit")
    bound = parse_message(tag.get("message", ""))
    if bound != binding(auth, ctx, bound["attempt"]):
        raise ActionsRunError("central run tag was consumed by another attempt: do not score")
    return dict(bound, tag=rr.TAG, tag_object=tag_object)


def _output(name, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(f"{name}={value}\n")


def main(argv=None):
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="step", required=True)
    sub.add_parser("consume")
    score = sub.add_parser("score")
    score.add_argument("--tag-object", required=True)
    args = parser.parse_args(argv)
    check_entry_open()  # before reading any token or calling the API
    api, root, ctx = GitHubAPI(os.environ["GITHUB_TOKEN"]), Path.cwd(), run_context()
    if args.step == "consume":
        receipt = consume(api, preflight(api, root, ctx), ctx)
        _output("tag_object", receipt["tag_object"])
        json.dump(receipt, sys.stdout, sort_keys=True)
        print()
        return
    receipt = verify_receipt(api, root, ctx, args.tag_object)
    from reproduction import s3_context

    s3_context.official(rr.OFFICIAL, receipt["responsible"])


if __name__ == "__main__":
    main()
