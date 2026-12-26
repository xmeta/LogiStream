"""Sensitivity to the order of positive witnesses in the chain probe."""
import json
from random import Random

from reproduction.prefix_budget import MODES, chain, compare, run


def ordered(stages, kind):
    rng = Random(881)
    result = []
    for lo, hi, tip, claims in stages:
        queries = list(claims)
        if kind == "reverse":
            queries.reverse()
        elif kind == "shuffle":
            rng.shuffle(queries)
        result.append((lo, hi, tip, queries))
    return result


if __name__ == "__main__":
    for churn in (False, True):
        history, original = chain(churn)
        for kind in ("ascending", "reverse", "shuffle"):
            stages = ordered(original, kind)
            for budget in (8192, 131072):
                result = compare(history, stages, budget, 881)
                memory = {k: run(history, stages, budget, k, trace=True) for k in MODES}
                print(json.dumps(dict(churn=churn, order=kind, traced=memory, **result)), flush=True)
