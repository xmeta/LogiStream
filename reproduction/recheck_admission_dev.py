"""New paired experiment on the r3 inputs. No historical worker execution."""
import json
import platform
from dataclasses import replace
from itertools import permutations
from pathlib import Path
from random import Random
from statistics import median
from time import perf_counter_ns, process_time_ns

from reproduction import cellxgene_recheck_cost_history as history
from reproduction.recheck_admission import Admission, profile

ROOT = Path(__file__).resolve().parents[1]
ARMS = ("fresh", "blind", "one", "four")
CAP = 4096
REPEATS = 16


def inputs():
    plan, record, _ = history.load_artifact_bytes(history.read_artifacts(ROOT))
    for path, pins in plan["source_sha"].items():
        history.require(history.sha((ROOT / path).read_bytes()) == pins["sha256"], path)
    expected = {(r["case"], r["mode"]): r["baseline"] for r in record["rows"]}
    series = plan["sequences"].copy()
    decided = [n for n, c in plan["cases"].items() if c["expect"] != "UNKNOWN"]
    history.require(len(decided) == 5, "five-key control")
    series["D_cycle5"] = decided * 2
    for name, names in series.items():
        specs = [plan["cases"][n]["input"] for n in names]
        for mode in plan["modes"]:
            yield name, mode, specs, [expected[n, mode] for n in names]


def form(spec):
    schema, tissue, organism, presence, value, available, complete = spec
    return profile.FieldInput(schema, tissue, organism, profile.Presence[presence],
                              value, profile.Availability[available], complete)


def stream(specs, mode, arm):
    router = Admission(mode, 1 if arm == "one" else 4) if arm in ("one", "four") else None
    prior = None
    attempts = fallbacks = 0
    answers = []
    for spec in specs:
        case = form(spec)
        if router is not None:
            result = router.request(case, CAP)
        elif arm == "blind" and prior is not None:
            attempts += 1
            result = profile.recheck(case, prior, CAP)
            if result.status == "UNKNOWN":
                fallbacks += 1
                spent = result.used
                result = profile.evaluate(case, CAP - spent, mode=mode)
                if spent:
                    result = replace(result, used=result.used + spent)
        else:
            result = profile.evaluate(case, CAP, mode=mode)
        answers.append(result)
        if arm == "blind":
            prior = result if result.status != "UNKNOWN" else None
    if router is not None:
        attempts, fallbacks = router.attempts, router.fallbacks
    return answers, attempts, fallbacks


def describe(answer):
    def evidence(ev):
        if ev is None:
            return None
        proof = type(ev.certificate) is tuple
        return dict(status=ev.status, kind="proof" if proof else "cut",
                    ids=list(ev.certificate) if proof else sorted(ev.certificate))
    return dict(status=answer.status, reason=answer.reason, used=answer.used,
                binding_sha256=history.sha(answer.binding), allow=evidence(answer.allow),
                deny=evidence(answer.deny))


def preflight(specs, mode, expected):
    reference = {arm: stream(specs, mode, arm) for arm in ARMS}
    stats = {}
    for arm, (answers, attempts, fallbacks) in reference.items():
        for a, target, fresh in zip(answers, expected, reference["fresh"][0], strict=True):
            history.require(describe(fresh) == target and 0 <= a.used <= CAP
                            and replace(a, used=fresh.used) == fresh, "quality or cap")
        stats[arm] = dict(attempts=attempts, fallbacks=fallbacks,
                          ticks=sum(a.used for a in answers),
                          decided=sum(a.status != "UNKNOWN" for a in answers))
    return reference, stats


def measure(name, mode, specs, reference, stats):
    orders = list(permutations(ARMS))
    Random(537).shuffle(orders)
    blocks = []
    for order in orders:
        block = {}
        for arm in order:
            start = perf_counter_ns()
            cpu = process_time_ns()
            outputs = [stream(specs, mode, arm) for _ in range(REPEATS)]
            elapsed = process_time_ns() - cpu
            wall = perf_counter_ns() - start
            history.require(all(o == reference[arm] for o in outputs), "timed replay")
            del outputs
            block[arm] = [wall, elapsed]
        blocks.append(block)
    return dict(series=name, mode=mode, requests=len(specs), repeats=REPEATS,
                stats=stats, python=platform.python_version(), wall_cpu_ns=blocks)


def summary(row, arm):
    return [median(b[arm][i] / b["fresh"][i] for b in row["wall_cpu_ns"]) for i in (0, 1)]


if __name__ == "__main__":
    cells = list(inputs())
    checks = [preflight(specs, mode, expected) for _, mode, specs, expected in cells]
    for (name, mode, specs, _), check in zip(cells, checks, strict=True):
        print(json.dumps(measure(name, mode, specs, *check)), flush=True)
