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


def audit(root, data):
    """Check report paths and object types without requesting blob contents."""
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
        tree = _git(root, "ls-tree", "--full-tree", "-z", snapshot, "--", path)
        if tree.returncode:
            raise Incomplete(f"{ident}: local snapshot tree unavailable")
        if not tree.stdout:
            raise ValueError(f"{ident}: report path absent in snapshot")
        expected = b" blob " + blob.encode("ascii") + b"\t" + path.encode("ascii") + b"\0"
        if tree.stdout not in (b"100644" + expected, b"100755" + expected):
            raise ValueError(f"{ident}: report is not the pinned regular blob in snapshot")
        # ls-tree reports the mode and OID, not whether the object is present.
        # Only query the already matched OID; -t returns metadata, not contents.
        obj = _git(root, "cat-file", "-t", "--", blob)
        if obj.returncode:
            raise Incomplete(f"{ident}: local report blob unavailable")
        if obj.stdout != b"blob\n":
            raise ValueError(f"{ident}: pinned report object is not a blob")
    return len(rows)


def _load_registry():
    return json.loads(local_file(ROOT, REGISTRY).read_text(encoding="utf-8"),
                      object_pairs_hook=unique_object)


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    try:
        count = audit(ROOT, _load_registry())
    except (Incomplete, OSError) as error:
        print(f"research snapshot audit INCOMPLETE: {error}", file=sys.stderr)
        return 2
    except (ValueError, TypeError, RecursionError) as error:
        print(f"research snapshot audit FAIL: {error}", file=sys.stderr)
        return 1
    print(f"research snapshot audit PASS: {count} registered report blobs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
