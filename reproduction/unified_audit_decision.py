"""Apply the rules fixed in docs/unified-audit-protocol.md to raw rows."""
import json
from pathlib import Path
from statistics import median
import sys

from reproduction.unified_audit import (BUDGETS, CONFIGS, CONFIRM_SEEDS, FULL, GENESIS_REPEATS,
                                        KINDS, REPEATS)
from reproduction.unseen_ontologies import SOURCES

SINGLES = ("P", "V", "VR", "F", "X")
# component -> (alone, its reference, full configuration without it)
COMPONENTS = {"P": ("P", "0", "VRFX"), "V": ("V", "0", "PFX"), "R": ("VR", "V", "PVFX"),
              "F": ("F", "0", "PVRX"), "X": ("X", "0", "PVRF")}
GAIN, LOSS = 0.95, 1.05
AA = 0.02


def expected(name):
    return REPEATS if CONFIGS[name].incremental else len(GENESIS_REPEATS)


def failures(cell):
    """Count of disagreements and wrong acceptances. Zero is required."""
    c = cell["check"]
    if not c["questions"] or not c["forged"]:
        raise ValueError("empty check")
    return (c["wrong"] + c["rejected_valid"] + c["accepted_forged"] + c["errors"]
            + (not cell["ok"]))


def cost(cell, warm):
    return median(sum(t[2:] if warm else t) for t in cell["times_ns"])


def label(ratio):
    return "gain" if ratio <= GAIN else "loss" if ratio >= LOSS else "neutral"


def decide(rows):
    wanted = {(g, k, s, b) for g in SOURCES for k in KINDS for s in CONFIRM_SEEDS for b in BUDGETS}
    table = {(r["graph"], r["kind"], r["seed"], r["budget"]): r for r in rows}
    if len(rows) != len(table) or set(table) != wanted:
        raise ValueError("incomplete or duplicate cells")
    if len({json.dumps(r["environment"], sort_keys=True) for r in rows}) != 1:
        raise ValueError("mixed runs")
    environment = rows[0]["environment"]
    if not environment["confirm"] or environment["dirty"]:
        raise ValueError("not a confirmatory run")
    bad = dict.fromkeys(CONFIGS, 0)
    for r in rows:
        if set(r["configs"]) != set(CONFIGS):
            raise ValueError("missing configuration")
        for name, cell in r["configs"].items():
            if len(cell["times_ns"]) != expected(name):
                raise ValueError("missing repeats")
            bad[name] += failures(cell)
    excluded = sorted(n for n, k in bad.items() if k)
    result = dict(environment=environment, failures={n: bad[n] for n in excluded})
    needed = {FULL, FULL + "/again", *SINGLES}
    if needed & set(excluded):
        return dict(result, status="INVALID")
    for metric, warm in (("total", False), ("after_first", True)):
        result[metric] = summarize(table, set(CONFIGS) - set(excluded), warm)
    return dict(result, status=result["total"]["status"])


def summarize(table, usable, warm):
    costs = {key: {n: cost(r["configs"][n], warm) for n in usable} for key, r in table.items()}

    def by_graph(function):
        return {g: median(function(c) for key, c in costs.items() if key[0] == g)
                for g in SOURCES}

    full = by_graph(lambda c: c[FULL] / min(c[n] for n in SINGLES))
    control = by_graph(lambda c: c[FULL + "/again"] / c[FULL])
    wins = sum(x <= GAIN for x in full.values())
    if any(abs(x - 1) > AA for x in control.values()):
        status = "UNRESOLVED"  # The clock cannot resolve the margin.
    elif wins == len(full):
        status = "SUPPORTED"
    else:
        status = "UNRESOLVED" if wins else "REFUTED"
    cells = {"/".join(map(str, key)): dict(
        ratio=c[FULL] / min(c[n] for n in SINGLES), best=min(SINGLES, key=c.get))
        for key, c in costs.items()}
    components = {}
    for name, (alone, reference, without) in COMPONENTS.items():
        if not {alone, reference, without} <= usable:
            components[name] = None
            continue
        a = by_graph(lambda c: c[alone] / c[reference])
        b = by_graph(lambda c: c[FULL] / c[without])
        components[name] = {g: dict(alone=a[g], in_full=b[g], alone_label=label(a[g]),
                                    in_full_label=label(b[g]),
                                    cancelled=a[g] <= GAIN < b[g]) for g in SOURCES}
    return dict(status=status, full_over_best_single=full, control=control,
                regressions=sorted(k for k, v in cells.items() if v["ratio"] >= LOSS),
                components=components, cells=cells,
                over_full={n: by_graph(lambda c, n=n: c[n] / c[FULL]) for n in sorted(usable)})


if __name__ == "__main__":
    data = [json.loads(line) for name in sys.argv[1:]
            for line in Path(name).read_text(encoding="utf8").splitlines()]
    print(json.dumps(decide(data), indent=1, sort_keys=True))
