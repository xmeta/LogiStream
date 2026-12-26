"""List what a review of one commit must cover, and check a filled-in record.

A complete record shows which items the reviewer says were covered. It does not
show that the review, or the research, is correct.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from reproduction.render_research_map import DOCUMENTS, FINDINGS, build
from reproduction.verify_research_registry import (
    REGISTRY, ROOT, _load_json, blob_sha, fields, require, sha, string)

RECENT = 20
STATES = ("UNCHECKED", "CHECKED", "OUT_OF_SCOPE")
RECORD = "schema_version commit reviewer authors score items"


def git(root, *args):
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8")
    require(done.returncode == 0, "git: " + (done.stderr.strip() or "command failed"))
    return done.stdout.strip()


def current_commit(root):
    require(not git(root, "status", "--porcelain", "--untracked-files=all"),
            "the checkout has uncommitted or untracked files; review a fixed commit in a clean worktree")
    return git(root, "rev-parse", "HEAD")


def items(root):
    """Everything to cover at this checkout, in a fixed order: {id: what}."""
    build(root)  # Refuse to list from inconsistent records.
    registry = _load_json(root / REGISTRY, REGISTRY)
    data = _load_json(root / FINDINGS, FINDINGS)
    documents = _load_json(root / DOCUMENTS, DOCUMENTS)["documents"]
    out = {}

    def add(key, what):
        require(key not in out, f"two review items share the ID {key}")
        out[key] = what

    for row in registry["claims"]:
        add(f"claim:{row['id']}", f"{row['status']}: {row['statement']}")
    for row in data["findings"]:
        k = row["id"]
        add(f"finding:{k}", f"{row['title']} — {row['report']['path']}")
        for c in row["counterexamples"]:
            add(f"counterexample:{k}:{c['id']}", c["text"])
        add(f"rerun:{k}", "python -m unittest " + " ".join(
            t.removesuffix(".py").replace("/", ".") for t in row["tests"]))
    for cap in data["capabilities"]:
        for n, item in enumerate(cap["open"], 1):
            issues = ", ".join(f"#{i}" for i in item["issues"])
            add(f"open:{cap['id']}:{n}", f"{item['question']} ({issues})")
    for path in sorted(documents):
        add(f"document:{path}", blob_sha(root / path))
    # A user's log.showSignature setting would add lines that are not commits.
    log = git(root, "log", "--no-show-signature", "--first-parent", f"-{RECENT}", "--format=%H %s").split("\n")
    require(len(log) == RECENT or git(root, "rev-parse", "--is-shallow-repository") == "false",
            f"shallow clone: fetch at least {RECENT} commits to list recent merges")
    for line in log:
        commit, _, subject = line.partition(" ")
        sha(commit, "commit in git log")
        add(f"commit:{commit}", subject)
    return out


def new_record(root):
    return {"schema_version": 1, "commit": current_commit(root), "reviewer": "", "authors": [], "score": None,
            "items": [{"id": k, "what": what, "state": "UNCHECKED", "note": ""} for k, what in items(root).items()]}


def check(root, record):
    """Return the IDs still unchecked; raise if the record is not usable."""
    fields(record, RECORD, "review")
    require(type(record["schema_version"]) is int and record["schema_version"] == 1, "review: unsupported schema")
    sha(record["commit"], "review commit")
    head = current_commit(root)
    require(record["commit"] == head, f"review is for {record['commit']}, but the checkout is {head}")
    string(record["reviewer"], "reviewer")
    require(type(record["authors"]) is list and bool(record["authors"]), "authors: nonempty list required")
    for name in record["authors"]:
        string(name, "authors")
    names = {name.strip().casefold() for name in record["authors"]}
    require(record["reviewer"].strip().casefold() not in names, "the reviewer must not be an author")
    require(type(record["items"]) is list, "items: list required")
    expected, seen, unchecked = items(root), set(), []
    for row in record["items"]:
        fields(row, "id what state note", "review item")
        k = row["id"]
        require(type(k) is str and k in expected, f"unknown review item: {k}")
        require(k not in seen, f"duplicate review item: {k}")
        seen.add(k)
        require(row["what"] == expected[k], f"{k}: description differs from this commit")
        require(row["state"] in STATES, f"{k}: state must be one of {', '.join(STATES)}")
        if row["state"] == "UNCHECKED":
            unchecked.append(k)
        else:
            string(row["note"], f"{k}: note (what was checked, or why it is out of scope)")
    missing = [k for k in expected if k not in seen]
    require(not missing, f"{len(missing)} review items missing, first: {missing[:3]}")
    require(record["score"] is None or not unchecked,
            f"a score is not allowed while {len(unchecked)} items are unchecked")
    score = record["score"]
    require(score is None or type(score) in (int, float) and 0 <= score <= 100,
            "score: null or a number from 0 to 100 required")
    skipped = sum(row["state"] == "OUT_OF_SCOPE" for row in record["items"])
    require(score is None or not skipped,
            f"an overall score is not allowed while {skipped} items are out of scope")
    return unchecked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--new", metavar="FILE", type=Path, help="write a blank record for the current commit")
    group.add_argument("--check", metavar="FILE", type=Path, help="check a filled-in record")
    args = parser.parse_args()
    try:
        if args.new:
            record = new_record(args.root)
            with args.new.open("x", encoding="utf-8", newline="\n") as f:
                json.dump(record, f, ensure_ascii=False, indent=1)
                f.write("\n")
            print(f"{len(record['items'])} items to cover at {record['commit']}")
            return 0
        record = _load_json(args.check, str(args.check))
        unchecked = check(args.root, record)
    except (ValueError, TypeError, KeyError, OSError) as error:
        print(f"review coverage FAIL: {error}", file=sys.stderr)
        return 1
    if unchecked:
        print(f"PROVISIONAL: {len(unchecked)} of {len(record['items'])} items unchecked, first: "
              + ", ".join(unchecked[:3]))
        return 3  # argparse uses 2 for a wrong command line.
    checked = sum(row["state"] == "CHECKED" for row in record["items"])
    skipped = len(record["items"]) - checked
    print(f"{'LIMITED COVERAGE' if skipped else 'COVERAGE COMPLETE'}: {checked} checked, {skipped} out of scope. "
          "This is not a judgement of scientific validity.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
