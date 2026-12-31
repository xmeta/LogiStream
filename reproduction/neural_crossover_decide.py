"""#69 step 3: the decision rules of docs/neural-crossover-protocol.md, applied mechanically.

    python -m reproduction.neural_crossover_decide RUNS --split dev --seed 1 --out decision.json

RUNS is the output of ``neural_crossover_run`` (one line per condition). This module reads it
strictly (``load``), summarizes each method on each condition as the protocol does
(``summarize``), and judges H1, H1b and H2 (``decide``). It runs nothing and builds no task.
Until the protocol is frozen and the owner approves the confirmation run, it is tried on dev runs
only; the confirmation's bootstrap seed is fixed at the freeze.

The rules, in the order the protocol applies them:

1. A false acceptance (a published decision that differs from the true answer) anywhere makes
   the method INVALID in every condition. A guided method that is INVALID leaves the judgement;
   an INVALID symbolic control (S-demand, S-cut) makes H1 INVALID as a whole.
2. A method with 2 or more abnormal runs of the 5 on a condition is missing there: its pairs on
   that condition are neither superior nor inferior. A guided method is not judged superior
   where a control is missing.
3. Per method and condition, a query's time is its median over the rounds (a query a run did not
   reach counts 100 ms in that round), P is the median preparation, R the median restart time
   (S-rust), and the total is P + R + the sum of the query times. A query is decided when 3 of 5
   rounds decided it. The measure is the total per decided query; with no decided query it is
   infinite.
4. Each pair (guided method, control, condition) gets two intervals at 1 - 0.05/40:
   - the time ratio (guided / control): paired percentile bootstrap over queries, the same draws
     for every method of a condition, P and R added unresampled to every draw, REPS draws;
   - the decision-rate difference (guided - control): with b queries decided only by the guided
     method and c only by the control, the one-sided alpha/4 Clopper-Pearson lower bound of b/n
     minus the upper bound of c/n, and the other way round for the upper end.
   Superior: ratio upper < 0.8 and difference lower >= -1 point. Inferior: ratio lower > 1.0 or
   difference upper < -1 point. A guided method that decided nothing is inferior; a control
   that decided nothing, with the guided method deciding some, gives a ratio of 0 (the decision
   rate is judged as usual); both deciding nothing is unresolved.
5. H1 (40 pairs, guided x condition): SUPPORTED when some pair is superior to both S-demand and
   S-cut at once; REFUTED when every one of the 40 pairs is inferior to S-demand or to S-cut;
   UNRESOLVED otherwise. A pair left out (INVALID guided method, missing data) is not inferior,
   so it rules out REFUTED.
6. H1b: the same pairs against H-order (for N-guided) and H-slice (for N-slice); a pair not
   superior there is reported as "the learning's contribution is not established".
7. H2: the same pairs against S-rust, reported apart, changing nothing in H1.
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import sys

from reproduction import neural_crossover_methods as M
from reproduction import neural_crossover_power as P
from reproduction import neural_crossover_tasks as nc

ALPHA = 0.05 / 40
REPS = 200_000
SUPERIOR_RATIO = 0.8
INFERIOR_RATIO = 1.0
MARGIN = 0.01
ROUNDS = 5
QUERY_NS = 100_000_000
GUIDED = ("N-guided", "N-slice")
CONTROLS = ("S-demand", "S-cut")
LEARNING = {"N-guided": "H-order", "N-slice": "H-slice"}
DECIDED = ("VERIFIED", "NONDERIVED")
CHUNK = 4000
SCHEMA = 1  # neural_crossover_run.SCHEMA of the lines this reads
# neural_crossover_run.environment's fields; those that must name something are not empty
ENVIRONMENT = ("binary", "changes", "commit", "executable", "host", "kernel", "memory", "numpy",
               "processors", "python", "rustc", "system", "torch")
NAMED = ("binary", "commit", "executable", "host", "python", "rustc")


class Refused(ValueError):
    """The run file is not a complete, consistent record of the protocol's runs."""


def load(path, split):
    """Every line of ``path``, checked against the protocol before anything is judged.

    One environment and one set of settings throughout; the protocol's 5 rounds, all 7 methods
    and all 20 conditions, each condition once over exactly its planned queries; each round of
    each method exactly once; a run that ended normally answered every query once; and every
    run's counts agree with its own rows. Returns (rows, sha256 of the file)."""
    from hashlib import sha256
    raw = Path(path).read_bytes()
    rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line]
    if not rows:
        raise Refused("no rows")
    env, setting = rows[0].get("environment"), rows[0].get("settings")
    if not isinstance(env, dict) or sorted(env) != sorted(ENVIRONMENT) \
            or not all(isinstance(env[k], str) and env[k] for k in NAMED):
        raise Refused("no complete environment (S-rust's binary and rustc included)")
    if not isinstance(setting, dict) or sorted(setting) != ["budget", "limit", "methods", "rounds",
                                                            "schema", "seed"]:
        raise Refused("no settings")
    if setting["schema"] != SCHEMA or not all(_count(setting[k]) for k in ("budget", "seed")):
        raise Refused(f"settings of another schema than {SCHEMA}")
    if setting.get("rounds") != ROUNDS:
        raise Refused(f"{setting.get('rounds')} rounds, not {ROUNDS}")
    if setting.get("limit") != nc.PER_CONDITION[split]:
        raise Refused(f"{setting.get('limit')} queries per condition, not {nc.PER_CONDITION[split]}")
    if sorted(setting.get("methods", ())) != sorted(M.METHODS):
        raise Refused("not every method of the protocol")
    names = [n for n, _, _ in nc.conditions()]
    if sorted(r.get("condition") for r in rows) != sorted(names):
        raise Refused("not every condition exactly once")
    for r in rows:
        c = r["condition"]
        if r.get("environment") != env or r.get("settings") != setting:
            raise Refused(f"{c}: another environment or other settings")
        planned = list(nc.index_range(c, split))
        if r.get("indices") != planned:
            raise Refused(f"{c}: not the planned queries of the {split} split")
        want = sorted((n, m) for n in range(ROUNDS) for m in M.METHODS)
        if sorted((s.get("round"), s.get("method")) for s in r.get("runs", ())) != want:
            raise Refused(f"{c}: not every round of every method exactly once")
        gold = {}
        for s in r["runs"]:
            _check_run(c, s, planned)
            for q in s["rows"]:
                if q.get("kind") == "query" and gold.setdefault(q["index"], q["gold"]) != q["gold"]:
                    raise Refused(f"{c}: query {q['index']} has two different true answers")
    return rows, sha256(raw).hexdigest()


def _count(x):
    """A count or a time in nanoseconds: a non-negative integer (bool is not one)."""
    return type(x) is int and x >= 0


def _check_run(c, s, planned):
    where = f"{c} {s['method']} round {s['round']}"
    queries = [q for q in s["rows"] if q.get("kind") == "query"]
    got = [q["index"] for q in queries]
    if len(set(got)) != len(got) or not set(got) <= set(planned):
        raise Refused(f"{where}: queries outside the plan or repeated")
    if s.get("abnormal") is None and sorted(got) != planned:
        raise Refused(f"{where}: ended normally without answering every query")
    for q in queries:
        if q["status"] not in (*DECIDED, "UNKNOWN") or q.get("gold") not in DECIDED:
            raise Refused(f"{where}: query {q['index']} has no valid status or answer")
        # a measured time is never 0, and a time of 0 would make a time per decision 0
        if not _count(q.get("ns")) or q["ns"] == 0 or type(q.get("timeout")) is not bool \
                or type(q.get("over_limit", False)) is not bool:
            raise Refused(f"{where}: query {q['index']} has no valid time or flags")
        # the runner's boundary: a query that returned at or past the limit is over it, one that
        # returned before it is not (an interrupted query's own time is not compared)
        if not q["timeout"] and q.get("over_limit", False) != (q["ns"] >= QUERY_NS):
            raise Refused(f"{where}: query {q['index']} took {q['ns']} ns, "
                          f"but over_limit is {q.get('over_limit', False)}")
        if (q["timeout"] or q.get("over_limit", False)) and q["status"] != "UNKNOWN":
            raise Refused(f"{where}: query {q['index']} is past the limit but decided")
        if q.get("over_limit", False) and q["timeout"]:
            raise Refused(f"{where}: query {q['index']} is both interrupted and late")
        if q["false_acceptance"] != (q["status"] in DECIDED and q["status"] != q["gold"]):
            raise Refused(f"{where}: query {q['index']} miscounts a false acceptance")
    for k in ("prepare_ns", "restart_ns", "measured_query_ns", "penalty_ns"):
        if not _count(s.get(k)):
            raise Refused(f"{where}: {k} is not a non-negative integer")
    restarts = [x for x in s["rows"] if x.get("kind") in ("restart", "restart_failed")]
    if not all(_count(x.get("ns")) and x["ns"] > 0 for x in restarts):
        raise Refused(f"{where}: a restart without a valid time")
    _check_restarts(where, s)
    counts = {"queries": len(planned),
              "decided": sum(q["status"] in DECIDED for q in queries),
              "timeouts": sum(bool(q["timeout"]) for q in queries),
              "false_acceptances": sum(q["status"] in DECIDED and q["status"] != q["gold"] for q in queries),
              "over_limit": sum(q.get("over_limit", False) for q in queries),
              "unreached": len(planned) - len(queries),
              "measured_query_ns": sum(q["ns"] for q in queries),
              "restarts": len(restarts),
              "restart_failures": sum(x["kind"] == "restart_failed" for x in restarts),
              "restart_ns": sum(x["ns"] for x in restarts)}
    for k, v in counts.items():
        if s.get(k) != v:
            raise Refused(f"{where}: {k} is {s.get(k)}, its rows say {v}")
    if s.get("penalty_ns") != QUERY_NS * counts["unreached"]:
        raise Refused(f"{where}: penalty does not match the unreached queries")
    if s.get("restart_unfinished", 0) or (sum(x.get("kind") == "restart_start" for x in s["rows"])
                                           != len(restarts)):
        raise Refused(f"{where}: a restart without an end; its cost is unknown")


def _check_restarts(where, s):
    """The runner's order: only S-rust restarts, right after each interrupted query, as
    restart_start then restart (or restart_failed, which ends the run abnormally) for that same
    query. An interrupted S-rust query with no restart after it is allowed only as the last row
    of an abnormal run, which was stopped before it could restart."""
    rows = s["rows"]
    rust = s["method"] == "S-rust"
    for k, x in enumerate(rows):
        kind = x.get("kind")
        prev = rows[k - 1] if k else {}
        nxt = rows[k + 1] if k + 1 < len(rows) else None
        if kind == "query" and x["timeout"] and rust:
            if nxt is None:
                if s.get("abnormal") is None:
                    raise Refused(f"{where}: query {x['index']} was interrupted and never restarted")
            elif nxt.get("kind") != "restart_start" or nxt.get("index") != x["index"]:
                raise Refused(f"{where}: query {x['index']} was interrupted and not restarted next")
        elif kind == "restart_start":
            if not (rust and prev.get("kind") == "query" and prev["timeout"]
                    and prev["index"] == x.get("index")):
                raise Refused(f"{where}: a restart not right after its interrupted query")
            if nxt is None or nxt.get("kind") not in ("restart", "restart_failed") \
                    or nxt.get("index") != x.get("index"):
                raise Refused(f"{where}: restart of query {x.get('index')} without its own end")
        elif kind in ("restart", "restart_failed"):
            if prev.get("kind") != "restart_start":
                raise Refused(f"{where}: a restart end without its start")
            if kind == "restart_failed" and (s.get("abnormal") is None or nxt is not None):
                raise Refused(f"{where}: a failed restart that did not end the run abnormally")


def _median(values):
    v = sorted(values)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


def summarize(row):
    """Per method on one condition: the protocol's summary and what it is built from."""
    planned = row["indices"]
    runs = defaultdict(list)
    for s in row["runs"]:
        runs[s["method"]].append(s)
    out = {}
    for m, rs in runs.items():
        rs = sorted(rs, key=lambda s: s["round"])
        votes, times, gold = Counter(), defaultdict(list), {}
        for s in rs:
            done = {q["index"]: q for q in s["rows"] if q.get("kind") == "query"}
            for i in planned:
                q = done.get(i)
                votes[i] += q is not None and q["status"] in DECIDED
                times[i].append(q["ns"] if q is not None else QUERY_NS)
                if q is not None:
                    gold[i] = q["gold"]
        decided = [votes[i] >= ROUNDS // 2 + 1 for i in planned]
        t = [_median(times[i]) for i in planned]
        prepare = _median([s["prepare_ns"] or 0 for s in rs])
        restart = _median([s.get("restart_ns", 0) for s in rs])
        d = sum(decided)
        total = prepare + restart + sum(t)
        out[m] = {
            "times": t, "decided": decided, "fixed_ns": prepare + restart,
            "summary": {
                "decided": d, "queries": len(planned),
                "decided_positive": sum(x and gold.get(i) == "VERIFIED" for i, x in zip(planned, decided)),
                "decided_negative": sum(x and gold.get(i) == "NONDERIVED" for i, x in zip(planned, decided)),
                "prepare_ns": prepare, "restart_ns": restart, "query_ns": sum(t),
                "ms_per_decided": total / d / 1e6 if d else None,  # None: infinite
                "abnormal_runs": sum(s.get("abnormal") is not None for s in rs),
                "missing": sum(s.get("abnormal") is not None for s in rs) >= 2,
                "false_acceptances": sum(s["false_acceptances"] for s in rs),
                "events": {k: sum(s.get(k) or 0 for s in rs) for k in P.COUNTS + ("unreached",)},
                # each run as observed, beside the summary (the protocol's report)
                "runs": [{"round": s["round"], "position": s.get("position"), "abnormal": s.get("abnormal"),
                          "decided": s["decided"], "total_ns": (s["prepare_ns"] or 0) + s.get("restart_ns", 0)
                          + s["measured_query_ns"] + s["penalty_ns"]} for s in rs],
            }}
    return out


def bootstrap(summary, reps, rng):
    """Per method: (resampled totals, resampled decided counts), the same draws for all."""
    import numpy as np
    methods = sorted(summary)
    t = {m: np.asarray(summary[m]["times"], dtype=np.float64) for m in methods}
    d = {m: np.asarray(summary[m]["decided"], dtype=np.int64) for m in methods}
    n = len(t[methods[0]])
    tot = {m: np.empty(reps) for m in methods}
    dec = {m: np.empty(reps, dtype=np.int64) for m in methods}
    for lo in range(0, reps, CHUNK):
        hi = min(reps, lo + CHUNK)
        idx = rng.integers(0, n, size=(hi - lo, n))
        for m in methods:
            tot[m][lo:hi] = summary[m]["fixed_ns"] + t[m][idx].sum(axis=1)
            dec[m][lo:hi] = d[m][idx].sum(axis=1)
    return tot, dec


def _per_decided(total, decided):
    import numpy as np
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(decided > 0, total / np.maximum(decided, 1), np.inf)


def ratio_interval(tot, dec, g, c, alpha=ALPHA):
    """Percentile interval of (guided per decided) / (control per decided) over the draws. A
    draw where the guided method decides nothing is infinite, also when the control decides
    nothing in that draw; where only the control decides nothing, 0. (The whole-sample cases
    are decided before any draw is made: see ``pair``.)"""
    import numpy as np
    a, b = _per_decided(tot[g], dec[g]), _per_decided(tot[c], dec[c])
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(np.isinf(a), np.inf, np.where(np.isinf(b), 0.0, a / b))
    lo, hi = np.quantile(r, [alpha / 2, 1 - alpha / 2], method="inverted_cdf")
    return float(lo), float(hi)


def pair(summary, boot, g, c, n, invalid=(), alpha=ALPHA):
    """One comparison of the guided method ``g`` with ``c`` on one condition. A comparison with
    an INVALID method is not made at all, so that no verdict can be read off it. ``alpha`` is the
    time ratio's level: the protocol's, except in the coverage check (step 3b)."""
    sg, sc = summary[g]["summary"], summary[c]["summary"]
    base = {"method": g, "against": c}
    bad = [m for m in (g, c) if m in invalid]
    if bad:
        return {**base, "verdict": "excluded", "invalid": bad}
    if sg["missing"] or sc["missing"]:
        return {**base, "verdict": "missing", "missing": [m for m, s in ((g, sg), (c, sc)) if s["missing"]]}
    dg, dc = summary[g]["decided"], summary[c]["decided"]
    b = sum(x and not y for x, y in zip(dg, dc))
    k = sum(y and not x for x, y in zip(dg, dc))
    diff = P.bounds(b, k, n, ALPHA)
    out = {**base, "b": b, "c": k, "n": n, "difference": diff,
           "ratio_point": None, "ratio": None}
    if sg["decided"] == 0 and sc["decided"] == 0:
        return {**out, "verdict": "unresolved", "reason": "neither decided anything"}
    if sg["decided"] == 0:
        return {**out, "verdict": "inferior", "reason": "the guided method decided nothing"}
    tot, dec = boot
    lo, hi = ratio_interval(tot, dec, g, c, alpha)
    if sc["decided"] and sc["ms_per_decided"] <= 0:
        raise Refused(f"{c}: a time per decision of 0, which no measurement gives")
    point = 0.0 if sc["decided"] == 0 else sg["ms_per_decided"] / sc["ms_per_decided"]
    out.update(ratio_point=point, ratio=(lo, hi))
    if hi < SUPERIOR_RATIO and diff[0] >= -MARGIN:
        verdict = "superior"
    elif lo > INFERIOR_RATIO or diff[1] < -MARGIN:
        verdict = "inferior"
    else:
        verdict = "unresolved"
    return {**out, "verdict": verdict}


def decide(rows, seed, reps=REPS):
    """H1, H1b and H2 from checked rows (``load``)."""
    import numpy as np
    summaries = {r["condition"]: summarize(r) for r in rows}
    invalid = sorted({m for s in summaries.values() for m, x in s.items()
                      if x["summary"]["false_acceptances"] > 0})
    names = [n for n, _, _ in nc.conditions()]
    # one stream per condition, in the table's order, from the frozen seed
    streams = dict(zip(names, np.random.SeedSequence(seed).spawn(len(names))))
    pairs = []
    for cond in names:
        s = summaries[cond]
        boot = bootstrap(s, reps, np.random.Generator(np.random.PCG64(streams[cond])))
        n = len(rows[0]["indices"])
        for g in GUIDED:
            entry = {"condition": cond, "method": g}
            if g in invalid:
                entry["excluded"] = "INVALID"
            for role, others in (("H1", CONTROLS), ("H1b", (LEARNING[g],)), ("H2", ("S-rust",))):
                entry[role] = [pair(s, boot, g, c, n, invalid) for c in others]
            pairs.append(entry)
    return {"invalid": invalid, "H1": _h1(pairs, invalid), "H1b": _h1b(pairs, invalid),
            "H2": _h2(pairs, invalid), "pairs": pairs,
            "conditions": {c: {m: x["summary"] for m, x in s.items()} for c, s in summaries.items()}}


def _h1(pairs, invalid):
    if any(c in invalid for c in CONTROLS):
        return {"verdict": "INVALID", "reason": "a symbolic control made a false acceptance"}
    judged = [p for p in pairs if "excluded" not in p]
    both = [p for p in judged if all(x["verdict"] == "superior" for x in p["H1"])]
    worse = [p for p in judged if any(x["verdict"] == "inferior" for x in p["H1"])]
    if both:
        verdict = "SUPPORTED"
    elif len(worse) == len(pairs):
        verdict = "REFUTED"
    else:
        verdict = "UNRESOLVED"
    return {"verdict": verdict, "superior_to_both": [(p["method"], p["condition"]) for p in both],
            "inferior": [(p["method"], p["condition"]) for p in worse], "pairs": len(pairs),
            "excluded": [(p["method"], p["condition"]) for p in pairs if "excluded" in p]}


def _h1b(pairs, invalid):
    out = []
    for p in pairs:
        h = LEARNING[p["method"]]
        if "excluded" in p or h in invalid:
            out.append({"method": p["method"], "condition": p["condition"], "verdict": "excluded"})
            continue
        v = p["H1b"][0]["verdict"]
        out.append({"method": p["method"], "condition": p["condition"], "verdict": v,
                    "learning": "superior" if v == "superior" else "not established"})
    return out


def _h2(pairs, invalid):
    if "S-rust" in invalid:
        return {"verdict": "INVALID", "reason": "S-rust made a false acceptance"}
    return {"note": "reference only: includes the difference between the implementation languages",
            "pairs": [{"method": p["method"], "condition": p["condition"],
                       "verdict": "excluded" if "excluded" in p else p["H2"][0]["verdict"]}
                      for p in pairs]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("--split", choices=["dev"], required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--reps", type=int, default=REPS,
                    help=f"bootstrap draws; the confirmation uses {REPS} and nothing else")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.reps < 1:
        raise SystemExit("--reps must be a positive integer")
    rows, digest = load(a.runs, a.split)
    result = decide(rows, a.seed, a.reps)
    doc = {"environment": rows[0]["environment"], "settings": rows[0]["settings"], "split": a.split,
           "runs_sha256": digest, "seed": a.seed, "reps": a.reps, "alpha": ALPHA, **result}
    Path(a.out).write_text(json.dumps(_finite(doc), indent=1, sort_keys=True, allow_nan=False)
                           + "\n", encoding="utf-8")
    print("H1", result["H1"]["verdict"], "invalid", result["invalid"])
    return 0


def _finite(x):
    """JSON has no infinity: an infinite ratio is written as the string "inf"."""
    if isinstance(x, float) and math.isinf(x):
        return "inf" if x > 0 else "-inf"
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_finite(v) for v in x]
    return x


if __name__ == "__main__":
    sys.exit(main())
