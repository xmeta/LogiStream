"""Synthetic contrast: same graph and claims, varying record replacement rate."""
import json

from logistream.experiments.reachability_shortcuts import RowFirst
from reproduction.packed_reverse import MODES, run


def groups(replacements, *, rotate=False, duplicates=0):
    writer = RowFirst()
    for x in range(512):
        writer.update(x, (False, x, 900))
    writer.update(512, (False, 901, 902))
    for j in range(8):
        writer.update(513+j, (False, 902, 1000+j))
    writer.update(521, (False, 2000, 2001))
    for j in range(duplicates):
        writer.update(522+j, (False, 0, 900))
    base = writer.tip
    initial = writer.history.copy()
    batches = []
    for j in range(8):
        start = len(writer.history)
        if j:
            for _ in range(replacements):
                offset = len(writer.history) - len(initial) + 1 if rotate else 0
                writer.update(521, (False, 2000, 2001 + offset))
        claims = []
        for x in range(64*j, 64*j+64):
            q = x, 1000+j
            a = writer.ask(*q)
            if a.path or a.objection is not None:
                raise ValueError("disconnected components")
            claims.append((q, a))
        batches.append((writer.history[start:], writer.tip, claims))
    return initial, base, batches


def compare(replacements):
    args = groups(replacements)
    return dict(replacements=replacements, stats={k: run(k, *args)[1] for k in (*MODES, "recycle")})


if __name__ == "__main__":
    for n in (0, 64, 512, 513):
        print(json.dumps(compare(n)))
