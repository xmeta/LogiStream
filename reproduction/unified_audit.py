"""Produce and audit the same revisions with each component on, off or swapped.

Protocol: docs/unified-audit-protocol.md. Development data by default. The
confirmatory graphs need --confirm, a clean checkout and are run once.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import gc
from itertools import product
import json
from pathlib import Path
import pickle
import platform
from random import Random
import subprocess
import sys
import tempfile
from time import perf_counter_ns as clock
import tracemalloc

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.reachability_audit import verify_batch
from logistream.experiments.reachability_shortcuts import Gate, RowFirst
from logistream.experiments.unified_audit import UnifiedAudit
from logistream.experiments.versioned_rows import SparseSupports
from reproduction import unseen_ontologies
from reproduction.branch_suffix import forks
from reproduction.proof_budget import chain
from reproduction.release_delta import load as envo, oracle, pato, stream
from reproduction.revision_forest import score
from reproduction.shared_suffix import synthetic

VERSIONS = 48
QUESTIONS = 32  # per version, in public and synthetic workloads alike
FORGERIES = 4  # per checked question
BUDGETS = (8192, 32768)
KINDS = ("moving", "fixed", "mixed", "ancestor")
REPEATS = 9
GENESIS_REPEATS = (0, 4)  # Full replay is some twenty times slower, so two suffice.
CONFIRM_SEEDS = (1051, 1052, 1053)
DEV_SEEDS = (1041,)
DEV = {"envo": envo, "pato": pato}
SYNTHETIC = {"chain": lambda: chain(False), "fork": lambda: forks("stable"),
             "shared": lambda: synthetic("stable"), "separate": lambda: synthetic("separate")}
PRODUCERS = {"sparse": SparseSupports, "gate": Gate, "rowfirst": RowFirst}
FULL = "PVRFX"


@dataclass(frozen=True)
class Config:
    producer: str = "sparse"
    incremental: bool = False  # V. Otherwise replay from genesis at every version
    retention: str = "flush"
    form: str = "flat"
    sharing: str = "none"
    published: str = ""  # an unmodified earlier verifier in place of UnifiedAudit


def letters(on):
    """P producer shortcut, V incremental ledger, R retention, F format, X sharing."""
    return Config("rowfirst" if "P" in on else "sparse", "V" in on,
                  "lru" if "R" in on else "flush", "compact" if "F" in on else "flat",
                  "single" if "X" in on else "none")


def configurations():
    # Retention across versions needs V, so genesis cells have no R.
    names = ["0", "P", "F", "X", "PFX"]
    names += ["".join(c for c, use in zip("PVRFX", bits) if use)
              for bits in product((0, 1), repeat=5) if bits[1]]
    table = {n: letters(n) for n in names}
    # Published alternatives: once in the smallest cell, once in the full one.
    for name in ("demand", "grace", "auto", "repeat", "gds"):
        table["VR/" + name] = replace(letters("VR"), retention=name)
        table[FULL + "/" + name] = replace(letters(FULL), retention=name)
    for small, field, values in (("PV", "producer", ("gate",)), ("VF", "form", ("prefix",)),
                                 ("VX", "sharing", ("binary", "repeatfork"))):
        for value in values:
            table[f"{small}/{value}"] = replace(letters(small), **{field: value})
            table[f"{FULL}/{value}"] = replace(letters(FULL), **{field: value})
    table[FULL + "/again"] = letters(FULL)  # A/A control
    table["ref/verify_batch"] = Config(published="verify_batch")
    table["ref/IncrementalAudit"] = Config(incremental=True, published="IncrementalAudit")
    return table


CONFIGS = configurations()


def decode(history, stages):
    """(end, tip, updates, claims). Claims were already scored by the oracle."""
    work = []
    for lo, hi, tip, claims in stages:
        updates = []
        for raw in history[lo:hi]:
            slot, fact = json.loads(raw)
            updates.append((slot, None if fact is None else tuple(fact)))
        work.append((hi, tip, updates, claims))
    return history, work


def workload(before, after, seed, kind):
    initial, batches = stream(before, after, seed)
    if len(batches) < VERSIONS:
        raise ValueError("too few changes")
    # stream() lists every withdrawal before any addition. Mix them, so that the
    # measured versions contain both.
    Random(f"order/{seed}").shuffle(batches)
    first = len(batches) - VERSIONS
    rng = Random(seed)
    pool = rng.sample(sorted(set(before[0]) | set(after[0])), 93)
    m = SparseSupports()
    for slot, fact in enumerate(initial):
        m.update(slot, fact)
    items, stages, lo = [], [], 0
    for i, (slot, fact, queries) in enumerate(batches):
        m.update(slot, fact)
        if i < first:
            items.append((slot, fact, []))
            continue
        i -= first
        period = {"moving": 0, "fixed": 1}.get(kind, (0, 1, 2, 3, 0, 1)[i // 8])
        if period:
            offset = 31 * (i % period)
            queries = queries[:1] + [(pool[offset + j], y)
                                     for j, (_, y) in enumerate(queries[1:])]
        if kind == "ancestor":
            # Uniform targets are mostly unreachable. Aim every other query
            # at something reachable at this version, where there is any.
            aimed = []
            for j, (x, y) in enumerate(queries):
                seen, todo = set(), list(m.out.get(x, ()))
                while todo:
                    v = todo.pop()
                    if v not in seen:
                        seen.add(v)
                        todo.extend(m.out.get(v, ()))
                aimed.append((x, rng.choice(sorted(seen)) if j % 2 and seen else y))
            queries = aimed
        items.append((slot, fact, queries))
        stages.append((lo, len(m.history), m.tip, [(q, m.ask(*q)) for q in queries]))
        lo = len(m.history)
    for i, (active, labels) in enumerate(oracle(initial, items)):
        if i >= first:
            for (q, answer), label in zip(stages[i - first][3], labels, strict=True):
                score(active, q, answer, label)
    return decode(m.history, stages)


class Verifier:
    """Trusted side: pinned raw history and tips, never the producer's indexes."""

    def __init__(self, config, budget, history):
        self.config, self.budget, self.history = config, budget, history
        self.audit, self.base, self.end = None, bytes(32), 0
        self.builds = self.peak = 0

    def _new(self):
        c = self.config
        if c.published:
            return IncrementalAudit()
        return UnifiedAudit(self.budget, retention=c.retention, form=c.form, sharing=c.sharing)

    def _count(self):
        ref = self.audit._reference
        self.builds += ref.builds
        self.peak = max(self.peak, getattr(ref, "peak", 0))

    def advance(self, end, tip):
        if self.config.published == "verify_batch":
            self.end = end
            return True
        if self.audit is None or not self.config.incremental:
            if self.audit is not None:
                self._count()
            self.audit, self.base, self.end = self._new(), bytes(32), 0
        ok = self.audit.advance(self.base, self.history[self.end:end], tip)
        self.base, self.end = tip, end
        return ok

    def verify(self, tip, claims):
        if self.config.published == "verify_batch":
            return verify_batch(self.history[:self.end], tip, claims)
        return self.audit.verify(tip, claims)

    def counts(self):
        """[rows built, largest retained payload]. None where not instrumented."""
        if self.config.published == "verify_batch":
            return [None, None]
        self._count()
        return [self.builds, None if self.config.published else self.peak]


def run(config, history, work, budget):
    """Nanoseconds [first produce, first audit, later produce, later audit]."""
    times = [0, 0, 0, 0]
    ok = True
    start = clock()
    producer = PRODUCERS[config.producer]()
    verifier = Verifier(config, budget, history)
    for i, (end, tip, updates, claims) in enumerate(work):
        for slot, fact in updates:
            producer.update(slot, fact)
        answers = [(q, producer.ask(*q)) for q, _ in claims]
        middle = clock()
        ok = verifier.advance(end, tip) and verifier.verify(tip, answers) and ok
        stop = clock()
        k = 2 if i else 0
        times[k] += middle - start
        times[k + 1] += stop - middle
        start = stop
    return times, ok, verifier.counts()


def forge(answer, old_tip):
    """Four alterations of one correct answer."""
    x, y = answer.query
    yield replace(answer, path=() if answer.path else (1,))
    yield replace(answer, path=answer.path + answer.path[-1:] if answer.path else (1, 1))
    yield replace(answer, tip=old_tip)
    yield replace(answer, objection=1 if answer.objection is None else None)


def check(config, history, work, budget):
    """Untimed. Any nonzero count removes the configuration from speed tables."""
    result = dict(questions=0, wrong=0, rejected_valid=0, forged=0, accepted_forged=0, errors=0)
    producer = PRODUCERS[config.producer]()
    verifier = Verifier(config, budget, history)
    old_tip = bytes(32)
    # Full replay per claim is quadratic, so genesis cells check in batches.
    batch = config.published == "verify_batch"
    for end, tip, updates, claims in work:
        try:
            for slot, fact in updates:
                producer.update(slot, fact)
            answers = [producer.ask(*q) for q, _ in claims]
            result["questions"] += len(claims)
            result["wrong"] += sum(a != e for a, (_, e) in zip(answers, claims, strict=True))
            if not verifier.advance(end, tip):
                result["errors"] += 1
                break
            if not verifier.verify(tip, claims):
                result["rejected_valid"] += 1
            for q, expected in claims[:1] if batch else claims:
                for bad in forge(expected, old_tip):
                    result["forged"] += 1
                    result["accepted_forged"] += verifier.verify(tip, [(q, bad)])
        except Exception:  # Any failure disqualifies, whatever its type.
            result["errors"] += 1
            break
        old_tip = tip
    return result


def measure(history, work, budget, label):
    cells = {name: dict(times_ns=[], ok=True) for name in CONFIGS}
    gc.collect()
    gc.freeze()  # Keep the shared inputs out of every collection.
    try:
        for rep in range(REPEATS):
            order = [n for n, c in CONFIGS.items()
                     if c.incremental or rep in GENESIS_REPEATS]
            Random(f"{label}/{rep}").shuffle(order)
            for name in order:
                gc.collect()
                try:
                    times, ok, counts = run(CONFIGS[name], history, work, budget)
                except Exception:  # Keep the row. The decision excludes this configuration.
                    times, ok, counts = None, False, None
                cell = cells[name]
                cell["times_ns"].append(times)
                cell["ok"] &= ok
                # GDS prices rows by measured time, so its counts may vary.
                cell.setdefault("counts", []).append(counts)
        for name, cell in cells.items():
            cell["check"] = check(CONFIGS[name], history, work, budget)
    finally:
        gc.unfreeze()
    return cells


def memory_child(path, budget, name, mode):
    """[before, peak] in bytes for one configuration in its own process."""
    # A pickle carries none of the free memory left behind by input preparation.
    with open(path, "rb") as f:
        history, work = pickle.load(f)
    gc.collect()
    if mode == "heap":
        tracemalloc.start()
        before = tracemalloc.get_traced_memory()[0]
        run(CONFIGS[name], history, work, budget)
        return [before, tracemalloc.get_traced_memory()[1]]
    Path("/proc/self/clear_refs").write_text("5")  # Reset the peak resident size.
    before = peak_resident()
    run(CONFIGS[name], history, work, budget)
    return [before, peak_resident()]


def peak_resident():
    line, = [x for x in Path("/proc/self/status").read_text().splitlines()
             if x.startswith("VmHWM:")]
    return int(line.split()[1]) * 1024


def memory(history, work, budget):
    """Not timed, so configurations may share the machine."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "inputs"
        path.write_bytes(pickle.dumps((history, work)))

        def child(job):
            command = (sys.executable, "-m", "reproduction.unified_audit",
                       "--child", str(path), str(budget), *job)
            return json.loads(subprocess.run(command, stdout=subprocess.PIPE, text=True,
                                             check=True).stdout)
        jobs = list(product(CONFIGS, ("heap", "rss")))
        with ThreadPoolExecutor(max_workers=3) as pool:
            found = dict(zip(jobs, pool.map(child, jobs), strict=True))
    return {n: {m: found[n, m] for m in ("heap", "rss")} for n in CONFIGS}


def graphs(confirm):
    return tuple(unseen_ontologies.SOURCES) if confirm else tuple(DEV)


def inputs(graph, kind, seed, confirm):
    if graph == "synthetic":
        return decode(*SYNTHETIC[kind]())
    if confirm:
        before, after = unseen_ontologies.load(graph)
    else:
        before, after = list(DEV[graph]())[-2:]
    return workload(before, after, seed, kind)


def environment(confirm):
    git = lambda *a: subprocess.run(("git", *a), capture_output=True, text=True, check=True).stdout.strip()
    dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    if confirm and dirty:
        raise SystemExit("the confirmatory run needs a clean checkout")
    return dict(commit=git("rev-parse", "HEAD"), dirty=dirty, confirm=confirm,
                python=sys.version.split()[0], platform=platform.platform())


def plan(graph, confirm):
    if graph == "synthetic":
        return [(kind, 0, b) for kind in SYNTHETIC for b in BUDGETS]
    seeds = CONFIRM_SEEDS if confirm else DEV_SEEDS
    return [(kind, seed, b) for seed in seeds for kind in KINDS for b in BUDGETS]


def main():
    if sys.argv[1:2] == ["--child"]:
        path, budget, name, mode = sys.argv[2:]
        print(json.dumps(memory_child(path, int(budget), name, mode)))
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("graph")
    parser.add_argument("output", type=Path)
    parser.add_argument("--confirm", action="store_true")
    parser.add_argument("--memory", action="store_true")
    args = parser.parse_args()
    if args.graph != "synthetic" and args.graph not in graphs(args.confirm):
        parser.error("unknown graph for this mode")
    env = environment(args.confirm)
    done = set()
    if args.output.exists():
        # Resume only whole cells written by the same commit.
        text = args.output.read_text(encoding="utf8")
        whole = text[:text.rfind("\n") + 1]
        if whole != text:  # An interrupted write. Measure that cell again.
            args.output.write_text(whole, encoding="utf8", newline="\n")
        for line in whole.splitlines():
            row = json.loads(line)
            if row["environment"] != env:
                raise SystemExit("output belongs to another run")
            done.add((row["kind"], row["seed"], row["budget"]))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    cells = plan(args.graph, args.confirm)
    if args.memory and args.graph != "synthetic":
        cells = [(k, s, b) for k, s, b in cells if k == "mixed" and s == cells[0][1]]
    for kind, seed, budget in cells:
        if (kind, seed, budget) in done:
            continue
        history, work = inputs(args.graph, kind, seed, args.confirm)
        row = dict(environment=env, graph=args.graph, kind=kind, seed=seed, budget=budget,
                   records=len(history),
                   withdrawals=sum(f is None for _, _, u, _ in work[1:] for _, f in u),
                   positives=sum(bool(a.path) for *_, claims in work for _, a in claims))
        if args.memory:
            row["memory"] = memory(history, work, budget)
        else:
            row["configs"] = measure(history, work, budget,
                                     f"{args.graph}/{kind}/{seed}/{budget}")
        with args.output.open("a", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(row) + "\n")
        print(args.graph, kind, seed, budget, flush=True)


if __name__ == "__main__":
    main()
