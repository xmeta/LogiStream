"""One-shot S3 (#127) run. See docs/s3-context-protocol.md.

    python -m reproduction.s3_context results/s3-context-v1.json

Scores the held-out test cells once. Tests call run_cell/decision on dev only.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

from logistream.experiments.s3_context import base_snapshot, check_scope, run, train_ranker
from reproduction.s3_context_panel import PERSONS, panel

METHODS = ("strict", "rule", "learned", "full")
BUDGETS = (1, 2, 4, 8, 16, None)
PRIMARY_BUDGETS = (2, 4, 8, 16)
BOOT_SEED, BOOT_N = 12791, 10_000
ADOPT_LB, ENUM_PRACTICAL = 0.02, 16
SOUND = ("rule", "learned", "full")


def run_cell(split, cell, ranker):
    base = base_snapshot(PERSONS)
    rows = []
    for i, it in enumerate(panel(split, cell)):
        for method in METHODS:
            for budget in ((None,) if method in ("strict", "full") else BUDGETS):
                row = run(it, method, budget, base, ranker)
                row.update(split=split, cell=cell, item=i)
                rows.append(row)
    return rows


def run_scope(split):
    rows = []
    for i, it in enumerate(panel(split, "scope")):
        got = check_scope(it)
        rows.append(dict(split=split, cell="scope", item=i, readings=sorted(got), gold=sorted(it["gold"]),
                         status="UNIQUE" if len(got) == 1 else "AMBIGUOUS" if got else "NO_READING",
                         match=got == it["gold"]))
    return rows


def wilson(k, n, z=1.959963984540054):
    if n == 0:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / d
    return [c - h, c + h]


def summarize(rows):
    out = {}
    for r in rows:
        key = f"{r['cell']}/{r['method']}/{'inf' if r['budget'] is None else r['budget']}"
        s = out.setdefault(key, dict(n=0, resolved=0, ambiguity_detected=0, gold_ambiguous=0,
                                     calls=0, outcomes={}))
        s["n"] += 1
        s["resolved"] += r["resolved"]
        s["ambiguity_detected"] += r["ambiguity_detected"]
        s["gold_ambiguous"] += r["gold"] >= 2
        s["calls"] += r["calls"]
        s["outcomes"][r["outcome"]] = s["outcomes"].get(r["outcome"], 0) + 1
    for s in out.values():
        s["resolved_ci"] = wilson(s["resolved"], s["n"])
        s["mean_calls"] = s["calls"] / s["n"]
    return out


def primary_difference(rows, cell="load", only=None):
    """Mean over PRIMARY_BUDGETS of resolved(learned) - resolved(rule), paired by discourse.

    `only` restricts to rows whose "held_out" flag equals it (descriptive only).
    """
    table = {}
    for r in rows:
        if only is not None and r["held_out"] is not only:
            continue
        if r["cell"] == cell and r["method"] in ("rule", "learned") and r["budget"] in PRIMARY_BUDGETS:
            table.setdefault(r["item"], {})[(r["method"], r["budget"])] = r["resolved"]
    items = sorted(table)
    if not items or any(len(table[i]) != 2 * len(PRIMARY_BUDGETS) for i in items):
        raise ValueError("incomplete primary table")
    d = np.array([np.mean([table[i][("learned", k)] - table[i][("rule", k)] for k in PRIMARY_BUDGETS])
                  for i in items], dtype=float)
    rng = np.random.default_rng(BOOT_SEED)
    boots = np.array([d[rng.integers(0, len(d), len(d))].mean() for _ in range(BOOT_N)])
    return dict(n=len(d), mean=float(d.mean()), ci=[float(np.percentile(boots, 2.5)),
                                                     float(np.percentile(boots, 97.5))])


def invalid_reasons(rows, scope_rows):
    reasons = []
    for r in rows:
        if r["method"] == "full" and r["outcome"] not in (
                "faithful_accept", "faithful_nonderived", "faithful_ambiguous", "faithful_abstain"):
            reasons.append(f"checker disagrees with gold: {r['cell']} item {r['item']}")
        if r["method"] in SOUND and r["outcome"] not in (
                "faithful_accept", "faithful_nonderived", "faithful_ambiguous", "faithful_abstain",
                "ambiguous_partial", "budget_abstain"):
            reasons.append(f"sound method {r['method']} {r['outcome']}: {r['cell']} item {r['item']}")
    reasons.extend(f"scope checker disagrees: item {r['item']}" for r in scope_rows if not r["match"])
    # Ranking cannot change a verdict once the budget covers the reading space.
    full_budget = {}
    for r in rows:
        if r["method"] in ("rule", "learned") and \
                (r["budget"] is None or r["budget"] >= r["space"]):
            full_budget.setdefault((r["cell"], r["item"], r["budget"]), {})[r["method"]] = r["verdict"]
    reasons.extend(f"ranking changed a full-budget verdict: {k}" for k, v in sorted(
        full_budget.items(), key=str) if len(set(v.values())) > 1)
    return reasons


def decision(rows, scope_rows):
    reasons = invalid_reasons(rows, scope_rows)
    if reasons:
        return dict(status="INVALID", reasons=reasons[:20])
    diff = primary_difference(rows)
    calls = sorted(r["calls"] for r in rows if r["cell"] == "load" and r["method"] == "full")
    median_full = float(np.median(calls))
    if median_full <= ENUM_PRACTICAL:
        status = "REJECT"
        why = "full enumeration fits the largest budget"
    elif diff["ci"][0] > ADOPT_LB:
        status, why = "ADOPT", "learned order lower bound above +2 pt"
    elif diff["ci"][0] > 0:
        status, why = "LIMITED", "learned order lower bound above 0 but not +2 pt"
    else:
        status, why = "REJECT", "learned order lower bound not above 0"
    pairs = [r for r in rows if r["cell"] == "pair"]
    return dict(status=status, reason=why, primary=diff, median_full_calls_load=median_full,
                secondary=dict(with_anasubj=primary_difference(rows, only=True),
                               without_anasubj=primary_difference(rows, only=False),
                               pair_strict_unfaithful=sum(r["method"] == "strict" and
                                                          r["outcome"] == "unfaithful_accept" for r in pairs)))


def main(out):
    if Path(out).exists():
        raise SystemExit("result exists: the evaluation is run once")
    subprocess.run(["git", "fetch", "-q", "origin", "main"], check=True)
    if subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", "origin/main"]).returncode:
        raise SystemExit("HEAD must be on origin/main")
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
    if dirty.strip():
        raise SystemExit("working tree must be clean")
    ranker = train_ranker(panel("train", "id"))
    rows = [r for cell in ("id", "length", "load", "pair") for r in run_cell("test", cell, ranker)]
    scope_rows = run_scope("test")
    hashes = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in (
        "reproduction/s3_context_panel.py", "reproduction/s3_context.py",
        "logistream/experiments/s3_context.py", "docs/s3-context-protocol.md")}
    result = dict(experiment="S3-context-v1", commit=commit, sha256=hashes,
                  ranker_weights=[float(w) for w in ranker.weights],
                  decision=decision(rows, scope_rows), summary=summarize(rows),
                  scope=dict(n=len(scope_rows), match=sum(r["match"] for r in scope_rows)),
                  rows=rows, scope_rows=scope_rows)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    print(json.dumps(result["decision"], ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1])
