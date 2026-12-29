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
import hashlib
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
# A step condition that can only make the step run more often, never skip it.
ALLOWED_STEP_IFS = frozenset({"always()"})
# What each required check runs is pinned: changing its job changes the pinned digest, so the
# change is visible in review and needs this file updated in the same pull request.
JOBS_FILE = Path(__file__).with_name("main_gate_jobs.json")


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


class UnsupportedYAML(ValueError):
    """The workflow uses YAML this reader does not resolve; the check fails closed."""


BLOCK_SCALARS = ("|", ">", "|-", ">-", "|+", ">+")


def _value(raw):
    """An inline scalar or flow list; anything whose meaning needs resolving is refused."""
    v = raw.split(" #")[0].strip()
    if v == "{}":
        return {}
    if v[:1] in ("&", "*", "!", "{", "?", "@", "`") or v.startswith("<<"):
        raise UnsupportedYAML(f"unsupported value {v!r}")
    if v.startswith("["):
        if not v.endswith("]") or "[" in v[1:] or "{" in v:
            raise UnsupportedYAML(f"unsupported flow list {v!r}")
        return [s.strip().strip("'\"") for s in v[1:-1].split(",") if s.strip()]
    return v.strip("'\"") if v[:1] in ("'", '"') else v


def parse_mapping(text):
    """A workflow file as nested dicts and lists of the plain YAML used here, failing closed.

    Supports block mappings, block lists, flow lists of scalars, ``{}`` and block scalars (``run: |``,
    kept with their lines so that a changed script changes the job's digest; comment-only and
    blank lines inside one are dropped).
    Anchors, aliases, merge keys (``<<``), tags, flow mappings, complex keys, several documents
    and tabs raise ``UnsupportedYAML``: their meaning would have to be resolved to be checked.
    """
    lines = []
    for ln in text.splitlines():
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        indent = len(ln) - len(ln.lstrip(" "))
        if ln[indent:indent + 1] == "\t":
            raise UnsupportedYAML("tab indentation")
        if ln.strip() in ("---", "...") or ln.startswith("%"):
            raise UnsupportedYAML("document markers or directives")
        lines.append((indent, ln.strip()))

    def block(i, indent):
        """Parse the node whose lines start at lines[i] with exactly ``indent``."""
        if lines[i][1].startswith("- ") or lines[i][1] == "-":
            out = []
            while i < len(lines) and lines[i][0] == indent and (
                    lines[i][1].startswith("- ") or lines[i][1] == "-"):
                rest = lines[i][1][1:].lstrip()
                if not rest:
                    i += 1
                    if i < len(lines) and lines[i][0] > indent:
                        node, i = block(i, lines[i][0])
                    else:
                        node = None
                    out.append(node)
                    continue
                inner = indent + (len(lines[i][1]) - len(rest))
                lines[i] = (inner, rest)  # the item's first line, as if it stood alone
                node, i = item(i, inner)
                out.append(node)
            return out, i
        node = {}
        while i < len(lines) and lines[i][0] == indent:
            if lines[i][1].startswith("- "):
                raise UnsupportedYAML("list item inside a mapping")
            key, value, i = entry(i, indent)
            if key in node:
                raise UnsupportedYAML(f"duplicate key {key!r}")
            node[key] = value
        return node, i

    def item(i, indent):
        if ":" in lines[i][1] and not lines[i][1].startswith(("'", '"', "[")):
            return block(i, indent)
        value = _value(lines[i][1])
        return value, i + 1

    def entry(i, indent):
        text_ = lines[i][1]
        key, sep, raw = text_.partition(":")
        if not sep or (raw and not raw.startswith(" ")):
            raise UnsupportedYAML(f"not a mapping entry {text_!r}")
        key = key.strip()
        if key.startswith(("<<", "?", "&", "*", "!", "{", "[")):
            raise UnsupportedYAML(f"unsupported key {key!r}")
        key = key.strip("'\"")
        raw = raw.strip()
        i += 1
        if raw.split(" #")[0].strip() in BLOCK_SCALARS:
            body = []
            while i < len(lines) and lines[i][0] > indent:
                body.append(" " * (lines[i][0] - indent) + lines[i][1])
                i += 1
            return key, {"<block scalar>": raw.split(" #")[0].strip(), "lines": body}, i
        if raw and not raw.startswith("#"):
            value = _value(raw)
            if i < len(lines) and lines[i][0] > indent:
                raise UnsupportedYAML(f"multi-line plain scalar at {key!r}")
            return key, value, i
        if i < len(lines) and lines[i][0] > indent:
            node, i = block(i, lines[i][0])
            if i < len(lines) and lines[i][0] > indent:
                raise UnsupportedYAML(f"inconsistent indentation under {key!r}")
            return key, node, i
        if i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("- "):
            node, i = block(i, indent)  # a block list at the same indent as its key
            return key, node, i
        return key, None, i

    if not lines:
        return {}
    root, i = block(0, lines[0][0])
    if i != len(lines) or not isinstance(root, dict):
        raise UnsupportedYAML("unparsed lines")
    return root


def job_digest(wf, job):
    """Stable digest of a job's definition and its workflow's shared settings (env, defaults,
    permissions, triggers...), to pin what a required check actually runs."""
    pinned = {"workflow": {k: v for k, v in wf.items() if k not in ("jobs", "name")},
              "job": wf["jobs"][job]}
    data = json.dumps(pinned, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def workflow_problems(text, job):
    """Why ``job`` in this workflow text might not run, or not report as ``job``, on every PR to main."""
    try:
        wf = parse_mapping(text)
    except UnsupportedYAML as e:
        return [f"workflow not checked, unsupported YAML: {e}"]
    out = []
    on = wf.get("on")
    pr = on.get("pull_request") if isinstance(on, dict) else None
    if not isinstance(pr, dict):
        out.append("no pull_request trigger with a branch filter")
    else:
        extra = set(pr) - {"branches"}
        if extra:
            out.append(f"pull_request filtered by {sorted(extra)}")
        if pr.get("branches") != ["main"]:
            out.append(f"pull_request branches {pr.get('branches')!r} is not exactly [main]")
    jobs = wf.get("jobs")
    spec = jobs.get(job) if isinstance(jobs, dict) else None
    if not isinstance(spec, dict):
        out.append(f"no job '{job}'")
        return out
    keys = FORBIDDEN_JOB_KEYS & set(spec)
    if keys:
        out.append(f"job '{job}' has {sorted(keys)}")
    steps = spec.get("steps")
    if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps):
        out.append(f"job '{job}' has no list of steps")
        return out
    for n, s in enumerate(steps):
        if "continue-on-error" in s:
            out.append(f"job '{job}' step {n} has continue-on-error")
        if "if" in s and s["if"] not in ALLOWED_STEP_IFS:
            out.append(f"job '{job}' step {n} has if: {s['if']!r}")
    return out


def pinned_problems(root):
    """Required jobs whose workflow problems or steps differ from ``main_gate_jobs.json``."""
    pins = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
    out = []
    if sorted(pins) != sorted(REQUIRED_CHECKS):
        out.append(f"pinned jobs {sorted(pins)} differ from the required checks")
    for job, pin in sorted(pins.items()):
        text = (Path(root) / pin["workflow"]).read_text(encoding="utf-8")
        found = workflow_problems(text, job)
        if found:
            out += [f"{pin['workflow']}: {p}" for p in found]
            continue
        digest = job_digest(parse_mapping(text), job)
        if digest != pin["sha256"]:
            out.append(f"{pin['workflow']}: definition of '{job}' changed (sha256 {digest}); "
                       "review what the check now runs and update main_gate_jobs.json")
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
