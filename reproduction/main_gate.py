"""#79: the merge gate for main, as a ruleset to import and a read-back check.

The repository cannot change its own settings. ``reproduction/main_ruleset.json`` is the
ruleset the owner imports (Settings > Rules > Rulesets > New ruleset > Import a ruleset);
``check`` reads the live rulesets back and reports every requirement that is not certainly
enforced. A requirement whose effect cannot be read (for example a bypass list that only an
administrator can see) counts as not enforced: the check never reports protection it did not see.

    python -m reproduction.main_gate print          # the ruleset to import
    GITHUB_TOKEN=... python -m reproduction.main_gate check

``check`` only reads. It does not prove that a forbidden push fails; that is the separate
negative test in docs/main-gate.md, done by the owner.
"""
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

REPOSITORY = "xmeta/LogiStream"
RULESET_FILE = Path(__file__).with_name("main_ruleset.json")
GITHUB_ACTIONS_APP_ID = 15368
# Jobs that run on every pull request to main. Path-filtered jobs (Platform replay matrix,
# Self-retrieval result CI) are not required: a required check that never starts blocks merging.
REQUIRED_CHECKS = ("reference", "research", "kernel", "lean-stage2")
# GitHub matches ref patterns with FNM_PATHNAME, which Python's fnmatch does not emulate.
# Accept only patterns whose meaning for main is certain. "~DEFAULT_BRANCH" covers main only
# while the repository's default branch is main, so it is accepted only after reading that.
COVERING = frozenset({"~ALL", "refs/heads/main"})
# Job keys that can skip a job, rename its check or split it into several checks. A skipped
# required check can count as passed, so a required job must have none of them.
FORBIDDEN_JOB_KEYS = frozenset({"if", "name", "strategy", "needs", "continue-on-error"})


def ruleset():
    return json.loads(RULESET_FILE.read_text(encoding="utf-8"))


def _covers_main(conditions, default_branch):
    names = (conditions or {}).get("ref_name") or {}
    include, exclude = names.get("include"), names.get("exclude", [])
    covering = COVERING | ({"~DEFAULT_BRANCH"} if default_branch == "main" else set())
    return isinstance(include, list) and any(p in covering for p in include) and exclude == []


def problems(rulesets, default_branch):
    """Requirements not certainly enforced by the given full ruleset objects (empty = all seen).

    ``default_branch`` is the repository's default branch as read from its metadata.

    ``rulesets`` are the detailed objects (GET rulesets/{id}). Requirements may be spread over
    several active rulesets; each requirement is satisfied by any one of them, except that every
    ruleset counted must have a visible, empty bypass list.
    """
    seen = {"deletion": False, "non_fast_forward": False, "pull_request": False, "checks": set()}
    missing = []
    for rs in rulesets:
        if rs.get("target") != "branch" or rs.get("enforcement") != "active":
            continue
        if not _covers_main(rs.get("conditions"), default_branch):
            continue
        if "bypass_actors" not in rs:
            missing.append(f"ruleset {rs.get('id')}: bypass list not visible (use an admin read token)")
            continue
        if rs["bypass_actors"] != []:
            missing.append(f"ruleset {rs.get('id')}: allows bypass")
            continue
        for rule in rs.get("rules", []):
            kind, p = rule.get("type"), rule.get("parameters") or {}
            if kind in ("deletion", "non_fast_forward"):
                seen[kind] = True
            elif kind == "pull_request":
                if (p.get("required_approving_review_count", 0) >= 1
                        and p.get("dismiss_stale_reviews_on_push") is True
                        and p.get("require_last_push_approval") is True):
                    seen["pull_request"] = True
            elif kind == "required_status_checks":
                for c in p.get("required_status_checks", []):
                    if c.get("integration_id") == GITHUB_ACTIONS_APP_ID:
                        seen["checks"].add(c.get("context"))
    if not seen["deletion"]:
        missing.append("deleting main is not forbidden")
    if not seen["non_fast_forward"]:
        missing.append("force-pushing main is not forbidden")
    if not seen["pull_request"]:
        missing.append("no pull request rule with 1 approval, stale-approval dismissal "
                       "and approval of the last push by someone else")
    for name in REQUIRED_CHECKS:
        if name not in seen["checks"]:
            missing.append(f"check '{name}' from GitHub Actions is not required")
    return missing


def check_run_problems(runs):
    """Required checks that did not succeed, from GitHub Actions, among ``runs`` (check-runs of one commit)."""
    missing = []
    for name in REQUIRED_CHECKS:
        ok = [r for r in runs if r.get("name") == name
              and (r.get("app") or {}).get("id") == GITHUB_ACTIONS_APP_ID]
        if not ok:
            missing.append(f"check '{name}' from GitHub Actions did not run on this commit")
        elif not all(r.get("status") == "completed" and r.get("conclusion") == "success" for r in ok):
            missing.append(f"check '{name}' did not succeed on this commit")
    return missing


def parse_mapping(text):
    """Block mappings of a workflow file as nested dicts; inline values stay strings.

    A small parser for the plain YAML the workflows here use (block mappings, flow lists,
    anchors, block lists). Block-list items are skipped, so a key holding a list maps to {}.
    It does not resolve aliases and rejects tabs.
    """
    root = {}
    stack = [(-1, root)]
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    for ln in lines:
        if "\t" in ln[:len(ln) - len(ln.lstrip())]:
            raise ValueError("tab indentation")
        indent, body = len(ln) - len(ln.lstrip()), ln.strip()
        while stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1]
        if body.startswith("- ") or body == "-":
            stack.append((indent, None))  # children of a list item are not mappings we read
            continue
        if parent is None:
            continue
        key, sep, value = body.partition(":")
        if not sep:
            continue
        key, value = key.strip().strip("'\""), value.split(" #")[0].strip()
        if value and not value.startswith("&"):
            parent[key] = value
        else:
            child = {}
            parent[key] = child
            stack.append((indent, child))
    return root


def workflow_problems(text, job):
    """Why ``job`` in this workflow text might not run, or not report as ``job``, on every PR to main."""
    wf = parse_mapping(text)
    out = []
    on = wf.get("on", wf.get("true"))
    pr = on.get("pull_request") if isinstance(on, dict) else None
    if not isinstance(pr, dict):
        out.append("no pull_request trigger with a branch filter")
    else:
        extra = set(pr) - {"branches"}
        if extra:
            out.append(f"pull_request filtered by {sorted(extra)}")
        branches = pr.get("branches", "")
        if branches.replace(" ", "") not in ("[main]", "['main']", '["main"]'):
            out.append(f"pull_request branches {branches!r} is not exactly main")
    jobs = wf.get("jobs")
    spec = jobs.get(job) if isinstance(jobs, dict) else None
    if not isinstance(spec, dict):
        out.append(f"no job '{job}'")
    else:
        keys = FORBIDDEN_JOB_KEYS & set(spec)
        if keys:
            out.append(f"job '{job}' has {sorted(keys)}")
    return out


class GitHubAPI:
    """Minimal read-only REST client. Returns (status, decoded JSON or None)."""

    def __init__(self, token, repository=REPOSITORY, base="https://api.github.com"):
        self.token, self.repository, self.base = token, repository, base

    def get(self, path):
        url = f"{self.base}/repos/{self.repository}" + (f"/{path}" if path else "")
        req = urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
            "Authorization": f"Bearer {self.token}", "User-Agent": "logistream-main-gate"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, None


def read_rulesets(api):
    status, listed = api.get("rulesets?includes_parents=true&targets=branch&per_page=100")
    if status != 200 or not isinstance(listed, list):
        raise SystemExit(f"branch rulesets could not be read ({status})")
    out = []
    for item in listed:
        status, rs = api.get(f"rulesets/{item.get('id')}")
        if status != 200 or not isinstance(rs, dict):
            raise SystemExit(f"ruleset {item.get('id')} could not be read ({status})")
        out.append(rs)
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ["print"]:
        print(json.dumps(ruleset(), ensure_ascii=False, indent=2))
        return 0
    if argv == ["check"]:
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            raise SystemExit("set GITHUB_TOKEN to a token that can read the repository's rulesets")
        api = GitHubAPI(token)
        status, repo = api.get("")
        if status != 200 or not isinstance(repo, dict):
            raise SystemExit(f"repository metadata could not be read ({status})")
        default = repo.get("default_branch")
        missing = problems(read_rulesets(api), default)
        if default != "main":
            missing.append(f"default branch is {default!r}, not main")
        status, runs = api.get("commits/heads/main/check-runs?per_page=100")
        if status != 200 or not isinstance(runs, dict):
            raise SystemExit(f"check runs of main could not be read ({status})")
        missing += check_run_problems(runs.get("check_runs", []))
        for m in missing:
            print("NOT ENFORCED:", m)
        print("main gate: all requirements seen" if not missing else
              f"main gate: {len(missing)} requirement(s) not seen")
        return 1 if missing else 0
    raise SystemExit("usage: python -m reproduction.main_gate print|check")


if __name__ == "__main__":
    sys.exit(main())
