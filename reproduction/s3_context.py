"""S3 (#127): dev diagnostics, and the one official evaluation behind the central run right.

Official use, once, from the repository root on the authorized environment:

    python -m reproduction.s3_context results/s3-context-v1.json --responsible <login>

See docs/s3-run-right.md. Without the committed authorization this refuses before
anything is generated.
"""

from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from logistream.experiments.s3_context import base_snapshot, check_scope, run, train_ranker
from reproduction.s3_context_panel import CELLS, PERSONS, panel

METHODS = ("strict", "rule", "learned", "full")
BUDGETS = (1, 2, 4, 8, 16, None)
PRIMARY_BUDGETS = (2, 4, 8, 16)
BOOT_SEED, BOOT_N = 12791, 10_000
ADOPT_LB, ENUM_PRACTICAL = 0.02, 16
SOUND = ("rule", "learned", "full")


ROOT = Path(__file__).resolve().parents[1]
HASHED = ("docs/s3-context-protocol.md", "reproduction/s3_context_panel.py",
          "logistream/experiments/s3_context.py", "reproduction/s3_context.py")
RIGHT_FILES = ("reproduction/s3_run_right.py", "reproduction/s3_run_authorization.json", "docs/s3-run-right.md")
TEST_CELLS = ("id", "length", "load", "pair")


def run_cell(split, cell, ranker, right=None):
    base = base_snapshot(PERSONS)
    rows = []
    for i, it in enumerate(panel(split, cell, right)):
        for method in METHODS:
            for budget in ((None,) if method in ("strict", "full") else BUDGETS):
                row = run(it, method, budget, base, ranker)
                row.update(split=split, cell=cell, item=i)
                rows.append(row)
    return rows


def run_scope(split, right=None):
    rows = []
    for i, it in enumerate(panel(split, "scope", right)):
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


def evaluate(split, right=None):
    """Score the preregistered cells of one split. The test split needs the consumed right."""
    ranker = train_ranker(panel("train", "id"))
    rows = [r for cell in TEST_CELLS if (split, cell) in CELLS for r in run_cell(split, cell, ranker, right)]
    scope_rows = run_scope(split, right)
    by_cell = {}
    for r in rows:
        by_cell.setdefault(r["cell"], []).append(r)
    return dict(split=split, decision=decision(rows, scope_rows),
                weights=[float(w) for w in ranker.weights],
                summary={c: summarize(v) for c, v in by_cell.items()},
                items={c: len({r["item"] for r in v}) for c, v in by_cell.items()},
                scope=dict(n=len(scope_rows), match=sum(r["match"] for r in scope_rows)),
                load_primary_rows=[{k: r[k] for k in ("item", "method", "budget", "resolved", "held_out")}
                                   for r in rows if r["cell"] == "load" and r["method"] in ("rule", "learned")
                                   and r["budget"] in PRIMARY_BUDGETS])


def official(out, responsible, root=ROOT, remote="origin", remote_is_central=None, score=evaluate):
    """Preflight, consume the central run right once, reserve the output, score, write.

    Nothing after the consumption is retried. A failure after it leaves the tag and
    any partial output in place; record the incident instead of rerunning.
    """
    from reproduction import s3_run_right as rr

    root = Path(root).resolve()
    auth, commit = rr.preflight(out, responsible, root, remote, remote_is_central)
    right = rr.consume(auth, commit, root, remote)
    path = root / rr.OFFICIAL
    path.parent.mkdir(exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        result = score("test", right)
        result.update(experiment_id=rr.EXPERIMENT_ID, commit=commit, run_tag=rr.TAG,
                      run_tag_object=right.tag_object, responsible=right.responsible,
                      environment=right.environment,
                      sha256={n: sha256((root / n).read_bytes()).hexdigest() for n in HASHED + RIGHT_FILES})
        stream.write(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    return result


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--responsible", required=True)
    args = parser.parse_args()
    res = official(args.out, args.responsible)
    print(res["decision"]["status"], res["decision"].get("reason", ""))
