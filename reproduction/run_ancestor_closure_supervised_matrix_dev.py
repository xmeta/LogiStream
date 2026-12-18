"""Explicit Linux-only local supervisor regression. Not called by normal CI."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from logistream.core.ledger import GENESIS
from logistream.core import snapshot_txn as native
from reproduction import ancestor_closure_supervised_dev as dev


def put_stub(path, frame, code=0, marker=None):
    # exec leaves a single direct child, not a shell plus a worker.
    source = (
        "import os,sys,time\n"
        "sys.stdin.buffer.read()\n"
        f"sys.stdout.buffer.write(bytes.fromhex({frame.hex()!r}))\n"
        "sys.stdout.buffer.flush()\n"
        "os.close(1)\n"
    )
    if marker is not None:
        source += f"with open({str(marker)!r}, 'w') as out: out.write(str(os.getpid()))\n"
        source += "time.sleep(30)\n"
    source += f"sys.exit({code})\n"
    path.write_text("#!/bin/sh\nexec " + shlex.join(
        [sys.executable, "-I", "-S", "-B", "-c", source]) + "\n", encoding="utf-8")
    path.chmod(0o700)
    return path


def frame(body):
    return b"LS99BODY1B" + len(body).to_bytes(4, "big") + body


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def matrix(binary, scratch, *, hang=False):
    with TemporaryDirectory(dir=scratch) as d:
        root = Path(d).resolve()
        db_root = root / "state"
        db_root.mkdir()
        store = native.SnapshotStore(db_root / "synthetic.db")
        children = []
        real_popen = subprocess.Popen

        def launch(*args, **kwargs):
            child = real_popen(*args, **kwargs)
            children.append(child)
            return child

        try:
            first, second = ("a", "b"), ("b", "c")
            store.append(GENESIS, [native.raw(first), native.admit(first, 1),
                                   native.raw(second), native.admit(second, 3)])
            require(dev.ACTIVE == ((1, *first), (3, *second)), "fixture drift")
            active = {i: ("parent", x, y) for i, x, y in dev.ACTIVE}

            def oracle():
                return native.closure(active, 13), native.closure(active, 14)

            expected = oracle()
            require(expected[0] is None and expected[1], "canonical cap drift")
            valid = frame(native._canon({"operator": native.OPERATOR,
                                          "facts": expected[1]}).encode())
            wrong = frame(native._canon({"operator": native.OPERATOR, "facts": []}).encode())

            def state():
                current, logical = store.current(), tuple(store.db.iterdump())
                files = tuple(sorted((str(p.relative_to(db_root)), sha256(p.read_bytes()).hexdigest())
                                     for p in db_root.rglob("*") if p.is_file()))
                return current, logical, files

            before = state()
            def stable():
                require(state() == before and oracle() == expected, "authority/state changed")

            marker = root / "stdout-closed"
            cases = [
                ("off", 14, False, binary, "OFF", None),
                ("cap13", 13, True, binary, "UNKNOWN", None),
                ("rust", 14, True, binary, "MATCH", 0),
                ("wrong", 14, True, put_stub(root / "wrong", wrong), "MISMATCH", 0),
                ("short", 14, True, put_stub(root / "short", b"BAD"), "MISMATCH", 0),
                ("exit7", 14, True, put_stub(root / "exit7", valid, 7), "UNKNOWN", 7),
            ]
            if hang:
                cases.append(("hung", 14, True, put_stub(root / "hung", valid, marker=marker),
                              "UNKNOWN", -signal.SIGKILL))

            result = {}
            with patch.object(dev.subprocess, "Popen", side_effect=launch):
                for name, cap, enabled, exe, expected_label, rc in cases:
                    count = len(children)
                    got = dev.compare(cap, enabled=enabled, executable=exe)
                    require(got == expected_label, f"{name}: {got!r}")
                    launched = len(children) - count
                    require(launched == int(rc is not None), f"{name}: launches {launched}")
                    if launched:
                        # Read without poll()/wait(); the supervisor must have reaped.
                        require(children[-1].returncode == rc, f"{name}: missing/wrong reap")
                    if name == "hung":
                        require(marker.read_text(encoding="ascii") == str(children[-1].pid),
                                "the same direct PID never marked EOF")
                    stable()
                    result[name] = [got, launched, int(rc) if rc is not None else None]
            print(json.dumps({"python": sys.version.split()[0], "cases": result,
                              "oracle_and_disposable_sqlite": "unchanged"}, sort_keys=True))
        finally:
            try:
                # Independent last-resort cleanup only; cannot make a failed case pass.
                for child in children:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=2)
            finally:
                store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", required=True)
    parser.add_argument("--binary", type=Path, required=True,
                        help="trusted local executable built from the pinned Rust example")
    parser.add_argument("--scratch", type=Path, required=True,
                        help="local directory permitting synthetic writes and execution")
    parser.add_argument("--include-hung", action="store_true")
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or os.name != "posix":
        parser.error("this developer matrix requires Linux POSIX behavior")
    binary = args.binary.resolve(strict=True)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        parser.error("binary must be an executable file")
    matrix(binary, args.scratch.resolve(strict=True), hang=args.include_hung)


if __name__ == "__main__":
    main()
