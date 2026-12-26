"""Registered decision for the order-normalization replication."""
import numpy as np

from reproduction.binding_replication_panel import CELLS, SEEDS

THRESHOLD = 0.95
BOOTSTRAP_SEEDS = {"H1": 11621, "H2": 11622, "N": 11623}
# After normalization each withheld form is the same string as this known form.
TARGET_FORM = {"H1": (1, 0), "H2": (2, 3)}


def _validate(rows, groups):
    keys = [(r["cell"], r["method"], r["seed"], r["normalized"], r["novel"]) for r in rows]
    expected = {(c, m, s, z, n) for c in CELLS for m in ("rule", "direct", "position")
                for s in SEEDS for z in (False, True) for n in (False, True)}
    if len(keys) != len(set(keys)) or set(keys) != expected:
        raise ValueError("missing or duplicate trial")
    for r in rows:
        forms = CELLS[r["cell"]]["novel" if r["novel"] else "train"]
        size = 4 * len(forms)
        g = r["per_pair"]
        if (len(g) != groups or any(type(x) is not int or not 0 <= x <= size for x in g)
                or sum(g) != r["correct"] or r["n"] != size * groups
                or r["correct"] + r["wrong"] + r["abstain"] != r["n"]
                or sorted(r["per_form"]) != sorted(map(str, forms))
                or any(len(counts) != groups for counts in r["per_form"].values())
                or [sum(c) for c in zip(*r["per_form"].values())] != g):
            raise ValueError("bad counts")
    return {k: r for k, r in zip(keys, rows)}


def interval(per_pair_by_seed, size, seed):
    effects = np.mean([np.array(g) / size for g in per_pair_by_seed], axis=0)
    draws = np.random.default_rng(seed).choice(effects, size=(10000, len(effects))).mean(axis=1)
    low, high = np.percentile(draws, [2.5, 97.5])
    return float(effects.mean()), [float(low), float(high)]


def decision(rows, groups=368):
    by_key = _validate(rows, groups)
    cells = {}
    for cell in CELLS:
        cell_rows = [r for r in rows if r["cell"] == cell]
        # These zeros follow from the checker (parse must equal the receipt and
        # the version must match); they are a regression check, not evidence.
        safe = not any(r["wrong"] or r["stale"] or r["withdrawn"] for r in cell_rows)
        size = 4 * len(CELLS[cell]["novel"])
        mean, ci = interval([by_key[cell, "position", s, True, True]["per_pair"] for s in SEEDS],
                            size, BOOTSTRAP_SEEDS[cell])
        entry = dict(accuracy=mean, interval=ci, safe=safe)
        if cell == "N":
            entry["unmapped"] = not any(r["applied"] for r in cell_rows if r["novel"])
        else:
            withheld, target = map(str, TARGET_FORM[cell])
            for s in SEEDS:
                for m in ("direct", "position"):
                    if (by_key[cell, m, s, True, True]["per_form"][withheld]
                            != by_key[cell, m, s, True, False]["per_form"][target]):
                        raise ValueError("normalized form differs from its known image")
            entry["status"] = "REPLICATED" if safe and ci[0] > THRESHOLD else "NOT_REPLICATED"
        cells[cell] = entry
    hits = sum(cells[c]["status"] == "REPLICATED" for c in ("H1", "H2"))
    status = {2: "REPLICATED", 1: "PARTIAL", 0: "NOT_REPLICATED"}[hits]
    return dict(cells=cells, status=status,
                scope_control=cells["N"]["safe"] and cells["N"]["unmapped"])
