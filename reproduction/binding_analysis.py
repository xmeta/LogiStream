"""Paired, conditional interval for the single registered contrast."""
import numpy as np


def decision(rows):
    by_key = {(r["seed"], r["method"], r["novel"]): r for r in rows}
    expected = {(s, m, n) for s in range(11511, 11516)
                for m in ("direct", "position", "scramble", "rule") for n in (False, True)}
    if set(by_key) != expected or len(rows) != len(expected):
        raise ValueError("missing or duplicate trial")
    safe = True
    for r in rows:
        size = 4 if r["novel"] else 12
        groups = r["per_pair"]
        if (len(groups) != 368 or any(type(x) is not int or not 0 <= x <= size for x in groups)
                or sum(groups) != r["correct"] or r["n"] != size * 368
                or r["correct"] + r["wrong"] + r["abstain"] != r["n"]):
            raise ValueError("bad counts")
        safe &= not (r["wrong"] or r["stale"] or r["withdrawn"])
    differences = []
    for seed in range(11511, 11516):
        a, b = [np.array(by_key[seed, m, False]["per_pair"]) for m in ("position", "direct")]
        differences.append((a - b) / 12)
    effects = np.mean(differences, axis=0)
    draws = np.random.default_rng(11521).choice(effects, size=(10000, 368)).mean(axis=1)
    low, high = np.percentile(draws, [2.5, 97.5])
    return dict(delta=float(effects.mean()), interval=[float(low), float(high)],
                status="SUPPORTED" if safe and low > 0.05 else "REFUTED")
