"""Check fixed development evidence links without upgrading research status."""
import hashlib
import json
import re
from pathlib import PurePosixPath

PATH = "research/development_evidence.json"
PIN = "2c029c5a4e5723ae3432bf92d81a2eaa36844224c7e4ce0e1bd5c350ed29eaef"
ISSUES = {360: 358, 367: 355, 375: 358, 380: 355, 381: 358, 384: 355, 385: 358,
          389: 358, 393: 358, 396: 355, 407: 358, 408: 355, 411: 358}
WORKFLOWS = {"Reference CI", "Research registry CI", "Rust kernel CI"}
FIELDS = {"pr", "issue", "requires", "control", "negative", "excludes", "record",
          "parent_acceptance", "performance", "reviewed_head", "integrated_commit",
          "files", "test_module", "pr_runs", "aud10"}


def require(ok, message):
    if not ok:
        raise ValueError("development evidence: " + message)


def read_unique(pairs):
    data = {}
    for k, v in pairs:
        require(k not in data, "duplicate JSON key")
        data[k] = v
    return data


def oid(candidate):
    return isinstance(candidate, str) and re.fullmatch(r"[0-9a-f]{40}", candidate)


def validate(data, root=None):
    require(set(data) == {"schema", "rows"} and data["schema"] == 1, "schema")
    rows = data["rows"]
    require(isinstance(rows, list), "rows")
    seen = {}
    for row in rows:
        require(set(row) == FIELDS, "row shape")
        n, i = row["pr"], row["issue"]
        require(type(n) is int and n not in seen and ISSUES.get(n) == i, "unique PR and parent scope")
        require(row["record"] == "LIMITED_SYNTHETIC_DEVELOPMENT", "limited result only")
        require(row["parent_acceptance"] == "NOT_ESTABLISHED", "parent acceptance promotion")
        require(row["performance"] == "NOT_EVALUATED", "performance promotion")
        require(oid(row["reviewed_head"]) and oid(row["integrated_commit"])
                and row["reviewed_head"] != row["integrated_commit"], "evidence version")
        require(all(isinstance(row[k], str) and row[k].strip() for k in ("control","negative"))
                and isinstance(row["excludes"], list) and row["excludes"]
                and all(isinstance(x,str) and x.strip() for x in row["excludes"]), "scope and limits")
        refs = row["requires"]
        require(isinstance(refs,list) and len(set(refs)) == len(refs)
                and all(type(p) is int and p < n and p in ISSUES for p in refs), "dependency scope")
        runs = row["pr_runs"]
        require(set(runs) == WORKFLOWS and len(set(runs.values())) == 3
                and all(type(x) is int and x > 0 for x in runs.values()), "PR workflow locator")
        files = row["files"]
        test = row["test_module"]
        require(isinstance(test,str) and re.fullmatch(r"tests\.test_[a-z0-9_]+", test)
                and test.replace(".", "/") + ".py" in files, "test module not pinned")
        axes = {"theory":"ASSUMPTIONS_ONLY", "numerical":"NO_PERFORMANCE_RECALCULATION",
                "execution_evidence":"REVIEWED_HEAD_RUN_LOCATORS", "reproduction":"NO_EXTERNAL_REPRODUCTION_CLAIM",
                "decision":"NOT_ESTABLISHED", "unverified":"EXPLICIT_LIMITS"}
        require(set(row["aud10"]) == set(axes), "AUD-10 axis set")
        for axis, state in axes.items():
            item = row["aud10"][axis]
            require(set(item) == {"state", "note", "ref"} and item["state"] == state
                    and isinstance(item["note"], str) and item["note"].strip(), "AUD-10 axis state")
            require(item["ref"] == (None if axis == "decision" else test.replace(".", "/") + ".py"),
                    "AUD-10 locator scope")
        for path, sha in files.items():
            require(re.fullmatch(r"(?:tests|docs|reproduction|logistream)/[a-z0-9_./-]+\.(?:md|py)",path)
                    and ".." not in PurePosixPath(path).parts and oid(sha), "safe file and pin")
            if root is not None:
                f = root / path
                require(f.is_file() and f.resolve().is_relative_to(root.resolve()), "missing local source")
                contents = f.read_bytes()
                actual = hashlib.sha1(f"blob {len(contents)}\0".encode() + contents).hexdigest()
                require(actual == sha, "source drift: " + path)
        seen[n] = row
    require(seen.keys() == ISSUES.keys(), "tracker set")


def check(root):
    raw = (root / PATH).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, "unreviewed tracker metadata")
    validate(json.loads(raw, object_pairs_hook=read_unique))
