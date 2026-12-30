"""#69 step 3b: coverage and power of the protocol's intervals on simulated data made from dev.

The protocol (docs/neural-crossover-protocol.md, 「確認」) asks, before the freeze, for the
coverage and the power of its two intervals on simulated data built from the development
runs, at the boundary cases: no discordant query, every query decided, and near the
thresholds. A method whose coverage falls below its nominal level is not used.

* The ratio interval (``neural_crossover_decide.ratio_interval``): a population is one pair of
  dev's summaries (the guided method's and the control's per-query times, decided flags and
  fixed cost on one condition). A simulated study draws the test's number of queries from it
  with replacement and makes the protocol's interval from that sample, with the same bootstrap
  code the decision uses. The true ratio is the population's, at the test's number of
  queries: ((F_g + n E t_g) / (n E d_g)) / ((F_c + n E t_c) / (n E d_c)). The guided
  method's times and fixed cost are scaled to set it at the thresholds (0.8, 1.0) and beside
  them (0.6, 1.25). Each side's miss is counted apart, since only one side decides a verdict
  at each threshold.
* The difference interval (``neural_crossover_power.bounds``): (b, c) drawn as a multinomial
  of the test's size for given rates; covered when the interval holds pb - pc.

Two levels. At the protocol's own alpha and number of draws, a handful of simulated studies
per case can only catch a gross failure (the nominal miss rate per side is 0.06 %), so the
coverage is also checked at alpha = 0.05 with fewer draws, where a shortfall would show. The
report gives every count and a one-sided 95 % Clopper-Pearson upper bound of each miss rate.

This reads dev only, builds no task and writes nothing unless asked (--write).
"""

import argparse
import json
import math
import sys

from reproduction import neural_crossover_decide as D
from reproduction import neural_crossover_power as P
from reproduction import neural_crossover_tasks as nc

N = nc.PER_CONDITION["test"]
RATIOS = (0.6, 0.8, 1.0, 1.25)
LEVELS = {  # name: (alpha, bootstrap draws, simulated studies per case)
    "protocol": (D.ALPHA, D.REPS, 100),
    "check": (0.05, 20_000, 1000),
}
# the difference interval: (pb, pc) rates; the protocol's margin is 1 point
RATES = ((0.0, 0.0), (0.02, 0.03), (0.0, 0.01), (0.05, 0.05), (0.10, 0.02))
DIFF_SIMS = 20_000


def pairs(rows):
    """The 40 H1 populations (condition, guided, control) from checked dev rows."""
    out = []
    for r in rows:
        s = D.summarize(r)
        for g in D.GUIDED:
            for c in D.CONTROLS:
                out.append({"condition": r["condition"], "method": g, "against": c,
                            g: s[g], c: s[c]})
    return out


def spread(p):
    """Relative standard error of the ratio estimate at the test's size (delta method), used
    only to pick the populations with the widest and the narrowest intervals."""
    import numpy as np
    g, c = p["method"], p["against"]
    tg, tc = (np.asarray(p[m]["times"], dtype=float) for m in (g, c))
    z = tg / tg.mean() - tc / tc.mean()
    return float(z.std(ddof=1) / math.sqrt(N))


def true_ratio(p, scale=1.0, n=N):
    import numpy as np
    g, c = p["method"], p["against"]

    def per(m, s):
        t = np.asarray(p[m]["times"], dtype=float)
        d = np.asarray(p[m]["decided"], dtype=float)
        return (s * p[m]["fixed_ns"] + n * s * t.mean()) / (n * d.mean())
    return float(per(g, scale) / per(c, 1.0))


def simulate(p, target, alpha, reps, sims, rng, n=N):
    """``sims`` studies of ``n`` queries from population ``p`` with the guided method scaled
    so that the true ratio is ``target``. Counts of each side's miss and of each verdict side."""
    import numpy as np
    g, c = p["method"], p["against"]
    scale = target / true_ratio(p, n=n)
    tg = np.asarray(p[g]["times"], dtype=float) * scale
    tc = np.asarray(p[c]["times"], dtype=float)
    dg = np.asarray(p[g]["decided"], dtype=bool)
    dc = np.asarray(p[c]["decided"], dtype=bool)
    fg, fc = p[g]["fixed_ns"] * scale, p[c]["fixed_ns"]
    out = {"target": target, "true": true_ratio(p, scale, n), "scale": scale, "sims": sims,
           "alpha": alpha, "reps": reps, "low_miss": 0, "high_miss": 0,
           "below_superior": 0, "above_inferior": 0, "infinite_draws": 0}
    m = len(tg)
    for _ in range(sims):
        i = rng.integers(0, m, size=n)
        sample = {g: {"times": tg[i], "decided": dg[i], "fixed_ns": fg},
                  c: {"times": tc[i], "decided": dc[i], "fixed_ns": fc}}
        tot, dec = D.bootstrap(sample, reps, rng)
        out["infinite_draws"] += int((dec[g] == 0).sum())
        lo, hi = D.ratio_interval(tot, dec, g, c, alpha)
        out["low_miss"] += lo > out["true"]
        out["high_miss"] += hi < out["true"]
        out["below_superior"] += hi < D.SUPERIOR_RATIO
        out["above_inferior"] += lo > D.INFERIOR_RATIO
    for k in ("low_miss", "high_miss"):
        out[k + "_upper95"] = P.upper(out[k], sims, 0.05)
    out["nominal_per_side"] = alpha / 2
    return out


def few_decided(p, share):
    """``p`` with the guided method deciding only the first ``share`` of the population (at
    least one query), the rest undecided at the same times: draws with no decision occur."""
    g = p["method"]
    k = max(1, round(share * len(p[g]["decided"])))
    q = dict(p)
    q[g] = {**p[g], "decided": [j < k for j in range(len(p[g]["decided"]))]}
    return q


def difference(rates, alpha, sims, rng, n=N):
    """Coverage of pb - pc by the protocol's difference interval, and how often the interval
    clears each side of the margin."""
    pb, pc = rates
    counts = rng.multinomial(n, [pb, pc, 1 - pb - pc], size=sims)
    cache, miss_low, miss_high, keeps, fails = {}, 0, 0, 0, 0
    for b, c, _ in counts:
        key = (int(b), int(c))
        if key not in cache:
            cache[key] = P.bounds(*key, n, alpha)
        lo, hi = cache[key]
        miss_low += lo > pb - pc
        miss_high += hi < pb - pc
        keeps += lo >= -D.MARGIN
        fails += hi < -D.MARGIN
    return {"pb": pb, "pc": pc, "sims": sims, "low_miss": miss_low, "high_miss": miss_high,
            "low_miss_upper95": P.upper(miss_low, sims, 0.05),
            "high_miss_upper95": P.upper(miss_high, sims, 0.05),
            "lower_at_least_minus_margin": keeps, "upper_below_minus_margin": fails,
            "nominal_per_side_at_most": alpha / 2}


def study(rows, seed, levels=None, sims=None, ratios=RATIOS, diff_sims=DIFF_SIMS, n=N):
    """Everything, deterministically from ``seed``. ``levels`` and ``sims`` override the
    defaults (for tests: fewer draws and studies)."""
    import numpy as np
    levels = levels or LEVELS
    ps = pairs(rows)
    ranked = sorted(ps, key=spread)
    chosen = {"narrowest": ranked[0], "widest": ranked[-1]}
    root = np.random.SeedSequence(seed)
    streams = iter(root.spawn(len(levels) * (len(chosen) * len(ratios) + 1) + len(RATES)))
    out = {"n": n, "seed": seed, "populations": {}, "ratio": [], "difference": []}
    for name, p in chosen.items():
        out["populations"][name] = {"condition": p["condition"], "method": p["method"],
                                    "against": p["against"], "dev_ratio_at_n": true_ratio(p, n=n),
                                    "relative_se": spread(p)}
    for level, (alpha, reps, k) in levels.items():
        k = sims if sims is not None else k
        for name, p in chosen.items():
            for target in ratios:
                rng = np.random.Generator(np.random.PCG64(next(streams)))
                out["ratio"].append({"level": level, "population": name,
                                     **simulate(p, target, alpha, reps, k, rng, n)})
        # draws with no decision by the guided method: the per-draw infinite rule
        rng = np.random.Generator(np.random.PCG64(next(streams)))
        out["ratio"].append({"level": level, "population": "widest, guided decides 1 %",
                             **simulate(few_decided(chosen["widest"], 0.01), 1.0, alpha, reps, k, rng, n)})
    for rates in RATES:
        rng = np.random.Generator(np.random.PCG64(next(streams)))
        out["difference"].append(difference(rates, D.ALPHA, diff_sims, rng, n))
    out["verdict"] = verdict(out)
    return out


def verdict(out):
    """``covered`` when no observed miss rate is significantly above nominal (the 95 % upper
    bound is only reported: with few studies it cannot be below the nominal rate). A side
    whose observed miss rate exceeds its nominal rate by more than chance at 5 % one-sided is
    a shortfall."""
    short = []
    for r in out["ratio"]:
        for side in ("low_miss", "high_miss"):
            # one-sided binomial test of miss rate <= nominal
            if r[side] and 1 - _cdf(r[side] - 1, r["sims"], r["nominal_per_side"]) < 0.05:
                short.append({"level": r["level"], "population": r["population"],
                              "target": r["target"], "side": side})
    for r in out["difference"]:
        for side in ("low_miss", "high_miss"):
            if r[side] and 1 - _cdf(r[side] - 1, r["sims"], r["nominal_per_side_at_most"]) < 0.05:
                short.append({"difference": [r["pb"], r["pc"]], "side": side})
    return {"result": "covered" if not short else "shortfall", "shortfalls": short}


def _cdf(k, n, p):
    if k < 0:
        return 0.0
    return math.exp(P._log_cdf(k, n, p))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", help="the dev run file")
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--write")
    a = ap.parse_args(argv)
    rows, digest = D.load(a.runs, "dev")
    out = {"runs_sha256": digest, "environment": rows[0]["environment"],
           "settings": rows[0]["settings"], **study(rows, a.seed)}
    text = json.dumps(D._finite(out), indent=1, sort_keys=True, allow_nan=False) + "\n"
    if a.write:
        with open(a.write, "w", encoding="utf-8") as f:
            f.write(text)
    for r in out["ratio"]:
        print(f"{r['level']:8} {r['population']:28} R={r['target']:<5} "
              f"miss low {r['low_miss']}/{r['sims']} high {r['high_miss']}/{r['sims']}  "
              f"superior {r['below_superior']} inferior {r['above_inferior']}")
    for r in out["difference"]:
        print(f"diff pb={r['pb']} pc={r['pc']} miss {r['low_miss']}/{r['high_miss']} of {r['sims']}")
    print(out["verdict"]["result"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
