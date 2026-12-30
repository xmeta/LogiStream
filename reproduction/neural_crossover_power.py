"""#69: how wide the decision-rate interval of docs/neural-crossover-protocol.md is, from dev runs.

    python -m reproduction.neural_crossover_power results/neural-crossover/dev-runs.jsonl \
        --write results/neural-crossover/dev-power.json

The protocol compares the decision rates of two methods on the same queries. With b queries
decided only by the first, c only by the second, and n queries, the lower end of the difference
is the one-sided alpha/4 Clopper-Pearson lower bound of b/n minus the upper bound of c/n, with
alpha = 0.05/40 (Bonferroni over the 40 pairs). Non-inferiority at -1 point needs that lower end
to be at least -0.01. This reads dev runs (``neural_crossover_run``), takes each query's decision
by majority over the rounds as the protocol does, and reports for every pair the bounds at the
dev n and the n that the observed rates of b and c would need. It decides nothing: the dev split
only informs how many problems the frozen protocol uses.

``--write`` keeps the result small enough to commit: the environment of the runs, the pairs, and
per condition and method the decided queries and the time per decided query (the protocol's
summary: the median preparation over the rounds plus each query's median time), with the raw
runs left out.
"""
import argparse
from collections import Counter, defaultdict
import json
import math
import sys

ALPHA = 0.05 / 40
MARGIN = 0.01
GUIDED = ("N-guided", "N-slice")
CONTROLS = ("S-demand", "S-cut")
PAIRS = (  # (role, guided method, the method it is compared with)
    *(("H1", g, c) for g in GUIDED for c in CONTROLS),
    ("H1b", "N-guided", "H-order"), ("H1b", "N-slice", "H-slice"),
    *(("H2", g, "S-rust") for g in GUIDED),
)


def _log_pmf(k, n, p):
    return (math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
            + k * math.log(p) + (n - k) * math.log1p(-p))


def _log_sum(terms):
    top = max(terms)
    return top + math.log(sum(math.exp(t - top) for t in terms))


def _log_cdf(k, n, p):
    """log P(X <= k) for X ~ Binomial(n, p), 0 < p < 1, summing the shorter tail."""
    if k >= n:
        return 0.0
    if k <= n - k:
        return _log_sum([_log_pmf(j, n, p) for j in range(k + 1)])
    tail = _log_sum([_log_pmf(j, n, p) for j in range(k + 1, n + 1)])
    return math.log1p(-math.exp(tail)) if tail < 0 else -math.inf


def upper(k, n, a):
    """One-sided Clopper-Pearson upper bound of k/n at level a (P(X <= k | p) = a)."""
    if not (0 <= k <= n and n > 0 and 0 < a < 1):
        raise ValueError("binomial inputs")
    if k == n:
        return 1.0
    if k == 0:
        return -math.expm1(math.log(a) / n)
    lo, hi = k / n, 1.0
    for _ in range(80):
        p = (lo + hi) / 2
        if _log_cdf(k, n, p) > math.log(a):
            lo = p
        else:
            hi = p
    return hi


def lower(k, n, a):
    return 1.0 - upper(n - k, n, a)


def bounds(b, c, n, alpha=ALPHA):
    """The protocol's interval of the decision-rate difference (first minus second)."""
    a = alpha / 4
    return lower(b, n, a) - upper(c, n, a), upper(b, n, a) - lower(c, n, a)


def needed(pb, pc, alpha=ALPHA, margin=MARGIN, cap=20_000):
    """The smallest n at which counts b = round(pb n), c = round(pc n) give a lower end of at
    least -margin, or None below ``cap`` (e.g. when pc - pb is itself near the margin)."""
    def ok(n):
        return bounds(round(pb * n), round(pc * n), n, alpha)[0] >= -margin
    if not ok(cap):
        return None
    lo, hi = 1, cap
    while lo < hi:  # the lower end grows with n for fixed rates, up to rounding
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if ok(mid) else (mid + 1, hi)
    while not all(ok(m) for m in range(lo, min(lo + 50, cap) + 1)):  # step past rounding dips
        lo += 1
    return lo


def decisions(path):
    """{condition: {method: {index: decided}}} by majority over rounds (decided in 3 of 5)."""
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            out[row["condition"]] = decisions_of(row)
    return out


def times(path):
    """{condition: {method: (decided by majority, ms per decided query)}} as the protocol sums."""
    from statistics import median
    out = defaultdict(dict)
    with open(path, encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            prepare, query = defaultdict(list), defaultdict(lambda: defaultdict(list))
            for run in row["runs"]:
                prepare[run["method"]].append(run["prepare_ns"] or 0)
                for q in run["rows"]:
                    if q.get("kind") == "query":
                        query[run["method"]][q["index"]].append(q["ns"])
            decided = decisions_of(row)
            for m in query:
                total = median(prepare[m]) + sum(median(v) for v in query[m].values())
                d = sum(decided[m].values())
                out[row["condition"]][m] = {"decided": d, "queries": len(query[m]),
                                            "ms_per_decided": total / d / 1e6 if d else None}
    return out


def decisions_of(row):
    votes, rounds = defaultdict(Counter), Counter()
    for run in row["runs"]:
        rounds[run["method"]] += 1
        for q in run["rows"]:
            if q.get("kind") == "query":
                votes[run["method"]][q["index"]] += q["status"] in ("VERIFIED", "NONDERIVED")
    return {m: {i: v >= rounds[m] // 2 + 1 for i, v in c.items()} for m, c in votes.items()}


def estimate(table):
    rows = []
    for condition, methods in table.items():
        for role, g, other in PAIRS:
            if g not in methods or other not in methods:
                continue
            shared = sorted(set(methods[g]) & set(methods[other]))
            n = len(shared)
            if n == 0:
                continue
            b = sum(methods[g][i] and not methods[other][i] for i in shared)
            c = sum(methods[other][i] and not methods[g][i] for i in shared)
            lo, hi = bounds(b, c, n)
            rows.append({"condition": condition, "role": role, "method": g, "against": other,
                         "n": n, "b": b, "c": c, "lower": lo, "upper": hi,
                         "non_inferior": lo >= -MARGIN, "needed_n": needed(b / n, c / n)})
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write")
    a = ap.parse_args(argv)
    rows = estimate(decisions(a.runs))
    if a.write:
        with open(a.runs, encoding="utf-8") as f:
            first = json.loads(f.readline())
        doc = {"environment": first["environment"], "settings": first["settings"],
               "alpha": ALPHA, "margin": MARGIN, "pairs": rows, "times": times(a.runs)}
        with open(a.write, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
            f.write("\n")
    if a.json:
        json.dump(rows, sys.stdout, indent=1)
        print()
        return 0
    for r in rows:
        print(f"{r['condition']:4} {r['role']:4} {r['method']:9} vs {r['against']:9} n={r['n']:4} "
              f"b={r['b']:3} c={r['c']:3} [{100 * r['lower']:+.2f}, {100 * r['upper']:+.2f}] pt  "
              f"needed n={r['needed_n']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
