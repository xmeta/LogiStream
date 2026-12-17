"""Cooperative one-shot state machine for S3 (#127); not official authorization.

The official entry point does not call this module.

The right is consumed by creating the annotated tag ``run/s3-context-v1`` on the
central remote without force. Consumption counts only when the push reports the
creation of a new ref (porcelain flag ``*``) and the remote then holds this
attempt's own tag object. The nonce identifies an attempt, but this state machine
does not assume distinct objects. An identical resend is not a new creation:
``=`` (up to date) and rejected updates are both refused.

Trust boundary: this is a cooperative guard among operators who use this runner.
It does not authenticate the responsible person, and anyone with write access can
delete a remote tag unless the owner protects ``run/*`` tags with a server-side
rule. See docs/s3-run-right.md.

Every precondition is checked before the push; nothing after a successful push
is ever retried, because the tag stays on the remote.
"""

from dataclasses import dataclass
import json
from pathlib import Path
import platform
import re
import secrets
import subprocess
import sys

EXPERIMENT_ID = "s3-context-v1"
TAG = f"run/{EXPERIMENT_ID}"
OFFICIAL = f"results/{EXPERIMENT_ID}.json"
AUTHORIZATION = "reproduction/s3_run_authorization.json"
REPOSITORY = "xmeta/logistream"
AUTH_KEYS = {"experiment_id", "repository", "result", "tag", "responsible", "environment"}
ENV_KEYS = {"python", "numpy", "system", "machine"}


class RunRightError(SystemExit):
    """A precondition or the consumption failed; nothing is scored."""


def environment():
    import numpy

    return {"python": f"{platform.python_implementation()} {platform.python_version()}",
            "numpy": numpy.__version__, "system": platform.system(), "machine": platform.machine()}


def load_authorization(root):
    path = Path(root) / AUTHORIZATION
    if not path.is_file() or path.is_symlink():
        raise RunRightError("no committed authorization: the official evaluation stays disabled")
    auth = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(auth, dict) or set(auth) != AUTH_KEYS:
        raise RunRightError("malformed authorization")
    expected = dict(experiment_id=EXPERIMENT_ID, repository=REPOSITORY, result=OFFICIAL, tag=TAG)
    if any(auth[k] != v for k, v in expected.items()):
        raise RunRightError("authorization names another experiment, repository, result or tag")
    if not isinstance(auth["responsible"], str) or not re.fullmatch(r"[A-Za-z0-9-]+", auth["responsible"]):
        raise RunRightError("authorization must name one responsible GitHub login")
    env = auth["environment"]
    if not isinstance(env, dict) or set(env) != ENV_KEYS or not all(isinstance(v, str) and v for v in env.values()):
        raise RunRightError("authorization must fix one execution environment")
    return auth


def github_slug(url):
    """'owner/name' in lower case for a GitHub HTTPS or SSH remote URL, else None."""
    m = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                     r"([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?", url.strip())
    return m.group(1).lower() if m else None


def _nonce():
    return secrets.token_hex(16)


def _git(root, *args, check=True):
    p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise RunRightError(f"git {args[0]} failed: {p.stderr.strip()}")
    return p


@dataclass(frozen=True)
class RunRight:
    experiment_id: str
    commit: str
    tag_object: str
    responsible: str
    environment: dict
    consumed: bool = True


def preflight(out, responsible, root, remote="origin", remote_is_central=None):
    """Check everything that can be checked before consuming. Returns (auth, commit)."""
    root = Path(root).resolve()
    if out != OFFICIAL:
        raise RunRightError(f"the only official output is {OFFICIAL}")
    auth = load_authorization(root)
    if responsible != auth["responsible"]:
        raise RunRightError("the caller is not the responsible person named in the authorization")
    if environment() != auth["environment"]:
        raise RunRightError(f"environment differs from the authorized one: {environment()}")
    fetch = _git(root, "remote", "get-url", "--all", remote).stdout.split()
    push = _git(root, "remote", "get-url", "--push", "--all", remote).stdout.split()
    central = remote_is_central or (lambda u: github_slug(u) == REPOSITORY)
    # get-url expands insteadOf/pushInsteadOf, so rewrites show up here.
    if len(fetch) != 1 or push != fetch or not central(fetch[0]):
        raise RunRightError(f"{remote} must have exactly one fetch and push URL, both {REPOSITORY}")
    _git(root, "fetch", "-q", remote, "refs/heads/main")
    commit = _git(root, "rev-parse", "--verify", "HEAD").stdout.strip()
    if commit != _git(root, "rev-parse", "--verify", "FETCH_HEAD").stdout.strip():
        raise RunRightError("HEAD must equal the fetched main tip (the canonical commit)")
    if _git(root, "status", "--porcelain", "--untracked-files=all").stdout.strip():
        raise RunRightError("working tree must be clean")
    if _git(root, "cat-file", "-e", f"HEAD:{AUTHORIZATION}", check=False).returncode != 0:
        raise RunRightError("authorization must be committed on the canonical commit")
    path = root / OFFICIAL
    if path.exists() or path.is_symlink() or path.parent.is_symlink() or \
            _git(root, "cat-file", "-e", f"HEAD:{OFFICIAL}", check=False).returncode == 0:
        raise RunRightError("official result already exists: do not rerun")
    if _git(root, "ls-remote", "--tags", remote, f"refs/tags/{TAG}").stdout.strip():
        raise RunRightError("run right already consumed on the central remote: do not rerun")
    if _git(root, "rev-parse", "-q", "--verify", f"refs/tags/{TAG}", check=False).returncode == 0:
        raise RunRightError("a local run tag exists: do not rerun")
    return auth, commit


def consume(auth, commit, root, remote="origin", now=None):
    """Push the run tag once. Raises if the remote already has it; never retries."""
    from datetime import datetime, timezone

    root = Path(root).resolve()
    body = dict(experiment_id=EXPERIMENT_ID, canonical_commit=commit, responsible=auth["responsible"],
                environment=auth["environment"], consumed_at=now or datetime.now(timezone.utc).isoformat(),
                attempt=_nonce())
    message = f"S3 official evaluation run right\n\n{json.dumps(body, sort_keys=True, ensure_ascii=False)}\n"
    _git(root, "-c", "tag.gpgSign=false", "tag", "-a", TAG, commit, "-m", message)
    tag_object = _git(root, "rev-parse", f"refs/tags/{TAG}").stdout.strip()
    push = _git(root, "push", "--porcelain", remote, f"refs/tags/{TAG}:refs/tags/{TAG}", check=False)
    if push.returncode != 0 or push_flags(push.stdout) != ["*"]:
        raise RunRightError("central consumption refused (no new ref was created): do not retry\n"
                            + (push.stdout + push.stderr).strip())
    seen = _git(root, "ls-remote", "--tags", remote, f"refs/tags/{TAG}").stdout.split()
    if not seen or seen[0] != tag_object:
        raise RunRightError("central tag does not match this consumption: stop, record the incident")
    return RunRight(EXPERIMENT_ID, commit, tag_object, auth["responsible"], dict(auth["environment"]))


def push_flags(porcelain):
    """Porcelain flags reported for the run tag ref ('*' new, '=' up to date, '!' rejected, ...)."""
    flags = []
    for line in porcelain.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].endswith(f":refs/tags/{TAG}"):
            flags.append(parts[0])
    return flags


def is_consumed(right):
    """Identify the state-machine result in diagnostics, not an official credential."""
    return isinstance(right, RunRight) and right.consumed and right.experiment_id == EXPERIMENT_ID


if __name__ == "__main__":
    json.dump(environment(), sys.stdout, sort_keys=True)
    print()
