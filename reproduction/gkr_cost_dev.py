"""Synthetic #92 lifecycle accounting; no timing thresholds."""
import json
from time import perf_counter_ns

from logistream.core.gkr import Store, evaluate
from reproduction.gkr_view_dev import BY_PERSON, GRID, affected, batches, day, read

ROUTES = ("demand", "full", "limited")
STEPS = ("initial", "late", "correction", "exception", "withdrawal", "rule")


def measure(route, load):
    if route not in ROUTES or load not in ("sparse", "dense"):
        raise ValueError("fixed dev cases only")
    start = perf_counter_ns()
    store = Store()
    stream = tuple(batches())
    prefix, cells = (), {}
    rows = []
    queries = GRID if load == "dense" else tuple(
        q for q in GRID if q.entity == "p" and q.t_valid == day(3) and q.t_known == day(6))
    if route == "limited":
        index = {p: tuple(q for q in GRID if q.entity == p) for p in "pq"}
        if index != BY_PERSON:
            raise AssertionError("postings mismatch")
    ready = perf_counter_ns()
    for step, delta in enumerate(stream, 1):
        for update in (True, False):
            before = perf_counter_ns()
            if update:
                for record in delta:
                    store.append(record)
            appended = perf_counter_ns()
            old = prefix, cells
            dirty = ()
            if update:
                if route != "demand":
                    if route == "limited" and cells:
                        dirty = affected(prefix, delta)
                        cells = dict(cells)
                    else:
                        dirty = set(GRID)
                        cells = {}
                    for q in GRID:
                        if q in dirty:
                            cells[q] = evaluate(store, q)
                prefix = tuple(store.log)
            maintained = perf_counter_ns()
            if route == "demand":
                answers = {q: evaluate(store, q) for q in queries}
            else:
                view = prefix, cells
                answers = {q: read(view, prefix, q) for q in queries}
            served = perf_counter_ns()
            ref = Store()
            for batch in stream[:step]:
                for record in batch:
                    ref.append(record)
            if ref.log != store.log or answers != {q: evaluate(ref, q) for q in queries}:
                raise AssertionError("history or answer mismatch")
            stale = 0
            if update and old[1]:
                for q in queries:
                    if read(old, prefix, q) is not None:
                        raise AssertionError("old generation accepted")
                    stale += 1
            checked = perf_counter_ns()
            rows.append(dict(step=step, phase=STEPS[step - 1] if update else "reread",
                             appended=len(delta) if update else 0, history=len(store.log),
                             queries=len(queries), unknown=sum(a.status == "UNKNOWN" for a in answers.values()),
                             stale_rejected=stale, check_evals=len(queries),
                             route_evals=len(dirty) + (len(queries) if route == "demand" else 0),
                             ns=dict(append=appended - before, maintain=maintained - appended,
                                     query=served - maintained, check=checked - served)))
    total = perf_counter_ns() - start
    setup = ready - start
    other = total - setup - sum(sum(row["ns"].values()) for row in rows)
    return dict(route=route, load=load, setup_ns=setup, other_ns=other, total_ns=total, rows=rows)


if __name__ == "__main__":
    print(json.dumps([measure(r, load) for load in ("sparse", "dense") for r in ROUTES]))
