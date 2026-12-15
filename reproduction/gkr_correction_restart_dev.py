"""#208: two child processes, one #215 history. No timing or admission."""
from copy import deepcopy
from datetime import date
from hashlib import sha256
from itertools import accumulate
import json
from os import getpid
from pathlib import Path
import sys

from logistream.core.gkr import Fact, Retraction, Rule
from reproduction import gkr_comparison_preflight_dev as pre
from reproduction import gkr_correction_attempt_receipt_dev as attempts
from reproduction import gkr_process_restore_dev as restore


def _typed(obj):
    if set(obj) == {"date"}:
        return date.fromisoformat(obj["date"])
    if set(obj) == {"record", "fields"}:
        cls = {"Fact": Fact, "Retraction": Retraction, "Rule": Rule}[obj["record"]]
        return cls(**obj["fields"])
    return obj


def segment(arm, phase, archive, *, trial_id=None):
    commands = deepcopy(tuple(attempts._plan()))
    if attempts._digest([attempts._SCHEMA, commands]) != pre._FIXED_INPUT:
        raise ValueError("fixed restart plan differs")
    # After operation 8 the correction and both A queries are committed.
    owner = pre.fixture.BATCHES[:2]
    digest = attempts._digest(owner)
    if phase == "stop":
        plan = commands[:9]
    elif phase == "resume":
        raw = archive.read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError("retained batches differ")
        groups = json.loads(raw, object_hook=_typed)
        archive_ends = tuple(accumulate(map(len, groups)))
        rows = tuple(row for group in groups for row in group)
        batches = restore._batches(raw, rows, (digest, archive_ends, 5))
        if not attempts._same(tuple(batches), owner):
            raise ValueError("restored batches differ")
        # Only rebuild the two commits. Do not replay prior demand to warm the cache.
        rebuild = tuple(("publish", (batch,)) for batch in batches)
        plan = rebuild + (commands[8], commands[5]) + commands[9:]
    else:
        raise ValueError("unknown segment")

    receipt, replay = attempts._run_commands(arm, plan)
    log = replay.state[1].log
    ends = tuple(row["detail"]["copied"] + row["detail"]["appended"]
                 for row in receipt["committed"] if row["kind"] == "publish")
    if phase == "stop":
        # Write the actual source records grouped by commit, never cells or answers.
        groups = tuple(log[a:b] for a, b in zip((0,) + ends[:-1], ends, strict=True))
        raw = attempts._encode(groups)
        if len(log) != 5 or sha256(raw).hexdigest() != digest:
            raise ValueError("committed batches differ")
        with archive.open("xb") as stream:
            stream.write(raw)
    elif any(a is not b for a, b in zip(log[:5], rows, strict=True)):
        raise ValueError("restored rows must come from the archive")
    if trial_id is None:
        return receipt
    # Correlation for trusted development children, not authenticated provenance.
    return {"trial_id": trial_id, "phase": phase, "pid": getpid(),
            "archive_sha256": sha256(raw).hexdigest(),
            "commit_ends": list(ends if phase == "stop" else archive_ends),
            "receipt": receipt}


if __name__ == "__main__":
    route, stage, path, *trial = sys.argv[1:]
    if len(trial) > 1:
        raise ValueError('expected at most one trial identifier')
    print(json.dumps(segment(route, stage, Path(path), trial_id=trial[0] if trial else None),
                     allow_nan=False))
