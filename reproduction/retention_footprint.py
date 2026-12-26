"""Untimed proof payload census at the end of each queried version."""
import json

from reproduction.retention_control import FACTORIES, KINDS, load, pato, stage_inputs


def census(factory, history, stages):
    audit = factory()
    ref = audit._reference
    base = bytes(32)
    rows, references = [], []
    for lo, hi, tip, claims in stages:
        if not audit.advance(base, history[lo:hi], tip) or not audit.verify(tip, claims):
            raise ValueError("candidate mismatch")
        caches = [ref.trees] + [table for table, _ in ref._past]
        count = sum(len(table) for table in caches)
        if count != ref._size or count > ref.LIMIT:
            raise ValueError("cache accounting mismatch")
        rows.append(count)
        references.append(sum(len(path) for table in caches
                              for paths in table.values() for path in paths.values()))
        base = tip
    return dict(row_sum=sum(rows), row_peak=max(rows), reference_sum=sum(references),
                reference_peak=max(references))


if __name__ == "__main__":
    for name, loader in (("envo", load), ("pato", pato)):
        before, after = list(loader())[-2:]
        for kind in KINDS:
            history, stages = stage_inputs(before, after, 841, kind)
            result = {k: census(FACTORIES[k], history, stages) for k in ("auto", "three")}
            print(json.dumps(dict(graph=name, kind=kind, seed=841, **result)), flush=True)
