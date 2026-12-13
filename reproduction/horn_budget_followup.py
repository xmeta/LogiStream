"""Exploratory paired study on new H-generator instances (Issue #69)."""
import argparse
from collections import Counter
import hashlib
import json
import platform
from statistics import median
import time
from logistream.core.demand_core import Index
from logistream.core.proof_tasks import Config, generate, oracle
from reproduction.horn_budget_solver import Query, run, percentile

EXECUTION_BASE = "425db594eb0c512fc6c9d8954ddce4d609abc461"
INDICES = tuple(range(7000, 7256))
CAPS = (256, 768, 2048)
ROUTES = ("indexed", "slice_resume", "goal_cut", "goal_cut_or_indexed")

def adapt(t):
    s = t.snapshot
    atoms = sorted({t.query, *s.facts, *(h for h, _ in s.rules), *(a for _, b in s.rules for a in b)})
    ids = {atom: n for n, atom in enumerate(atoms)}
    return Query(frozenset(ids[a] for a in s.facts),
                 tuple((ids[h], tuple(ids[a] for a in b)) for h, b in s.rules), ids[t.query])

def compare(with_timing=False):
    tasks = [generate("test", i, Config(depth=6, branch=2, distractors=3, constants=24))
             for i in INDICES]
    earlier = {generate("test", i, tasks[0].config).fingerprint for i in range(500)}
    fingerprints = [t.fingerprint for t in tasks]
    if len(set(fingerprints)) != len(tasks) or set(fingerprints) & earlier:
        raise ValueError("duplicate or overlaps Stage B H test fingerprints")
    stats = {cap: {r: Counter() for r in ROUTES} for cap in CAPS}
    # Count disagreements on the same tasks, not differences of marginal totals.
    paired = {
        cap: {label: {"both_decided": 0, "both_unknown": 0,
                      "fallback_only": 0, "slice_only": 0,
                      "fallback_only_slice_stop": Counter(),
                      "slice_only_fallback_stop": Counter()}
              for label in ("VERIFIED", "NONDERIVED")}
        for cap in CAPS
    }
    timings = {cap: {r: [] for r in ROUTES} for cap in CAPS}
    exact_times = []
    for j, t in enumerate(tasks):
        label = oracle(t.snapshot, t.query)
        start = time.perf_counter_ns()
        exact, _, _ = Index(t.snapshot).checked(t.query, mode="demand")
        if with_timing: exact_times.append(time.perf_counter_ns()-start)
        expected = "VERIFIED" if label else "NONDERIVED"
        if exact != ("PROVED" if label else "NONDERIVED"):
            raise ValueError(f"repository exact baseline disagrees with oracle: {j}")
        q = adapt(t)
        for cap in CAPS:
            outcomes = {}
            for r_index in range(len(ROUTES)):
                r = ROUTES[(r_index + j) % len(ROUTES)]
                start = time.perf_counter_ns()
                o = run(q, r, cap)
                if with_timing: timings[cap][r].append(time.perf_counter_ns()-start)
                if o["used"] > cap or o["used"] != sum(o[k] for k in ("index","slice","search","check")):
                    raise ValueError("meter disagreement")
                if o["status"] not in (expected, "UNKNOWN"):
                    raise ValueError(f"incorrect decisive result: {j} {cap} {r}")
                outcomes[r] = o
                c = stats[cap][r]
                c[o["status"]] += 1
                c["work"] += o["used"]
                if o["action"] == "cycle_restart": c["cycle_restart"] += 1
                if o["stop"]: c["stop_"+o["stop"]] += 1
            fallback = outcomes["goal_cut_or_indexed"]
            sliced = outcomes["slice_resume"]
            pair = paired[cap][expected]
            if fallback["status"] == sliced["status"]:
                pair["both_decided" if fallback["status"] == expected else "both_unknown"] += 1
            elif fallback["status"] == expected:
                pair["fallback_only"] += 1
                pair["fallback_only_slice_stop"][sliced["stop"]] += 1
            else:
                pair["slice_only"] += 1
                pair["slice_only_fallback_stop"][fallback["stop"]] += 1
    result = dict(base=EXECUTION_BASE, distinct_tasks=len(tasks), test_indices=[INDICES[0],INDICES[-1]],
                  stage_b_overlap=0, fingerprint_sha256=hashlib.sha256("".join(fingerprints).encode()).hexdigest(),
                  exact_control_matches=len(tasks), caps=stats, paired_fallback_vs_slice=paired)
    if with_timing:
        def summary(ns): return dict(p50_us=round(median(ns)/1000,3),p95_us=round(percentile(ns,.95)/1000,3))
        result["timing_exploratory"] = dict(platform=platform.machine(), python=platform.python_version(),
            exact_control=summary(exact_times), caps={cap:{r:summary(v) for r,v in d.items()}
                                                      for cap,d in timings.items()})
    return result

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--timing", action="store_true", help="include exploratory timings; not a deadline")
    print(json.dumps(compare(p.parse_args().timing),sort_keys=True,indent=2))
