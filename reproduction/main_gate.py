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
# Accept only patterns whose meaning for main is certain.
COVERING = frozenset({"~ALL", "~DEFAULT_BRANCH", "refs/heads/main"})


def ruleset():
    return json.loads(RULESET_FILE.read_text(encoding="utf-8"))


def _covers_main(conditions):
    names = (conditions or {}).get("ref_name") or {}
    include, exclude = names.get("include"), names.get("exclude", [])
    return isinstance(include, list) and any(p in COVERING for p in include) and exclude == []


def problems(rulesets):
    """Requirements not certainly enforced by the given full ruleset objects (empty = all seen).

    ``rulesets`` are the detailed objects (GET rulesets/{id}). Requirements may be spread over
    several active rulesets; each requirement is satisfied by any one of them, except that every
    ruleset counted must have a visible, empty bypass list.
    """
    seen = {"deletion": False, "non_fast_forward": False, "pull_request": False, "checks": set()}
    missing = []
    for rs in rulesets:
        if rs.get("target") != "branch" or rs.get("enforcement") != "active":
            continue
        if not _covers_main(rs.get("conditions")):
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


class GitHubAPI:
    """Minimal read-only REST client. Returns (status, decoded JSON or None)."""

    def __init__(self, token, repository=REPOSITORY, base="https://api.github.com"):
        self.token, self.repository, self.base = token, repository, base

    def get(self, path):
        req = urllib.request.Request(f"{self.base}/repos/{self.repository}/{path}", headers={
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
        missing = problems(read_rulesets(GitHubAPI(token)))
        for m in missing:
            print("NOT ENFORCED:", m)
        print("main gate: all requirements seen" if not missing else
              f"main gate: {len(missing)} requirement(s) not seen")
        return 1 if missing else 0
    raise SystemExit("usage: python -m reproduction.main_gate print|check")


if __name__ == "__main__":
    sys.exit(main())
