"""Apply the rules fixed in docs/evidence-cost-protocol.md to raw rows."""
import json
from pathlib import Path
from statistics import median
import sys

from reproduction.evidence_cost import ARMS, CONDITIONS, CONFIRM_SEEDS, REPEATS, TURNS

OURS = "incremental"
BASELINES = ("rebuild", "rebind", "cache", "closure")
GAIN, LOSS = 0.95, 1.05
AA = 0.05
KINDS = ("certain", "supported", "not_derived")
TIMES = ("setup_ns", "commit_ns", "query_ns", "teardown_ns")
CHANCE = ("evidence_ns", "assess_ns", "ask_ns", "estimate_ns")


def table(rows):
    """Rows by condition and seed, if they are exactly one complete run."""
    found = {(tuple(r["condition"]), r["seed"]): r for r in rows}
    if len(found) != len(rows) or set(found) != {(c, s) for c in CONDITIONS for s in CONFIRM_SEEDS}:
        raise ValueError("incomplete or duplicate conditions")
    environments = {json.dumps(r["environment"], sort_keys=True) for r in rows}
    if len(environments) != 1:
        raise ValueError("mixed runs")
    if not rows[0]["environment"]["confirm"] or rows[0]["environment"]["dirty"]:
        raise ValueError("not a confirmatory run")
    return found


def problems(key, check, runs):
    """Everything wrong with the answers of one condition and seed."""
    audit = check["audit"]
    if "error" in audit:
        return [audit["error"]]
    if audit["answers"] != TURNS * key[0][2] or audit["arms"] != len(ARMS):
        raise ValueError("incomplete audit")
    bad = [x["error"] for x in check["memory"].values() if "error" in x]
    if set(runs) != {*ARMS, "chance"} or any(len(v) != REPEATS for v in runs.values()):
        raise ValueError("missing repeats")
    for name, repeats in runs.items():
        for row in repeats:
            if "error" in row:
                bad.append(row["error"])
            elif name != "chance" and any(row[k] != audit[k] for k in KINDS):
                bad.append(f"{name}: answers differ from the audit")
    return bad


def dominates(time, memory):
    """Whether a baseline dominates, from our cost divided by its cost."""
    return time > GAIN and memory > GAIN and (time >= LOSS or memory >= LOSS)


def total(run):
    return sum(run[t] for t in TIMES)


def decide(checks, times):
    checks, times = table(checks), table(times)
    environment = next(iter(times.values()))["environment"]
    if environment["commit"] != next(iter(checks.values()))["environment"]["commit"]:
        raise ValueError("checks and times from different commits")
    bad = {key: problems(key, checks[key], times[key]["runs"]) for key in times}
    bad = {json.dumps(key): found for key, found in bad.items() if found}
    if bad:
        return dict(environment=environment, status="INVALID", problems=bad)
    result = {}
    for condition in CONDITIONS:
        def ratio(a, b):
            """Median of the ratios within one round, over all rounds and seeds."""
            pairs = [zip(times[condition, s]["runs"][a], times[condition, s]["runs"][b])
                     for s in CONFIRM_SEEDS]
            return median(total(x) / total(y) for pair in pairs for x, y in pair)

        def weight(b):
            cells = [checks[condition, s]["memory"] for s in CONFIRM_SEEDS]
            return median(c[OURS]["peak_bytes"] / c[b]["peak_bytes"] for c in cells)

        over = {b: dict(time=ratio(OURS, b), memory=weight(b)) for b in BASELINES}
        control = ratio("rebind-again", "rebind")
        by = sorted(b for b, x in over.items() if dominates(**x))
        if abs(control - 1) > AA:
            status = "unresolved"  # The clock cannot resolve the margin.
        else:
            status = "dominated" if by else "undominated"
        chance = {t: median(median(r[t] for r in times[condition, s]["runs"]["chance"])
                            for s in CONFIRM_SEEDS) for t in CHANCE}
        result["/".join(map(str, condition))] = dict(
            status=status, dominated_by=by, control=control, over=over, chance=chance,
            fastest=status != "unresolved" and all(x["time"] <= GAIN for x in over.values()))
    counts = {s: sum(r["status"] == s for r in result.values())
              for s in ("undominated", "dominated", "unresolved")}
    if counts["undominated"] == len(CONDITIONS):
        status = "SUPPORTED"
    elif counts["dominated"] == len(CONDITIONS):
        status = "REFUTED"
    else:
        status = "PARTIAL"
    return dict(environment=environment, status=status, counts=counts,
                fastest=sum(r["fastest"] for r in result.values()),
                adopt=[c for c, r in result.items() if r["status"] == "undominated"],
                conditions=result)


def load(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf8").splitlines()]


if __name__ == "__main__":
    print(json.dumps(decide(load(sys.argv[1]), load(sys.argv[2])), indent=1, sort_keys=True))
