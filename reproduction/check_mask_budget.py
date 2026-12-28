"""Recheck the saved counts without matching machine-dependent timings."""
import json
from pathlib import Path

from reproduction import folding_masks as fold
from reproduction import two_hop_gate as hop


def check(module, path, modes, replay):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    keys = {(r["graph"], r["kind"]): r for r in rows}
    if len(keys) != 8 or len(rows) != 8:
        raise ValueError("expected eight distinct workloads")
    questions = 0
    for graph, loader in (("ENVO", fold.load), ("PATO", fold.pato)):
        for kind, initial, base, groups in fold.workloads(*list(loader())[-2:], seed=module.SEED):
            r = keys[graph, kind]
            count = sum(len(qs) for _, _, qs in groups)
            positive = sum(bool(a.path) for _, _, qs in groups for _, a in qs)
            if (r["budget"], r["seed"], r["questions"], r["positive"]) != (
                    fold.BUDGET, module.SEED, count, positive):
                raise ValueError("input mismatch")
            questions += count
            for mode in modes:
                if replay(initial, base, groups, mode)[1] != r["stats"][mode]:
                    raise ValueError((graph, kind, mode, "different counts or retained size"))
    print(path.name, questions, "questions per policy, counts agree")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "results"
    check(fold, root / "folding-masks-dev.jsonl", fold.POLICIES, fold.run)
    check(hop, root / "two-hop-gate-dev.jsonl", hop.MODES, hop.measure)
