"""Measure L, D and the ordinary symbolic routes on the same revisions (#588).

Protocol: docs/symbolic-frontier-protocol.md. Synthetic data by default. The
confirmatory graphs need --confirm, pinned sources in symbolic_sources, the
L chosen from the #505 result, a clean checkout, and are run once.

Workloads, the produce-and-audit loop of L and D, and the four forgeries are
those of reproduction.unified_audit, so both studies measure the same thing.
"""
import argparse
from dataclasses import dataclass
import gc
from hashlib import sha256
import json
from pathlib import Path
import pickle
import platform
from random import Random
import subprocess
import sys
import tempfile
from time import perf_counter_ns as clock

from logistream.experiments.indexed_memory import IndexedMemory
from logistream.experiments.symbolic_baselines import (
    ClosureRoute, CommonVerifier, RawLog, SQLiteRoute, SearchRoute, Verdict, restore)
from reproduction import symbolic_sources, unified_audit as ua

REPEATS = 9
RSS_REPEATS = 3
SEEDS = (1061, 1062, 1063)
DEV_SEEDS = (0,)
TIMEOUT_NS = 600 * 10**9  # one run of one route on one condition
BASELINES = {"B1": SearchRoute, "B2": SQLiteRoute, "B3": ClosureRoute}
REQUIRED = ("L", "L/again", "D", "B1c", "B2c", "B3c")
REFERENCES = ("B1", "B2", "B3")


@dataclass(frozen=True)
class Route:
    name: str
    config: object = None  # an unified_audit.Config for L, its A/A copy and D
    make: object = None  # a symbolic_baselines route class
    proofs: bool = True


def routes(l_name):
    table = {"L": Route("L", ua.CONFIGS[l_name]), "L/again": Route("L/again", ua.CONFIGS[l_name]),
             "D": Route("D", ua.CONFIGS["ref/IncrementalAudit"])}
    for name, make in BASELINES.items():
        table[name + "c"] = Route(name + "c", make=make)
        table[name] = Route(name, make=make, proofs=False)
    return table


def _baseline(route, history, work):
    """Nanoseconds [first produce, first audit, later produce, later audit]."""
    times = [0, 0, 0, 0]
    ok = True
    start = clock()
    producer = route.make(proofs=route.proofs)
    verifier = CommonVerifier() if route.proofs else None
    lo, base = 0, bytes(32)
    for i, (end, tip, updates, claims) in enumerate(work):
        for slot, fact in updates:
            producer.update(slot, fact)
        answers = [(q, producer.ask(*q)) for q, _ in claims]
        middle = clock()
        if verifier is not None:
            ok = verifier.advance(base, history[lo:end], tip) and verifier.verify(tip, answers) and ok
        else:
            ok = producer.tip == tip and ok
        lo, base = end, tip
        stop = clock()
        k = 2 if i else 0
        times[k] += middle - start
        times[k + 1] += stop - middle
        start = stop
    return times, ok


def run(route, history, work, budget):
    if route.config is not None:
        times, ok, _ = ua.run(route.config, history, work, budget)
        return times, ok
    return _baseline(route, history, work)


def outcome(answer):
    if type(answer) is Verdict:
        return answer.reachable, answer.objection is not None
    return bool(answer.path), answer.objection is not None


def check(route, history, work, budget):
    """Untimed. Counts as in unified_audit.check; a forgery that is still a
    valid proof of the right outcome is counted apart and never as accepted."""
    if route.config is not None:
        return dict(ua.check(route.config, history, work, budget), still_valid=0)
    result = dict(questions=0, wrong=0, rejected_valid=0, forged=0, accepted_forged=0,
                  still_valid=0, errors=0)
    producer = route.make(proofs=route.proofs)
    verifier = CommonVerifier() if route.proofs else None
    reference = IndexedMemory()  # independent of both, for validity of forgeries
    lo, base, old = 0, bytes(32), bytes(32)
    for end, tip, updates, claims in work:
        try:
            for slot, fact in updates:
                producer.update(slot, fact)
                reference.update(slot, fact)
            answers = [producer.ask(*q) for q, _ in claims]
            result["questions"] += len(claims)
            result["wrong"] += sum(outcome(a) != outcome(e) or a.tip != tip
                                   for a, (_, e) in zip(answers, claims, strict=True))
            if verifier is None:
                continue
            if not verifier.advance(base, history[lo:end], tip):
                result["errors"] += 1
                break
            pairs = [(q, a) for (q, _), a in zip(claims, answers)]
            if not verifier.verify(tip, pairs):
                result["rejected_valid"] += 1
            for (q, expected), answer in zip(claims, answers):
                for bad in ua.forge(answer, old):
                    result["forged"] += 1
                    valid = outcome(bad) == outcome(expected) and reference.check_evidence(bad, q)
                    if verifier.verify(tip, [(q, bad)]):
                        result["still_valid" if valid else "accepted_forged"] += 1
        except Exception:  # Any failure disqualifies, whatever its type.
            result["errors"] += 1
            break
        lo, base, old = end, tip, tip
    return result


def measure(table, history, work, budget, label):
    # ok: every verification accepted the route's own answers (a correctness
    # result). errors and timeout: the run could not be measured (not correctness).
    cells = {name: dict(times_ns=[], ok=True, errors=0, timeout=False) for name in table}
    gc.collect()
    gc.freeze()  # Keep the shared inputs out of every collection.
    try:
        for rep in range(REPEATS):
            order = list(table)
            Random(f"{label}/{rep}").shuffle(order)
            for name in order:
                gc.collect()
                cell = cells[name]
                try:
                    times, ok = run(table[name], history, work, budget)
                except Exception:  # An execution failure, not a wrong answer.
                    times, ok = None, True
                    cell["errors"] += 1
                cell["times_ns"].append(times)
                cell["ok"] &= ok
                cell["timeout"] |= times is not None and sum(times) > TIMEOUT_NS
        for name, cell in cells.items():
            cell["check"] = check(table[name], history, work, budget)
    finally:
        gc.unfreeze()
    return cells


def durable(route, history, work, budget, directory):
    """H-A3, normal restart only: write each version durably, stop, restore.

    Not a crash-recovery test. The raw log and the SQLite table commit
    separately, so a crash between the two is not covered.
    """
    directory = Path(directory)
    log_path, db = directory / "ledger.log", str(directory / "edges.sqlite")
    sqlite = route.make is SQLiteRoute
    make = (lambda **k: SQLiteRoute(db, proofs=route.proofs, **k)) if sqlite else (
        lambda **k: route.make(proofs=route.proofs) if route.make else ua.PRODUCERS[route.config.producer]())
    producer, log, lo, write = make(), RawLog(log_path), 0, 0
    for end, tip, updates, claims in work:
        for slot, fact in updates:
            producer.update(slot, fact)
        start = clock()
        log.append(history[lo:end])
        if route.make:
            producer.commit()
        log.flush()
        write += clock() - start
        lo = end
    log.close()
    last = work[-1]
    expected = [producer.ask(*q) for q, _ in last[3]]
    if sqlite:
        producer.close()
    start = clock()
    again = restore(make(resume=True) if sqlite else make(), RawLog.load(log_path))
    first = again.ask(*last[3][0][0])
    restart = clock() - start
    same = again.tip == last[1] and [first] + [again.ask(*q) for q, _ in last[3][1:]] == expected
    if route.config is not None:  # L and D also rebuild their verifier.
        start = clock()
        verifier = ua.Verifier(route.config, budget, history)
        same = verifier.advance(last[0], last[1]) and same
        restart += clock() - start
    size = log_path.stat().st_size + (Path(db).stat().st_size if sqlite else 0)
    return dict(write_ns=write, restart_ns=restart, bytes=size, same=same)


def memory_child(path, budget, l_name, name):
    with open(path, "rb") as f:
        history, work = pickle.load(f)
    gc.collect()
    Path("/proc/self/clear_refs").write_text("5")  # Reset the peak resident size.
    before = ua.peak_resident()
    start = clock()
    try:
        _, ok = run(routes(l_name)[name], history, work, budget)
        error = False
    except Exception:  # An execution failure; ok is then unknown.
        ok, error = None, True
    elapsed = clock() - start
    return dict(before=before, peak=ua.peak_resident(), ok=ok, error=error, elapsed_ns=elapsed)


def memory(history, work, budget, l_name):
    """RSS_REPEATS fresh processes per required route, one at a time."""
    found = {name: [] for name in REQUIRED}
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "inputs"
        path.write_bytes(pickle.dumps((history, work)))
        for rep in range(RSS_REPEATS):
            order = list(REQUIRED)
            Random(f"rss/{rep}").shuffle(order)
            for name in order:
                command = (sys.executable, "-m", "reproduction.symbolic_frontier", "--child",
                           str(path), str(budget), l_name, name)
                done = subprocess.run(command, stdout=subprocess.PIPE, text=True)
                found[name].append(json.loads(done.stdout) if done.returncode == 0 else None)
    return found


def graphs(confirm):
    return tuple(symbolic_sources.SOURCES) if confirm else ()


def inputs(graph, kind, seed, confirm):
    if graph == "synthetic":
        return ua.decode(*ua.SYNTHETIC[kind]())
    before, after = symbolic_sources.load(graph)
    return ua.workload(before, after, seed, kind)


def plan(graph, confirm):
    if graph == "synthetic":
        return [(kind, 0, b) for kind in ua.SYNTHETIC for b in ua.BUDGETS]
    seeds = SEEDS if confirm else DEV_SEEDS
    return [(kind, seed, b) for seed in seeds for kind in ua.KINDS for b in ua.BUDGETS]


def environment(confirm, l_name):
    git = lambda *a: subprocess.run(("git", *a), capture_output=True, text=True, check=True).stdout.strip()
    dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    if confirm and dirty:
        raise SystemExit("the confirmatory run needs a clean checkout")
    return dict(commit=git("rev-parse", "HEAD"), dirty=dirty, confirm=confirm, l=l_name,
                python=sys.version.split()[0], platform=platform.platform(), machine=machine())


def machine():
    """A hash that differs between machines: machine-id, CPU model and memory size."""
    parts = []
    for path, prefix in (("/etc/machine-id", ""), ("/proc/cpuinfo", "model name"),
                         ("/proc/meminfo", "MemTotal")):
        try:
            text = Path(path).read_text()
        except OSError:
            parts.append("?")
            continue
        lines = [x for x in text.splitlines() if x.startswith(prefix)]
        parts.append(lines[0] if lines else "?")
    return sha256("\n".join(parts).encode()).hexdigest()[:16]


def main():
    if sys.argv[1:2] == ["--child"]:
        path, budget, l_name, name = sys.argv[2:]
        print(json.dumps(memory_child(path, int(budget), l_name, name)))
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("graph")
    parser.add_argument("output", type=Path)
    parser.add_argument("--l", default=ua.FULL, help="the #505 configuration chosen as L")
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--mode", choices=("time", "memory", "durable"), default="time")
    args = parser.parse_args()
    if args.l not in ua.CONFIGS:
        parser.error("unknown configuration")
    if args.confirm:
        from reproduction.symbolic_frontier_decision import pinned_l
        try:
            chosen = pinned_l()
        except ValueError as error:
            parser.error(str(error))
        if args.l != chosen:
            parser.error(f"--l must be {chosen}, the choice fixed from the #505 result")
    if args.confirm and len(symbolic_sources.SOURCES) < 3:
        parser.error("fewer than three pinned public graphs")
    if args.graph != "synthetic" and args.graph not in graphs(args.confirm):
        parser.error("unknown graph for this mode")
    env = environment(args.confirm, args.l)
    done = set()
    if args.output.exists():
        # Resume only whole conditions written in the same environment. A
        # different environment means this graph is measured again from the
        # start, so refuse rather than mix (protocol: one environment per graph).
        text = args.output.read_text(encoding="utf8")
        whole = text[:text.rfind("\n") + 1]
        if whole != text:
            args.output.write_text(whole, encoding="utf8", newline="\n")
        planned = set(plan(args.graph, args.confirm))
        for line in whole.splitlines():
            row = json.loads(line)
            if row["environment"] != env:
                raise SystemExit("output belongs to another environment; start this graph again")
            key = row["kind"], row["seed"], row["budget"]
            if row["graph"] != args.graph or row["mode"] != args.mode or key not in planned:
                raise SystemExit("output holds another graph, mode or condition")
            if key in done:
                raise SystemExit("output holds a condition twice")
            done.add(key)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    table = routes(args.l)
    for kind, seed, budget in plan(args.graph, args.confirm):
        if (kind, seed, budget) in done:
            continue
        history, work = inputs(args.graph, kind, seed, args.confirm)
        row = dict(environment=env, graph=args.graph, mode=args.mode, kind=kind, seed=seed,
                   budget=budget, records=len(history))
        if args.mode == "memory":
            row["rss"] = memory(history, work, budget, args.l)
        elif args.mode == "durable":
            row["durable"] = {}
            for name, route in table.items():
                with tempfile.TemporaryDirectory() as d:
                    row["durable"][name] = durable(route, history, work, budget, d)
        else:
            row["routes"] = measure(table, history, work, budget,
                                    f"{args.graph}/{kind}/{seed}/{budget}")
        with args.output.open("a", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(row) + "\n")
        print(args.graph, kind, seed, budget, flush=True)


if __name__ == "__main__":
    main()
