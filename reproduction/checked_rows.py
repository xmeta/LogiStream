"""Release replay with shared certification. Protocol in docs/checked-rows.md."""
from dataclasses import replace
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import platform
from statistics import median
import sys
from time import perf_counter_ns as clock
import tracemalloc
from urllib.request import urlopen

from logistream.experiments.checked_rows import CachedMemory, SharedMemory
from logistream.experiments.indexed_memory import IndexedMemory
from reproduction.envo_revisions import panel
from reproduction.envo_source import load, project, SOURCES
from reproduction.revision_forest import score


PATO = (
    ("2025-02-01", "66530c3da61eb1563d48d94c03d8fc1f95d001b8",
     "73492c8b0e55fde94dbfd4a5b6ab53e1214162a0a99da66a7e0902369fd0e95b"),
    ("2025-05-14", "3c8f76d30e446a621932c84260d0a3887e73dc54",
     "cd44f0331960bd5c3eddb3e391e569d24be896bdeb4143a1276960f180d6055f"),
    ("2026-10-01", "b0bb18b5973ad684b315d838c8b8df1ed07ba58c",
     "4a50b7217dbff7cc407d994f3633df30289e5d86385768f7174e6a0d3b4b01fd"),
)
ENGINES = {"indexed": IndexedMemory, "cached": CachedMemory, "shared": SharedMemory}


def pato(directory=Path("reproduced/pato")):
    directory.mkdir(exist_ok=True, parents=True)
    names = {}
    for date, commit, digest in PATO:
        path = directory / (commit + ".json")
        if path.exists():
            data = path.read_bytes()
        else:
            url = f"https://raw.githubusercontent.com/pato-ontology/pato/{commit}/pato.json"
            with urlopen(url, timeout=60) as response:
                data = response.read()
        if sha256(data).hexdigest() != digest:
            raise ValueError("unexpected bytes " + date)
        if not path.exists():
            with path.open("xb") as f:
                f.write(data)
        graph, = json.loads(data)["graphs"]
        if graph["meta"]["version"] != f"http://purl.obolibrary.org/obo/pato/releases/{date}/pato.json":
            raise ValueError("version mismatch")
        yield project(graph, names, "http://purl.obolibrary.org/obo/PATO_")


def replay(route, stages, short, heap=False):
    times, tips = [], []
    individual = route != "shared"
    start = clock()
    m = ENGINES[route]()
    for i, (changes, qs, truth, active) in enumerate(stages):
        if i:
            start = clock()
        for change in changes:
            m.update(*change)
        update = clock() - start
        elapsed = 0
        queries = qs[:256] if short else qs
        for j in range(0, len(queries), 256):
            batch = queries[j:j + 256]
            start = clock()
            answers = []
            for q in batch:
                a = m.ask(*q)
                if individual and not m.check_evidence(a, q):
                    raise ValueError("invalid witness")
                answers.append(a)
            elapsed += clock() - start
            if not heap:
                for q, a in zip(batch, answers, strict=True):
                    if a.query != q or a.tip != m.tip:
                        raise ValueError("wrong binding")
                    score(active, q, a, (q in truth, False))
        times.append([update, elapsed])
        tips.append(m.tip.hex())
    if heap:
        return tracemalloc.get_traced_memory()[1]
    return dict(ns=sum(map(sum, times)), times=times, tips=tips)


def audit(route, stages):
    m = ENGINES[route]()
    previous = set()
    positives = lost = accepted = 0
    for changes, queries, truth, active in stages:
        stale = [m.ask(*q) for q in sorted(previous - truth)]
        for a in stale:
            if not a.path or not m.check_evidence(a, a.query):
                raise ValueError("invalid probe")
        for change in changes:
            m.update(*change)
        for a in stale:
            if (m.check_evidence(a, a.query)
                    or m.check_evidence(replace(a, tip=m.tip), a.query)):
                raise ValueError("stale proof")
        lost += len(stale)
        for q in queries:
            if q in truth:
                a = m.ask(*q)
                score(active, q, a, (True, False))
                if not m.check_evidence(a, q):
                    raise ValueError("invalid positive")
                positives += 1
                accepted += m.check_evidence(replace(a, path=()), q)
        previous = truth
    if route == "shared" and accepted:
        raise ValueError("accepted omission")
    return dict(positive=positives, empty_accepted=accepted, lost=lost)


def measure(stages, short):
    runs = {r: [] for r in ENGINES}
    peaks = {}
    for order in permutations(ENGINES):
        for route in order:
            trial = replay(route, stages, short)
            if trial["tips"] != (runs["indexed"] or [trial])[0]["tips"]:
                raise ValueError("history mismatch")
            runs[route].append(trial)
    for route in ENGINES:
        tracemalloc.start()
        try:
            peaks[route] = replay(route, stages, short, True)
        finally:
            tracemalloc.stop()
    return dict(runs=runs, peaks=peaks)


def study():
    data = dict(python=sys.version, platform=platform.platform())
    for name, source, loader in (("envo", SOURCES, load), ("pato", PATO, pato)):
        stages, rows = panel(list(loader()))
        data[name] = dict(sources=source, rows=rows, short=measure(stages, True),
                          full=measure(stages, False),
                          audit={r: audit(r, stages) for r in ENGINES})
        print(name, flush=True)
    return data


def report(data):
    for name in ("envo", "pato"):
        d = data[name]
        print(name, sum(r["questions"] for r in d["rows"]), d["audit"])
        for mode in ("short", "full"):
            cell = d[mode]
            times = [[t["ns"] for t in cell["runs"][r]] for r in ENGINES]
            peaks = [cell["peaks"][r] for r in ENGINES]
            ratios = [s / (i if mode == "short" else min(i, c))
                      for i, c, s in zip(*times, strict=True)]
            print(mode, [round(median(t) / 1e6, 2) for t in times],
                  [round(p / 2**20, 2) for p in peaks],
                  [round(x, 3) for x in ratios], "heap ratio", round(peaks[2] / peaks[0], 3))


if __name__ == "__main__":
    if sys.argv[1] == "summary":
        report(json.loads(Path(sys.argv[2]).read_bytes()))
    else:
        out = Path(sys.argv[1])
        out.parent.mkdir(exist_ok=True, parents=True)
        if out.exists():
            raise FileExistsError(out)
        data = study()
        with out.open("x", encoding="utf8", newline="\n") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        report(data)