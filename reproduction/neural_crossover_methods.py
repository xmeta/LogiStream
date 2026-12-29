"""#69: the methods of docs/neural-crossover-protocol.md on one finite ground Horn task.

Every method answers one task and returns an ``Outcome``. Whatever a method finds, the answer
is published only after ``horn_original_check`` accepts its evidence against the complete
original rules: an ordered rule-ID derivation for VERIFIED, an inductive cut (a set of atoms that
contains the query and blocks every rule producing one of its atoms) for NONDERIVED. Evidence the
check rejects is never published: it is counted in ``Outcome.rejected``, the guided methods fall
back to S-demand, the symbolic ones answer UNKNOWN. The same holds for a positive and a negative
answer. A rejection is not a false acceptance (a published answer that differs from the true
one); the protocol counts and reports it per method and condition. A method that finds a
negative answer without a certificate builds one, and pays for it.

Times are ``perf_counter_ns`` per phase. ``prepare`` (index-free here: weights and the scorer)
is per run, the rest per query. The learned scorer is the Stage B ``perdepth`` model at depth
``R`` (results/stage-b/selection.json fixes R* = 16), with its weights checked against
results/stage-b/train.json. Which seed, and the guided search budget before falling back, are
parameters to fix before the protocol is frozen.

S-rust (the protocol's separate H2) is not here.
"""
from collections import defaultdict, deque
from dataclasses import dataclass, field
import json
from pathlib import Path
import time

from logistream.core.demand_core import Index
from logistream.core.guided_search import search
from logistream.core.semantic_core import Snapshot
from reproduction.horn_budget_followup import adapt
from reproduction import horn_budget_solver as HB
from reproduction.horn_original_check import check_original

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("S-demand", "S-cut", "N-guided", "N-slice", "H-order", "H-slice")
LEARNED = ("N-guided", "N-slice")
DEFAULT_SEED = 0          # pre-freeze decision
DEFAULT_BUDGET = 16       # guided firings before the S-demand fallback; pre-freeze decision
DEFAULT_DEPTH = 16        # Stage B R*


@dataclass
class Outcome:
    status: str           # VERIFIED, NONDERIVED or UNKNOWN
    route: list = field(default_factory=list)   # e.g. ["pre_score_exact"], ["guided", "fallback"]
    ns: dict = field(default_factory=dict)      # phase -> nanoseconds
    check_ticks: int = 0
    firings: int = 0
    rejected: int = 0     # evidence the original check rejected (never published)


class _Clock:
    def __init__(self, out):
        self.out = out

    def __call__(self, phase):
        clock = self

        class _Span:
            def __enter__(self):
                self.t = time.perf_counter_ns()

            def __exit__(self, *exc):
                clock.out.ns[phase] = clock.out.ns.get(phase, 0) + time.perf_counter_ns() - self.t
        return _Span()


def _closure(rules, ids, facts):
    """Least model of the rules ``ids`` over ``facts`` (counting method).

    Snapshot admits no rule with an empty body; this is checked rather than assumed, since a
    rule with no premise would never be fired here."""
    if any(not rules[i][1] for i in ids):
        raise ValueError("rule with an empty body")
    derived, todo = set(facts), deque(facts)
    wait, left = defaultdict(list), {}
    for i in ids:
        body = rules[i][1]
        left[i] = len(set(body))
        for a in set(body):
            wait[a].append(i)
    while todo:
        a = todo.popleft()
        for i in wait.get(a, ()):
            left[i] -= 1
            if left[i] == 0 and rules[i][0] not in derived:
                derived.add(rules[i][0])
                todo.append(rules[i][0])
    return derived


def _proof_ids(proof):
    """Rule IDs of a semantic_core proof (atom, rule, refs) in derivation order."""
    return [r for _, r, _ in proof if r >= 0]


class Checker:
    """horn_original_check on the task's complete original rules, as integer atoms."""

    def __init__(self, task):
        s = task.snapshot
        self.q = adapt(task)
        atoms = sorted({task.query, *s.facts, *(h for h, _ in s.rules), *(a for _, b in s.rules for a in b)})
        self.ids = {a: n for n, a in enumerate(atoms)}
        self.cap = 4 * (1 + len(atoms) + sum(1 + len(b) for _, b in s.rules))

    def positive(self, rule_ids):
        return check_original(self.q, True, list(rule_ids), self.cap)

    def negative(self, atoms):
        return check_original(self.q, False, frozenset(self.ids[a] for a in atoms), self.cap)

    def negative_int(self, cut):
        return check_original(self.q, False, frozenset(cut), self.cap)


def _publish(out, status, checked):
    """Keep a decision only when the original check returns the same decision; count a rejection."""
    st, ticks = checked
    out.check_ticks += ticks
    if st == status:
        out.status = status
    else:
        out.status = "UNKNOWN"
        if st == "INVALID":
            out.rejected += 1
    return out


def s_demand(task, out, clock, checker):
    snap, q = task.snapshot, task.query
    with clock("search"):
        index = Index(snap)
        status, proof, metrics = index.evaluate(q, stop_after_proof=True)
    out.firings += metrics["fired"]
    if status == "PROVED":
        with clock("check"):
            return _publish(out, "VERIFIED", checker.positive(_proof_ids(proof)))
    if status == "NONDERIVED":
        with clock("certificate"):
            atoms, ids, _ = index.slice(q)
            derived = _closure(snap.rules, ids, [a for a in atoms if a in snap.facts])
            cut = {a for a in atoms if a not in derived}
        with clock("check"):
            return _publish(out, "NONDERIVED", checker.negative(cut))
    out.status = "UNKNOWN"
    return out


def _goal_cut_or_indexed(q):
    """``horn_budget_solver.run(q, "goal_cut_or_indexed", ...)`` with its certificate.

    The same steps as that route (tabled goal-directed search; on a cycle, the forward search
    over the same index), returning the certificate that ``run`` checks but does not return.
    horn_budget_solver.py itself is pinned by other experiments and is not changed.
    Returns (status, certificate).
    """
    m = HB.Meter(10 ** 9)
    try:
        prod, cons, empty = HB.make_index(q, m)
        m.phase = "search"
        try:
            yes, cert = HB.goal_cut(q, prod, m)
        except HB.Cycle:
            gen = HB.forward(q, prod, cons, empty, None, m)
            while True:
                try:
                    next(gen)
                except StopIteration as done:
                    yes, cert = done.value
                    break
        m.phase = "check"
        if not HB.verify(q, prod, yes, cert, m):
            return "UNKNOWN", None
        return ("VERIFIED" if yes else "NONDERIVED"), cert
    except (HB.Stop, HB.Cycle, HB.DepthLimit, RecursionError):
        return "UNKNOWN", None


def s_cut(task, out, clock, checker):
    with clock("search"):
        status, cert = _goal_cut_or_indexed(checker.q)
    if status == "VERIFIED":
        with clock("check"):
            return _publish(out, "VERIFIED", checker.positive(cert))
    if status == "NONDERIVED":
        with clock("check"):
            return _publish(out, "NONDERIVED", checker.negative_int(cert))
    out.status = "UNKNOWN"
    return out


def overlap_order(state, ids):
    """The non-learned Stage A 'overlap' heuristic (stage_a_baselines.overlap)."""
    q = state.query
    return [len(set(h[1:]) & set(q[1:])) + 0.5 * (h[0] == q[0])
            for h in (state.snapshot.rules[i][0] for i in ids)]


def _sub_snapshot(snap, q):
    atoms, ids, _ = Index(snap).slice(q)
    return Snapshot(0, frozenset(a for a in atoms if a in snap.facts),
                    tuple(snap.rules[i] for i in ids)), ids


def _guided(task, out, clock, checker, scorer, sliced, budget):
    snap, q = task.snapshot, task.query
    if not snap.rules or q in snap.facts:  # decided before scoring, for every method alike
        out.route.append("pre_score_exact")
        return s_demand(task, out, clock, checker)
    ids = list(range(len(snap.rules)))
    if sliced:
        with clock("slice"):
            snap, ids = _sub_snapshot(snap, q)
        if not snap.rules:
            out.route.append("pre_score_exact")
            return s_demand(task, out, clock, checker)
    with clock("score"):
        order = scorer(snap, q)
    with clock("search"):
        r = search(snap, q, order, budget=budget)
    out.firings += r.firings
    out.route.append("guided")
    if r.status == "VERIFIED":
        with clock("check"):
            if _publish(out, "VERIFIED", checker.positive([ids[i] for i in _proof_ids(r.proof)])).status != "UNKNOWN":
                return out
    elif r.status == "NONDERIVED":  # saturated; build the cut over the searched rules
        with clock("certificate"):
            atoms = {q, *snap.facts, *(h for h, _ in snap.rules), *(a for _, b in snap.rules for a in b)}
            derived = _closure(snap.rules, range(len(snap.rules)), snap.facts)
            cut = {a for a in atoms if a not in derived}
        with clock("check"):
            if _publish(out, "NONDERIVED", checker.negative(cut)).status != "UNKNOWN":
                return out
    # Undecided, or evidence the original check rejected (counted, never published), whether
    # positive or negative: fall back alike.
    out.route.append("fallback")
    return s_demand(task, out, clock, checker)


class LearnedScorer:
    """The Stage B perdepth model of one seed, read at depth R."""

    def __init__(self, seed=DEFAULT_SEED, depth=DEFAULT_DEPTH):
        import torch  # only the learned methods need PyTorch
        from logistream.experiments import stage_a_model as A
        torch.set_num_threads(1)
        train = json.loads((ROOT / "results" / "stage-b" / "train.json").read_text())
        want = {r["seed"]: r["weights_sha256"] for r in train["runs"]}
        if seed not in want:
            raise ValueError(f"no trained weights for seed {seed}")
        self.model = A.load(ROOT / "results" / "stage-b" / f"perdepth-seed{seed}.npz")
        if want.get(seed) != A.weights_sha(self.model):
            raise ValueError(f"weights of seed {seed} differ from train.json")
        self.A, self.torch, self.depth = A, torch, depth

    def __call__(self, snap, q):
        from logistream.core.proof_tasks import Task
        x, head, body, _, _ = self.A.batch([Task("dev", 0, None, snap, q)], labels=False)
        with self.torch.no_grad():
            scores = self.model(x, head, body, self.depth)[self.depth - 1].double().tolist()
        return lambda state, ids: [scores[i] for i in ids]


def heuristic_scorer(snap, q):
    return overlap_order


def answer(method, task, scorer=None, budget=DEFAULT_BUDGET):
    """Answer one task with one method. ``scorer`` is a LearnedScorer for N-*, ignored otherwise."""
    if method not in METHODS:
        raise ValueError("method")
    out = Outcome("UNKNOWN")
    clock = _Clock(out)
    with clock("prepare_check"):
        checker = Checker(task)
    if method == "S-demand":
        return s_demand(task, out, clock, checker)
    if method == "S-cut":
        return s_cut(task, out, clock, checker)
    if method in LEARNED and scorer is None:
        raise ValueError("learned methods need a scorer")
    use = scorer if method in LEARNED else heuristic_scorer
    return _guided(task, out, clock, checker, use, method.endswith("slice"), budget)
