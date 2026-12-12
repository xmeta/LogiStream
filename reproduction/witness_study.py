"""Paired cold-snapshot comparison. No model, GPU or external data."""
from itertools import product
import json
from pathlib import Path
import platform
import random
import sys
from time import perf_counter_ns

import numpy as np

from logistream.core.ledger import DOMAIN, RULES, Record, solve
from logistream.core.semantic_core import PreparedRules, Snapshot
from logistream.core.witness import solve_witness
from logistream.experiments.integration import reconstruct, scenario
from reproduction.learning_pilot import git


def graph_cases():
    pairs = list(product(DOMAIN, repeat=2))
    rng = random.Random(20261214)
    for name, edges in (
        ("empty", []),
        ("ring", list(zip(DOMAIN, DOMAIN[1:] + DOMAIN[:1]))),
        ("sparse", rng.sample(pairs, 10)),
        ("dense", rng.sample(pairs, 54)),
        ("disconnected", list(product(DOMAIN[:4], repeat=2)) + list(product(DOMAIN[4:], repeat=2))),
        ("withdrawn", rng.sample(pairs, 24)),
    ):
        rows = []
        for a, b in edges:
            raw = f"parent({a},{b})"
            rows.append(Record(raw, "graph", len(rows)))
            rows.append(Record(raw, "owner", len(rows), "ADMIT", len(rows)))
        if name == "withdrawn":
            for i in range(0, 48, 4):
                rows.append(Record(rows[i].raw, "owner", len(rows), "RETRACT", i + 1))
        for x, y in pairs:
            yield name, rows, f"ancestor({x},{y})"


def oracle(events, text):
    # Boolean matrix powers from the intended record history.
    active = set()
    for row in events:
        if row.status == "ADMIT":
            active.add(row.ref)
        elif row.status == "RETRACT":
            active.remove(row.ref)
    relation = np.zeros((8, 8), dtype=bool)
    for ref in active:
        x, y = events[ref-1].raw[7:-1].split(",")
        relation[DOMAIN.index(x), DOMAIN.index(y)] = True
    query = tuple(DOMAIN.index(x) for x in text[9:-1].split(","))
    power = relation
    for length in range(1, 9):
        if power[query]:
            return length
        power = power @ relation
    return 0


def timed(route, records, text):
    start = perf_counter_ns()
    snap, tip = reconstruct(records)
    result = route(snap, tip, text)
    verified = result.recheck(snap, tip, text)
    elapsed = perf_counter_ns() - start
    return [elapsed, result.status, verified, len(result.proof), result.attempts, result.checks]


def summarize(rows):
    groups = {}
    for group, records, text in cases():
        groups[group, text] = oracle(records, text)
    if len(rows) != len(groups) or {(r["group"], r["query"]) for r in rows} != set(groups):
        raise ValueError("incomplete or duplicated sweep")
    for row in rows:
        length = groups[row["group"], row["query"]]
        for route in ("scan", "witness"):
            ns, status, checked, nodes, attempts, checks = row[route]
            if (any(type(x) is not int or x < 0 for x in (ns, nodes, attempts, checks))
                    or not ns or status != ("VERIFIED" if length else "NONDERIVED")
                    or checked is not bool(length) or (route == "witness" and nodes != 2 * length)):
                raise ValueError("invalid result")
    report = {}
    for suite in ("pilot", "graphs"):
        subset = [r for r in rows if r["group"].startswith("pilot") == (suite == "pilot")]
        report[suite] = {}
        for route in ("scan", "witness"):
            times = [r[route][0] / 1e6 for r in subset]
            report[suite][route] = dict(ms=np.percentile(times, [50, 95]).tolist(),
                                         nodes=sum(r[route][3] for r in subset))
    return report


def cases():
    for seed in range(20):
        yield f"pilot-{seed}", *scenario(seed)
    yield from graph_cases()


def run(path):
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    routes = [("scan", solve), ("witness", solve_witness)]
    start = perf_counter_ns()
    prepared = PreparedRules(RULES)
    build_ns = perf_counter_ns() - start
    rows = []
    for group, events, text in cases():
        snap, _ = reconstruct(events)
        if snap.identity != Snapshot(snap.version, snap.facts, snap.rules).identity:
            raise ValueError("prepared identity changed")
        row = dict(group=group, query=text)
        for name, route in routes:
            row[name] = timed(route, events, text)
        routes.reverse()
        rows.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as out:
        json.dump(dict(head=git("rev-parse", "HEAD"), python=sys.version,
                       build_ns=build_ns, suffix_bytes=len(prepared.suffix),
                       cpu=platform.processor(), rows=rows), out, indent=1)
    print(summarize(rows))


if __name__ == "__main__":
    run(Path(sys.argv[1]))
