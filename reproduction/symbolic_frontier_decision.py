"""Apply the rules fixed in docs/symbolic-frontier-protocol.md (#588).

Inputs are the time rows and the memory rows of reproduction.symbolic_frontier.
Durable rows (H-A3) are summarized without status. ``choose_l`` applies the
rule that selects L from the #505 result before any #588 data exist.
"""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys

from reproduction import symbolic_sources, unified_audit as ua
from reproduction.symbolic_frontier import (REFERENCES, REPEATS, REQUIRED, RSS_REPEATS, SEEDS,
                                           TIMEOUT_NS)
from reproduction.unified_audit_decision import SINGLES, cost

DOMINATE_TIME = 0.95
DOMINATE_MEMORY = 1.02  # measurement band, used against L
RSS_SPREAD = 0.05
AA = 0.02
LOSS = 1.05
COMPARATORS = ("D", "B1c", "B2c", "B3c")


def choose_l(decision, rows):
    """#505 SUPPORTED -> PVRFX. Otherwise the single configuration whose
    per-graph median time over conditions has the smallest median over graphs,
    ties broken by the order of SINGLES. None if #505 is INVALID."""
    if decision["status"] == "INVALID":
        return None
    if decision["status"] == "SUPPORTED":
        return ua.FULL
    graphs = sorted({r["graph"] for r in rows if r["graph"] != "synthetic"})

    def score(name):
        return median(median(cost(r["configs"][name], False) for r in rows if r["graph"] == g)
                      for g in graphs)
    scores = {name: score(name) for name in SINGLES}
    best = min(scores.values())
    return next(name for name in SINGLES if scores[name] == best)


def pinned_l():
    """L from the pinned #505 result, after checking every pinned hash."""
    source = symbolic_sources.L_SOURCE
    if source is None:
        raise ValueError("the #505 result that fixes L is not pinned yet")
    files = [source["decision"], *source["rows"]]
    for path, digest in files:
        if sha256(Path(path).read_bytes()).hexdigest() != digest:
            raise ValueError("pinned #505 file changed: " + path)
    decision = json.loads(Path(source["decision"][0]).read_text(encoding="utf8"))
    rows = [json.loads(line) for path, _ in source["rows"]
            for line in Path(path).read_text(encoding="utf8").splitlines()]
    chosen = choose_l(decision, rows)
    if chosen is None:
        raise ValueError("#505 is INVALID: this study does not run")
    return chosen


def failures(cell):
    """Wrong answers: disagreement, a valid answer rejected, a forgery accepted.
    Only these make L INVALID."""
    c = cell["check"]
    return c["wrong"] + c["rejected_valid"] + c["accepted_forged"] + (not cell["ok"])


def execution(cell):
    """Runs that could not be measured: exceptions and time-outs. Uncovered, not wrong."""
    return cell["check"]["errors"] + cell.get("errors", 0) + cell["timeout"]


def covered(cell):
    """Measured completely, correctly and in time."""
    return (cell is not None and not failures(cell) and not execution(cell)
            and len(cell["times_ns"]) == REPEATS and None not in cell["times_ns"]
            and cell["check"]["questions"] == ua.VERSIONS * ua.QUESTIONS)


def total(cell):
    return median(sum(t) for t in cell["times_ns"])


def peak(samples):
    """Median peak RSS and whether the repeats are usable and agree within the band.
    A sample counts only if its run verified and finished within the time limit."""
    if (samples is None or len(samples) != RSS_REPEATS
            or any(x is None or x["error"] or x["ok"] is not True or x["elapsed_ns"] > TIMEOUT_NS
                   for x in samples)):
        return None, False
    values = [x["peak"] for x in samples]
    m = median(values)
    return m, (max(values) - min(values)) <= RSS_SPREAD * m


SAME_EVERYWHERE = ("commit", "dirty", "confirm", "l", "python", "machine")
FIELDS = dict(commit=str, dirty=bool, confirm=bool, l=str, python=str, machine=str, platform=str)


def check_environments(rows, expected_l):
    """One commit, L, interpreter and machine for every row; one platform per graph.
    Every field must be present, of its type and, for text, not empty."""
    if not rows:
        raise ValueError("no rows")
    envs = [r.get("environment") for r in rows]
    for e in envs:
        if type(e) is not dict:
            raise ValueError("row without an environment")
        for key, kind in FIELDS.items():
            if type(e.get(key)) is not kind or (kind is str and not e[key].strip()):
                raise ValueError("environment field missing or malformed: " + key)
        if e["l"] not in ua.CONFIGS:
            raise ValueError("unknown L in the environment")
    for key in SAME_EVERYWHERE:
        if len({json.dumps(e.get(key)) for e in envs}) != 1:
            raise ValueError("rows differ in " + key)
    for g in {r["graph"] for r in rows}:
        if len({r["environment"]["platform"] for r in rows if r["graph"] == g}) != 1:
            raise ValueError("graph measured on more than one platform: " + g)
    if expected_l is not None and envs[0]["l"] != expected_l:
        raise ValueError("rows measured another L than the pinned choice")
    return envs[0]


def decide(time_rows, memory_rows, graphs, *, expected_l=None, confirm=True):
    if confirm and len(graphs) < 3:
        raise ValueError("fewer than three public graphs")
    if confirm and expected_l is None:
        raise ValueError("the confirmatory decision needs the pinned L")
    if any(r.get("mode", "time") != "time" for r in time_rows) or any(
            r.get("mode", "memory") != "memory" for r in memory_rows):
        raise ValueError("rows of the wrong mode")
    environment = check_environments(time_rows + memory_rows, expected_l)
    seeds = SEEDS if confirm else (0,)
    wanted = {(g, k, s, b) for g in graphs for k in ua.KINDS for s in seeds for b in ua.BUDGETS}
    # Synthetic rows count for correctness (rule 1) and regressions, never for cells.
    times = {(r["graph"], r["kind"], r["seed"], r["budget"]): r for r in time_rows}
    rss = {(r["graph"], r["kind"], r["seed"], r["budget"]): r for r in memory_rows}
    if len(times) != len(time_rows) or len(rss) != len(memory_rows):
        raise ValueError("duplicate conditions")
    if confirm and (environment["dirty"] or not environment["confirm"]):
        raise ValueError("not a confirmatory run")
    # Rule 1 first: any correctness failure of L invalidates everything.
    # A verification failure of L seen in a memory run counts as well; an
    # exception there is an execution failure and only leaves cells uncovered.
    l_failures = sum(failures(r["routes"][n]) for r in time_rows for n in ("L", "L/again")
                     if n in r["routes"])
    l_failures += sum(1 for r in memory_rows for n in ("L", "L/again")
                      for x in r["rss"].get(n) or () if x is not None and not x["error"]
                      and x["ok"] is False)
    result = dict(environment=environment, l_failures=l_failures,
                  failures={n: sum(failures(r["routes"][n]) for r in time_rows if n in r["routes"])
                            for n in (*REQUIRED, *REFERENCES)})
    if l_failures:
        return dict(result, status="INVALID")
    cells, aa_off = {}, []
    for g in graphs:
        for k in ua.KINDS:
            for b in ua.BUDGETS:
                cells[f"{g}/{k}/{b}"] = cell = _cell(g, k, b, seeds, times, rss)
                if cell.get("aa") is not None and abs(cell["aa"] - 1) > AA:
                    aa_off.append(f"{g}/{k}/{b}")
    # Synthetic workloads are required in the time rows: every condition, every
    # required route covered. They never enter a cell, but a gap is UNRESOLVED.
    synthetic = []
    for k in ua.SYNTHETIC:
        for b in ua.BUDGETS:
            row = times.get(("synthetic", k, 0, b))
            if row is None:
                synthetic.append(f"synthetic/{k}/{b}: missing")
            else:
                synthetic += [f"synthetic/{k}/{b}: {n} not covered" for n in REQUIRED
                              if not covered(row["routes"].get(n))]
    missing = sorted(set(wanted) - set(times) | set(wanted) - set(rss))
    undecidable = sorted(c for c, v in cells.items() if v["state"] == "undecidable")
    dominated = sorted(c for c, v in cells.items() if v["state"] == "dominated")
    if aa_off or synthetic:
        status = "UNRESOLVED"  # Rule 6, or the required synthetic rows are incomplete.
    elif not undecidable and not dominated:
        status = "SUPPORTED"
    elif not undecidable and len(dominated) == len(cells):
        status = "REFUTED"
    else:
        status = "UNRESOLVED"
    return dict(result, status=status, cells=cells, dominated=dominated,
                undecidable=undecidable, aa_out_of_band=aa_off, synthetic_gaps=synthetic,
                missing=["/".join(map(str, m)) for m in missing],
                regressions=_regressions(times))


def _cell(g, k, b, seeds, times, rss):
    per_seed, reasons = [], []
    for s in seeds:
        key = g, k, s, b
        row, mem = times.get(key), rss.get(key)
        if row is None or mem is None:
            reasons.append(f"seed {s}: missing")
            continue
        entry = {}
        for name in REQUIRED:
            cell = row["routes"].get(name)
            m, steady = peak(mem["rss"].get(name))
            if not covered(cell):
                reasons.append(f"seed {s}: {name} not covered")
            elif m is None or not steady:
                reasons.append(f"seed {s}: {name} memory not comparable")
            else:
                entry[name] = (total(cell), m)
        refs = [total(row["routes"][n]) for n in REFERENCES if covered(row["routes"].get(n))]
        entry["fastest_reference"] = min(refs) if len(refs) == len(REFERENCES) else None
        per_seed.append(entry)
    if reasons:
        return dict(state="undecidable", reasons=reasons)
    t = {n: median(e[n][0] for e in per_seed) for n in REQUIRED}
    m = {n: median(e[n][1] for e in per_seed) for n in REQUIRED}
    by = [c for c in COMPARATORS
          if t[c] <= DOMINATE_TIME * t["L"] and m[c] <= DOMINATE_MEMORY * m["L"]]
    refs = [e["fastest_reference"] for e in per_seed]
    return dict(state="dominated" if by else "not dominated", by=by,
                time_over_l={c: t[c] / t["L"] for c in COMPARATORS},
                memory_over_l={c: m[c] / m["L"] for c in COMPARATORS},
                aa=t["L/again"] / t["L"],
                proof_overhead=t["L"] / median(refs) if None not in refs else None)


def _regressions(times):
    """Conditions where L takes 1.05 times or more of some comparator."""
    found = []
    for (g, k, s, b), row in sorted(times.items(), key=lambda x: tuple(map(str, x[0]))):
        l = row["routes"].get("L")
        if not covered(l):
            continue
        for c in COMPARATORS:
            if covered(row["routes"].get(c)) and total(l) >= LOSS * total(row["routes"][c]):
                found.append(dict(condition=f"{g}/{k}/{s}/{b}", comparator=c,
                                  ratio=total(l) / total(row["routes"][c])))
    return found


def durable_summary(rows):
    """H-A3: numbers only, normal restart only."""
    return {f'{r["graph"]}/{r["kind"]}/{r["seed"]}/{r["budget"]}': r["durable"] for r in rows}


if __name__ == "__main__":
    args = sys.argv[1:]
    load = lambda names: [json.loads(line) for name in names
                          for line in Path(name).read_text(encoding="utf8").splitlines()]
    if args[:1] == ["--choose"]:  # #505 decision.json, then its time rows
        chosen = choose_l(json.loads(Path(args[1]).read_text(encoding="utf8")), load(args[2:]))
        if chosen is None:
            raise SystemExit("#505 is INVALID: this study does not run")
        print(chosen)
        raise SystemExit
    split = args.index("--memory")
    time_rows, memory_rows = load(args[:split]), load(args[split + 1:])
    # Every pinned graph gets cells, so a graph without rows is undecidable.
    graphs = sorted(symbolic_sources.SOURCES)
    print(json.dumps(decide(time_rows, memory_rows, graphs, expected_l=pinned_l()),
                     indent=1, sort_keys=True))
