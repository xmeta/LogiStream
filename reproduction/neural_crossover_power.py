"""#69: how wide the decision-rate interval of docs/neural-crossover-protocol.md is, from dev runs.

    python -m reproduction.neural_crossover_power results/neural-crossover/dev-runs.jsonl \
        --write results/neural-crossover/dev-power.json

The protocol compares the decision rates of two methods on the same queries. With b queries
decided only by the first, c only by the second, and n queries, the lower end of the difference
is the one-sided alpha/4 Clopper-Pearson lower bound of b/n minus the upper bound of c/n, with
alpha = 0.05/40 (Bonferroni over the 40 pairs). Non-inferiority at -1 point needs that lower end
to be at least -0.01.

This reads dev runs (``neural_crossover_run``), refuses a file whose rows do not belong together
(``load``), takes each planned query's decision by majority over the rounds as the protocol does
(``condition``), and reports for every pair the bounds at the dev n and ``needed_n``: the n at
which counts in the observed proportions of b and c would first give a lower end of at least
-1 point. That is a threshold on the interval's width given those proportions, not a power: it
is not the n at which the test succeeds with any stated probability. It decides nothing; the dev
split only informs how many problems the frozen protocol uses.

``--write`` keeps a result small enough to commit: the environment and settings of the runs,
the SHA-256 of the run file, the pairs, and per condition and method the decided queries, the
time per decided query and the counts of the protocol's events, with the raw runs left out.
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


QUERY_NS = 100_000_000  # the protocol's per-query limit, charged to a query a run did not reach
DECIDED = ("VERIFIED", "NONDERIVED")
COUNTS = ("false_acceptances", "timeouts", "over_limit", "rejected_evidence", "rejected_unknown",
          "restarts", "restart_failures", "restart_unfinished")


def load(path):
    """The rows of one dev run file, refused unless they belong together: one environment and
    one set of settings throughout, each condition once, each with its indices and every round
    of every method exactly once, each run over all of the condition's queries. Returns
    (rows, sha256 of the file's bytes)."""
    from hashlib import sha256
    from pathlib import Path
    raw = Path(path).read_bytes()
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]
    if not rows:
        raise ValueError("no rows")
    env, setting = rows[0].get("environment"), rows[0].get("settings")
    seen = set()
    for r in rows:
        c = r.get("condition")
        if r.get("environment") != env or r.get("settings") != setting:
            raise ValueError(f"{c}: another environment or other settings than the first row")
        if c in seen:
            raise ValueError(f"{c}: condition written twice")
        seen.add(c)
        indices = r.get("indices")
        if not isinstance(indices, list) or not indices or len(set(indices)) != len(indices):
            raise ValueError(f"{c}: no planned queries")
        want = sorted((n, m) for n in range(setting["rounds"]) for m in setting["methods"])
        if sorted((s.get("round"), s.get("method")) for s in r.get("runs", ())) != want:
            raise ValueError(f"{c}: not every round of every method exactly once")
        for s in r["runs"]:
            got = [q["index"] for q in s["rows"] if q.get("kind") == "query"]
            if s.get("queries") != len(indices) or not set(got) <= set(indices) or len(set(got)) != len(got):
                raise ValueError(f"{c}: a run of {s['method']} over other queries")
    return rows, sha256(raw).hexdigest()


def condition(row):
    """Per method: the protocol's summary of one condition.

    - A method with 2 or more abnormal runs of 5 is missing (the protocol's rule), and is in
      no pair.
    - Otherwise each planned query is decided when 3 of 5 rounds decided it; a query a run did
      not reach is UNKNOWN in that round.
    - The time is the median preparation over the rounds, plus the median restart time
      (S-rust), plus each planned query's median time over the rounds, a query a round did not
      reach counting 100 ms in that round. It is divided by the decided queries.
    - The counts of the protocol's events are summed over the rounds.
    """
    from statistics import median
    indices = row["indices"]
    runs = defaultdict(list)
    for s in row["runs"]:
        runs[s["method"]].append(s)
    out = {}
    for m, rs in runs.items():
        abnormal = sum(s.get("abnormal") is not None for s in rs)
        votes, times = Counter(), defaultdict(list)
        for s in rs:
            done = {q["index"]: q for q in s["rows"] if q.get("kind") == "query"}
            for i in indices:
                q = done.get(i)
                votes[i] += q is not None and q["status"] in DECIDED
                times[i].append(q["ns"] if q is not None else QUERY_NS)
        decided = {i: votes[i] >= len(rs) // 2 + 1 for i in indices}
        total = (median(s["prepare_ns"] or 0 for s in rs) + median(s.get("restart_ns", 0) for s in rs)
                 + sum(median(times[i]) for i in indices))
        d = sum(decided.values())
        out[m] = {"missing": abnormal >= 2, "abnormal_runs": abnormal, "decided": decided,
                  "decided_count": d, "queries": len(indices),
                  "ms_per_decided": total / d / 1e6 if d else None,
                  "unreached": sum(s.get("unreached", 0) for s in rs),
                  **{k: sum(s.get(k) or 0 for s in rs) for k in COUNTS}}
    return out


def estimate(summaries):
    """The pairs of every condition. A pair with a missing method is reported as missing."""
    rows = []
    for cond, methods in summaries.items():
        for role, g, other in PAIRS:
            if g not in methods or other not in methods:
                continue
            base = {"condition": cond, "role": role, "method": g, "against": other}
            if methods[g]["missing"] or methods[other]["missing"]:
                rows.append({**base, "missing": True})
                continue
            dg, do = methods[g]["decided"], methods[other]["decided"]
            n = len(dg)
            b = sum(dg[i] and not do[i] for i in dg)
            c = sum(do[i] and not dg[i] for i in dg)
            lo, hi = bounds(b, c, n)
            rows.append({**base, "missing": False, "n": n, "b": b, "c": c, "lower": lo, "upper": hi,
                         "non_inferior": lo >= -MARGIN, "needed_n": needed(b / n, c / n)})
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write")
    a = ap.parse_args(argv)
    rows, digest = load(a.runs)
    summaries = {r["condition"]: condition(r) for r in rows}
    pairs = estimate(summaries)
    if a.write:
        doc = {"environment": rows[0]["environment"], "settings": rows[0]["settings"],
               "runs_sha256": digest, "alpha": ALPHA, "margin": MARGIN, "pairs": pairs,
               "conditions": {c: {m: {k: v for k, v in s.items() if k != "decided"}
                                  for m, s in ms.items()} for c, ms in summaries.items()}}
        with open(a.write, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
            f.write("\n")
    if a.json:
        json.dump(pairs, sys.stdout, indent=1)
        print()
        return 0
    for r in pairs:
        if r["missing"]:
            print(f"{r['condition']:4} {r['role']:4} {r['method']:9} vs {r['against']:9} missing")
            continue
        print(f"{r['condition']:4} {r['role']:4} {r['method']:9} vs {r['against']:9} n={r['n']:4} "
              f"b={r['b']:3} c={r['c']:3} [{100 * r['lower']:+.2f}, {100 * r['upper']:+.2f}] pt  "
              f"needed n={r['needed_n']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
