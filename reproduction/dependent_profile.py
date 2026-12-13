"""Opt-in #72 fixed-cohort microprofile. No measured value is a CI threshold."""
from fractions import Fraction
from gc import collect
import json
from math import prod
from pathlib import Path
import platform
from statistics import median
from time import perf_counter_ns
import tracemalloc

from reproduction.dependent_bounds import ONE, Refusal, evaluate, oracle, prepare, propagate
from reproduction.dependent_comparison import cases, contrasts

METHODS = ("scalar", "occurrence_product", "interval", "oracle")


def _point(model, multiply):
    # Independent execution of the two raw-occurrence contrasts. Verify
    # both against the original combined implementation outside timing.
    prepare(model, "q")
    table = {k: (l + u) / 2 for k, (l, u) in model.roots}
    table.update({k: Fraction(v) for k, v in model.fixed})
    for name, op, args in model.gates:
        if not multiply:
            table[name] = (min if op == "and" else max)(table[a] for a in args)
        else:
            if sum(table[a].denominator.bit_length() for a in args) > 4096:
                raise Refusal("contrast_capacity")
            if op == "and":
                table[name] = prod(table[a] for a in args)
            else:
                table[name] = ONE - prod(ONE - table[a] for a in args)
    return table["q"], table["q"]


def _interval(model):
    roots, fixed, order, _ = prepare(model, "q")
    return propagate(model, "q", roots, fixed, order)[0]


def _oracle(model):
    roots, fixed, _, pairs = prepare(model, "q")
    return oracle(model, "q", roots, fixed, 2048, pairs)[0]


RUN = {"scalar": lambda m: _point(m, False),
       "occurrence_product": lambda m: _point(m, True),
       "interval": _interval, "oracle": _oracle}


def cohort():
    """Exclude only inconsistent cases, never a capacity or soundness error."""
    saved = json.loads((Path(__file__).resolve().parents[1] /
                        "results/dependent-comparison.json").read_text(encoding="utf-8"))
    feasible = []
    rejected = {}
    widths = dict.fromkeys(METHODS, Fraction(0))
    hits = dict.fromkeys(METHODS, 0)
    edges = gates = links = worlds = bases = 0
    for group, model in cases():
        row = evaluate(model, "q")
        if row["status"] != "OK":
            if row["reason"] != "inconsistent":
                raise AssertionError(row)
            rejected[group] = rejected.get(group, 0) + 1
            continue
        feasible.append(model)
        edges += sum(len(args) for _, _, args in model.gates)
        gates += row["gates"]
        links += len(model.implies)
        worlds += row["worlds"]
        bases += row["bases"]
        scalar, product = contrasts(model, "q")
        reference = ((scalar, scalar), (product, product), row["outer"], row["exact"])
        l, u = row["exact"]
        for name, target in zip(METHODS, reference, strict=True):
            a, b = RUN[name](model)
            if (a, b) != target:
                raise AssertionError((name, model, target, a, b))
            widths[name] += b - a
            hits[name] += int(a <= l and u <= b)
    quality = {k: {"covers_exact": hits[k], "mean_width": str(widths[k] / len(feasible))}
               for k in METHODS}
    if (len(feasible) != saved["feasible"] or rejected != saved["inconsistent"]
            or quality != saved["methods"] or bases != saved["feasible_cost"]["candidate_bases"]):
        raise AssertionError("cohort drift")
    return tuple(feasible), dict(feasible=len(feasible), inconsistent=rejected, methods=quality,
                                 work={"scalar": {"raw_edges": edges},
                                       "occurrence_product": {"raw_edges": edges},
                                       "interval": {"canonical_gates": gates, "links": links},
                                       "oracle": {"allowed_worlds": worlds, "bases": bases}})


def _batch(run, models):
    for model in models:
        run(model)


def profile():
    if tracemalloc.is_tracing():
        raise RuntimeError("start in a fresh interpreter without tracemalloc")
    models, summary = cohort()
    samples = {k: {"elapsed_ns": [], "peak_bytes": []} for k in METHODS}
    for k in METHODS:
        _batch(RUN[k], models)
    for metric in ("elapsed_ns", "peak_bytes"):
        for i in range(len(METHODS)):
            for name in METHODS[i:] + METHODS[:i]:
                run = RUN[name]
                collect()
                if metric == "elapsed_ns":
                    start = perf_counter_ns()
                    _batch(run, models)
                    value = perf_counter_ns() - start
                else:
                    tracemalloc.start(1)
                    try:
                        _batch(run, models)
                        value = tracemalloc.get_traced_memory()[1]
                    finally:
                        tracemalloc.stop()
                samples[name][metric].append(value)
    return dict(summary=summary, raw=samples,
                medians={k: {m: median(v) for m, v in row.items()} for k, row in samples.items()},
                runtime=[platform.python_implementation(), platform.python_version(),
                         platform.system(), platform.machine()])


if __name__ == "__main__":
    print(json.dumps(profile(), indent=2, sort_keys=True))
