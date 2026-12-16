"""Optional offline audit of registered report blobs in local Git trees."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from reproduction.verify_research_registry import REGISTRY, ROOT, local_file, unique_object


_GIT_TIMEOUT = 5
_SHA = re.compile(r"[0-9a-f]{40}")
_ID = re.compile(r"E-[A-Z0-9-]+")
_PATH = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9._-]*/)*[A-Za-z0-9][A-Za-z0-9._-]*\.md")
_RESULT_PATH = re.compile(r"results/(?:[A-Za-z0-9][A-Za-z0-9._-]*/)*[A-Za-z0-9][A-Za-z0-9._-]*")
_PROMISOR = r"^(extensions\.partialclone|remote\..*\.promisor)$"


class Incomplete(RuntimeError):
    """The local repository cannot answer the audit."""


def _reports(data):
    rows = data.get("experiments") if type(data) is dict else None
    if type(rows) is not list or not rows:
        raise ValueError("missing registered reports")
    seen = set()
    for row in rows:
        if type(row) is not dict:
            raise ValueError("invalid report")
        ident, snapshot, path, blob = (row.get(k) for k in
                                       ("id", "snapshot", "path", "blob_sha"))
        if (type(ident) is not str or _ID.fullmatch(ident) is None or ident in seen
                or type(snapshot) is not str or _SHA.fullmatch(snapshot) is None
                or type(path) is not str or _PATH.fullmatch(path) is None
                or type(blob) is not str or _SHA.fullmatch(blob) is None):
            raise ValueError("invalid or duplicate report identity, snapshot, path or blob")
        seen.add(ident)
        yield ident, snapshot, path, blob


def _results(data):
    for row in data["experiments"]:  # Report registrations have already been validated.
        ident, snapshot = row["id"], row["snapshot"]
        artifacts = row.get("artifacts")
        if type(artifacts) is not list:
            raise ValueError(f"{ident}: invalid registered results")
        seen = set()
        for artifact in artifacts:
            if type(artifact) is not dict:
                raise ValueError(f"{ident}: invalid registered result")
            path, blob = artifact.get("path"), artifact.get("blob_sha")
            if (type(path) is not str or _RESULT_PATH.fullmatch(path) is None or path in seen
                    or type(blob) is not str or _SHA.fullmatch(blob) is None):
                raise ValueError(f"{ident}: invalid or duplicate result path or blob")
            seen.add(path)
            yield ident, snapshot, path, blob


def _git(root, *args):
    # The caller's shell configuration cannot redirect this audit to another
    # object store, enable a transport, replace a commit or install a filter.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_ALLOW_PROTOCOL="", GIT_PROTOCOL_FROM_USER="0",
               GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1",
               GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    try:
        return subprocess.run(
            ["git", "--literal-pathspecs", *args], cwd=root, env=env,
            stdin=subprocess.DEVNULL, capture_output=True, shell=False,
            timeout=_GIT_TIMEOUT, check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise Incomplete(f"local Git {args[0]} timed out") from error
    except OSError as error:
        raise Incomplete(f"local Git {args[0]} unavailable") from error


def _require_local_repo(root):
    location = _git(root, "rev-parse", "--show-toplevel")
    if (location.returncode or not location.stdout
            or Path(os.fsdecode(location.stdout.removesuffix(b"\n"))).resolve() != root):
        raise Incomplete("expected the trusted checkout root")
    # Older Git releases may not honour GIT_NO_LAZY_FETCH. Refuse a promisor
    # configuration before commands that resolve objects, even on newer Git.
    config = _git(root, "config", "--includes", "--null", "--get-regexp", _PROMISOR)
    if config.returncode == 0 and config.stdout:
        raise Incomplete("partial/promisor checkout; use an already available local history")
    if (config.returncode, config.stdout, config.stderr) != (1, b"", b""):
        raise Incomplete("cannot establish ordinary local Git configuration")


def _verify_blob(root, ident, snapshot, path, blob, kind):
    tree = _git(root, "ls-tree", "--full-tree", "-z", snapshot, "--", path)
    if tree.returncode:
        raise Incomplete(f"{ident}: local snapshot tree unavailable")
    if not tree.stdout:
        raise ValueError(f"{ident}: {kind} path absent in snapshot")
    expected = b" blob " + blob.encode("ascii") + b"\t" + path.encode("ascii") + b"\0"
    if tree.stdout not in (b"100644" + expected, b"100755" + expected):
        raise ValueError(f"{ident}: {kind} is not the pinned regular blob in snapshot")
    # ls-tree reports the mode and OID, not whether the object is present.
    # Only query the already matched OID; -t returns metadata, not contents.
    obj = _git(root, "cat-file", "-t", "--", blob)
    if obj.returncode:
        raise Incomplete(f"{ident}: local {kind} blob unavailable")
    if obj.stdout != b"blob\n":
        raise ValueError(f"{ident}: pinned {kind} object is not a blob")


def audit(root, data, *, check_results=False):
    """Check registered reports, optionally results, using Git metadata only."""
    rows = tuple(_reports(data))
    root = root.resolve(strict=True)
    _require_local_repo(root)
    commits = set()
    for ident, snapshot, path, blob in rows:
        if snapshot not in commits:
            commit = _git(root, "rev-parse", "--verify", "--end-of-options",
                          snapshot + "^{commit}")
            if commit.returncode:
                raise Incomplete(f"{ident}: local snapshot commit unavailable")
            if commit.stdout != snapshot.encode("ascii") + b"\n":
                raise ValueError(f"{ident}: snapshot is not the exact commit")
            commits.add(snapshot)
        _verify_blob(root, ident, snapshot, path, blob, "report")
    if check_results:
        # Keep report failure priority, and validate all result registrations
        # before issuing any result Git probes.
        for ident, snapshot, path, blob in tuple(_results(data)):
            _verify_blob(root, f"{ident} [{path}]", snapshot, path, blob, "result")
    return len(rows)


def _load_registry():
    return json.loads(local_file(ROOT, REGISTRY).read_text(encoding="utf-8"),
                      object_pairs_hook=unique_object)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-results", action="store_true",
                        help="also check registered result blobs in the same snapshot trees")
    args = parser.parse_args(argv)
    try:
        data = _load_registry()
        count = audit(ROOT, data, check_results=args.check_results)
    except (Incomplete, OSError) as error:
        print(f"research snapshot audit INCOMPLETE: {error}", file=sys.stderr)
        return 2
    except (ValueError, TypeError, RecursionError) as error:
        print(f"research snapshot audit FAIL: {error}", file=sys.stderr)
        return 1
    message = f"research snapshot audit PASS: {count} registered report blobs"
    if args.check_results:
        results = sum(len(row["artifacts"]) for row in data["experiments"])
        message += f", {results} registered result blobs"
    print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
