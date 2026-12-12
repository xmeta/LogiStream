from dataclasses import FrozenInstanceError, replace
from itertools import product
import math
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from logistream.core import transaction as T
from logistream.core.ledger import GENESIS, RULES, Ledger, Record, solve
from logistream.core.proof_tasks import Config, generate, oracle
from logistream.core.semantic_core import Snapshot, verify
from logistream.core.transaction import (
    LOOP, NONDERIVED, SEARCH, UNKNOWN, VERIFIED, Budget, Change, StopRule, Transaction,
    change, converged, delta, margin)

AMPLE = Budget(loop_steps=8, rule_visits=20000, proof_checks=4, depth=8, workspace_bytes=1 << 22)


def budget(**kw):
    return replace(AMPLE, **kw)


def reports(edges, start=1):
    return [Record(f"parent({a},{b})", "sensor", start + i) for i, (a, b) in enumerate(edges)]


def admit(edges, first_ref=1, start=100):
    return [Record(f"parent({a},{b})", "operator", start + i, "ADMIT", first_ref + i)
            for i, (a, b) in enumerate(edges)]


def ledger_state(store, tip):
    """Everything authoritative: raw rows, pin, and the snapshot they replay to."""
    rows = tuple(store.db.execute("SELECT * FROM events ORDER BY n"))
    snap, events, digest = store.read(tip)
    return rows, tip, digest, snap.version, snap.identity, snap.facts, events


def ancestor_snap(edges, version=0):
    return Snapshot(version, frozenset(("parent", a, b) for a, b in edges), RULES)


def interleavings(*seqs):
    """Every merge of the actors' op sequences that keeps each actor's order."""
    if all(not s for s in seqs):
        yield []
        return
    for k, s in enumerate(seqs):
        if s:
            rest = list(seqs)
            rest[k] = s[1:]
            for tail in interleavings(*rest):
                yield [(k, s[0])] + tail


class LedgerCase(unittest.TestCase):
    """Ledger a->b->c->d, all admitted."""
    edges = ("ab", "bc", "cd")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Ledger(Path(folder.name) / "history.sqlite")
        self.addCleanup(self.store.close)
        self.tip = self.store.append(GENESIS, reports(self.edges) + admit(self.edges))
        self.snap = self.store.read(self.tip)[0]
        self.before = ledger_state(self.store, self.tip)

    def assertUnchanged(self, tip=None):
        self.assertEqual(ledger_state(self.store, tip or self.tip), self.before)

    def txn(self, query="ancestor(a,d)", b=AMPLE, rid="req-1", **kw):
        return Transaction(self.snap, self.tip, rid, query, b, **kw)

    def run_loop(self, txn, steps=3, seed=0, rule=None):
        rng = np.random.default_rng(seed)
        signals = []
        for _ in range(steps):
            signals.append(txn.step(rng.normal(size=6),
                                    {i: float(rng.normal()) for i in range(0, len(RULES), 5)}, rule))
        return signals


class TestBudget(unittest.TestCase):
    def test_rejects_non_integer_and_negative(self):
        for name in T.COUNTERS:
            for bad in (-1, 1.0, 1.5, float("nan"), float("inf"), True, None, "3",
                        np.int64(3), 2**63):
                with self.assertRaises(ValueError, msg=(name, bad)):
                    budget(**{name: bad})
            self.assertEqual(getattr(budget(**{name: 0}), name), 0)

    def test_transaction_accepts_only_exact_budget(self):
        snap = ancestor_snap(["ab"])
        good = dict(zip(T.COUNTERS, (1, 100, 1, 8, 1 << 20)))
        Transaction(snap, GENESIS, "r", "ancestor(a,b)", good)
        for bad in ({**good, "extra": 1}, {k: v for k, v in good.items() if k != "depth"},
                    {**good, "depth": -2}, tuple(good.values()), None):
            with self.assertRaises(ValueError):
                Transaction(snap, GENESIS, "r", "ancestor(a,b)", bad)
        with self.assertRaises(FrozenInstanceError):
            AMPLE.rule_visits = 1


class TestSignals(unittest.TestCase):
    def test_delta(self):
        h = np.array([3.0, 4.0])
        self.assertIsNone(delta(h, None))
        self.assertEqual(delta(h, h), 0.0)
        self.assertAlmostEqual(delta(h, [0.0, 0.0], epsilon=1e-12), 1.0, places=12)
        self.assertAlmostEqual(delta([0.0, 0.0], [3.0, 4.0], epsilon=0.5), 10.0)
        for bad in ([np.nan, 1.0], [np.inf, 0.0]):
            with self.assertRaises(ValueError):
                delta(bad, h)
            with self.assertRaises(ValueError):
                delta(h, bad)
        for eps in (0, -1e-3, float("nan"), True):
            with self.assertRaises(ValueError):
                delta(h, h, epsilon=eps)
        with self.assertRaises(ValueError):
            delta(h, [1.0, 2.0, 3.0])
        for bad in ("ab", [[1.0], [2.0, 3.0]], [True, False], [1j], []):
            with self.assertRaises(ValueError):
                delta(bad, None)

    def test_change_total_variation_on_common_ids(self):
        same = change({1: 0.0, 2: 0.0}, {1: 0.0, 2: 0.0})
        self.assertEqual(same, Change(0.0, 2, True))
        c = change({1: 0.0, 2: 0.0}, {1: math.log(3.0), 2: 0.0})
        self.assertAlmostEqual(c.value, 0.25)
        self.assertEqual((c.common, c.same_set), (2, True))
        shifted = change({1: 10.0, 2: 10.0}, {1: math.log(3.0) - 7, 2: -7.0})
        self.assertAlmostEqual(shifted.value, 0.25)
        # Differing sets: computed on C, flagged, the new ID 3 contributes nothing.
        d = change({1: 0.0, 2: 0.0, 3: 99.0}, {1: math.log(3.0), 2: 0.0})
        self.assertAlmostEqual(d.value, 0.25)
        self.assertEqual((d.common, d.same_set), (2, False))
        self.assertEqual(change({1: 0.0}, {2: 0.0}), Change(None, 0, False))
        self.assertEqual(change({}, {}), Change(None, 0, True))
        for bad in ({1: float("nan")}, {1: float("inf")}, {True: 0.0}, {-1: 0.0},
                    {"1": 0.0}, {1: "0"}, {1: False}, [(1, 0.0)]):
            with self.assertRaises(ValueError):
                change(bad, {1: 0.0})

    def test_margin(self):
        self.assertIsNone(margin({}))
        self.assertEqual(margin({4: -2.0}), math.inf)
        self.assertEqual(margin({1: 1.0, 2: 1.0}), 0.0)
        self.assertEqual(margin({1: 3.0, 2: 1.0, 3: 2.5}), 0.5)

    def test_converged_requires_every_signal_and_same_set(self):
        rule = StopRule(0.1, 0.1)
        ok = Change(0.0, 2, True)
        self.assertTrue(converged(0.0, ok, 1.0, rule))
        self.assertFalse(converged(None, ok, 1.0, rule))
        self.assertFalse(converged(0.2, ok, 1.0, rule))
        self.assertFalse(converged(0.0, None, 1.0, rule))
        self.assertFalse(converged(0.0, Change(None, 0, True), 1.0, rule))   # empty C
        self.assertFalse(converged(0.0, Change(0.0, 2, False), 1.0, rule))   # set changed
        self.assertFalse(converged(0.0, Change(0.2, 2, True), 1.0, rule))
        self.assertFalse(converged(0.0, ok, None, rule))
        self.assertFalse(converged(0.0, ok, 0.1, StopRule(0.1, 0.1, margin_min=0.5)))
        for bad in ((-0.1, 0.1), (0.1, float("nan")), (True, 0.1), ("0.1", 0.1)):
            with self.assertRaises(ValueError):
                StopRule(*bad)
        with self.assertRaises(ValueError):
            converged(0.0, ok, 1.0, (0.1, 0.1))

    def test_step_decisions_never_accept(self):
        snap = ancestor_snap(["ab"])
        txn = Transaction(snap, GENESIS, "r", "ancestor(a,b)", budget(loop_steps=5))
        rule = StopRule(1e-9, 1e-9)
        h, l = np.ones(4), {0: 1.0, 1: 0.0}
        s1 = txn.step(h, l, rule)
        self.assertEqual((s1.decision, s1.reason, s1.delta, s1.change), (LOOP, "continue", None, None))
        s2 = txn.step(h, {0: 1.0, 1: 0.0, 2: 5.0}, rule)    # same h, new candidate
        self.assertEqual(s2.change.value, 0.0)
        self.assertEqual((s2.delta, s2.decision), (0.0, LOOP))   # set changed: not converged
        s3 = txn.step(h, {0: 1.0, 1: 0.0, 2: 5.0}, rule)
        self.assertEqual((s3.decision, s3.reason), (SEARCH, "converged"))
        s4 = txn.step(h, {7: 1.0}, rule)                   # empty C: not converged
        self.assertEqual((s4.change.value, s4.decision), (None, LOOP))
        fixed = Transaction(snap, GENESIS, "r", "ancestor(a,b)", budget(loop_steps=3))
        seen = [fixed.step(h, l).decision for _ in range(4)]
        self.assertEqual(seen, [LOOP, LOOP, SEARCH, SEARCH])  # rule=None: full R
        self.assertEqual(fixed.usage().loop_steps, 3)
        for s in (s1, s2, s3, s4):
            self.assertIn(s.decision, (LOOP, SEARCH))
        self.assertEqual(txn.search().status, "CANDIDATE")


class TestPositivePaths(LedgerCase):
    def test_publish_on_current_version_with_valid_proof(self):
        txn = self.txn()
        self.run_loop(txn)
        report = txn.search()
        self.assertEqual(report.status, "CANDIDATE")
        out = txn.publish(self.snap, self.tip)
        self.assertEqual((out.status, out.request_id, out.tip, out.version),
                         (VERIFIED, "req-1", self.tip, self.snap.version))
        self.assertEqual(out.identity, self.snap.identity)
        self.assertTrue(verify(self.snap, self.snap.identity, ("ancestor", "a", "d"), out.proof))
        self.assertTrue(out.recheck(self.snap, self.tip, "ancestor(a,d)", "req-1"))
        self.assertFalse(out.recheck(self.snap, self.tip, "ancestor(a,d)", "req-2"))
        self.assertFalse(out.recheck(self.snap, self.tip, "ancestor(a,c)", "req-1"))
        self.assertFalse(out.recheck(self.snap, GENESIS, "ancestor(a,d)", "req-1"))
        self.assertEqual((out.usage.loop_steps, out.usage.proof_checks, out.usage.depth), (3, 1, 3))
        self.assertFalse(out.fallback)
        self.assertEqual((txn.closed, txn.held_bytes), ("published", 0))
        with self.assertRaises(ValueError):
            txn.publish(self.snap, self.tip)
        with self.assertRaises(ValueError):
            txn.hidden()
        self.assertUnchanged()

    def test_query_that_is_a_fact_and_tuple_query(self):
        out = Transaction(self.snap, self.tip, "r", ("parent", "a", "b"), AMPLE)
        out.search()
        out = out.publish(self.snap, self.tip)
        self.assertEqual((out.status, out.proof), (VERIFIED, ((("parent", "a", "b"), -1, ()),)))

    def test_nonderived_only_on_saturation(self):
        txn = self.txn("ancestor(d,a)")
        self.assertEqual(txn.search().status, NONDERIVED)
        out = txn.publish(self.snap, self.tip)
        self.assertEqual((out.status, out.reason, out.proof), (NONDERIVED, "saturated", ()))
        self.assertTrue(out.fallback)                   # no scores: fair order only
        self.assertFalse(out.recheck(self.snap, self.tip, "ancestor(d,a)", "req-1"))
        full = out.usage.rule_visits
        for n in range(0, full, max(1, full // 25)):
            t = self.txn("ancestor(d,a)", budget(rule_visits=n))
            self.assertEqual(t.search().status, UNKNOWN)
            self.assertEqual(t.publish(self.snap, self.tip).reason, "rule_visits")
        # Depth truncation of an underived head is not saturation.
        for depth in (0, 1, 2):
            t = self.txn("ancestor(d,a)", budget(depth=depth))
            self.assertEqual((t.search().status, t.report().reason), (UNKNOWN, "depth"))
        self.assertUnchanged()

    def test_truncated_rule_whose_head_is_derived_elsewhere_still_saturates(self):
        f, a1, a2, b, c, q, z = (("likes", "x", y) for y in ("f", "a1", "a2", "b", "c", "q", "z"))
        rules = ((a1, (f,)), (a2, (a1,)), (b, (a2,)), (c, (f,)), (b, (c,)), (q, (b, z)))
        snap = Snapshot(0, frozenset({f}), rules)
        prefer = {0: 9.0, 1: 9.0, 2: 9.0, 3: 0.0, 4: 0.0, 5: 0.0}
        for deep_b_only, expect in ((False, NONDERIVED), (True, UNKNOWN)):
            s = Snapshot(0, frozenset({f}), rules[:3] + rules[5:]) if deep_b_only else snap
            txn = Transaction(s, GENESIS, "r", q, budget(depth=2))
            txn.step(np.zeros(2), {k: v for k, v in prefer.items() if k < len(s.rules)})
            self.assertEqual(txn.search().status, expect)
        reach = Transaction(snap, GENESIS, "r", b, budget(depth=2))
        reach.step(np.zeros(2), prefer)
        out = (reach.search(), reach.publish(snap, GENESIS))[1]
        self.assertEqual((out.status, out.usage.depth), (VERIFIED, 2))

    def test_exact_cost_accounting(self):
        f, a, q = (("likes", "x", y) for y in "faq")
        snap = Snapshot(0, frozenset({f}), ((a, (f,)), (a, (f,)), (q, (a,))))
        # 3 rules indexed, fire r0, retire r1 (same head), notify r2, fire r2.
        txn = Transaction(snap, GENESIS, "r", q, AMPLE)
        report = txn.search()
        self.assertEqual((report.status, report.usage.rule_visits, report.usage.depth), ("CANDIDATE", 7, 2))
        # Peak bytes: fact 32 + index 3*16 + one waiting edge 8 + a 32 + q 32.
        self.assertEqual(report.usage.workspace_bytes, 152)
        self.assertEqual(txn.held_bytes, 40 + 48 + 48)      # only the candidate proof remains
        out = txn.publish(snap, GENESIS)
        self.assertEqual((out.status, out.usage.proof_checks), (VERIFIED, 1))
        for n in range(7):
            t = Transaction(snap, GENESIS, "r", q, budget(rule_visits=n))
            self.assertEqual((t.search().status, t.report().reason), (UNKNOWN, "rule_visits"))
        t = Transaction(snap, GENESIS, "r", q, budget(workspace_bytes=151))
        self.assertEqual(t.search().reason, "workspace_bytes")
        self.assertEqual(t.held_bytes, 0)

    def test_unknown_on_exhaustion(self):
        full = self.txn()
        full.search()
        n = full.publish(self.snap, self.tip).usage.rule_visits
        ok = self.txn(b=budget(rule_visits=n))
        ok.search()
        self.assertEqual(ok.publish(self.snap, self.tip).status, VERIFIED)
        short = self.txn(b=budget(rule_visits=n - 1))
        self.assertEqual(short.search().status, UNKNOWN)
        out = short.publish(self.snap, self.tip)
        self.assertEqual((out.status, out.reason, out.proof), (UNKNOWN, "rule_visits", ()))
        self.assertUnchanged()

    def test_matches_direct_solver_on_random_graphs(self):
        rng = random.Random(56)
        pairs = [(x, y) for x, y in product("abcdefgh", repeat=2)]
        for g in range(25):
            edges = rng.sample(pairs, rng.randint(0, 12))
            snap = ancestor_snap(edges, version=g)
            for _ in range(4):
                x, y = rng.choice(pairs)
                text = f"ancestor({x},{y})"
                expect = solve(snap, GENESIS, text, fuel=10**6, max_depth=64, max_checks=10**6)
                txn = Transaction(snap, GENESIS, f"g{g}", text, budget(depth=64))
                if rng.random() < 0.5:
                    txn.step(np.zeros(3), {i: rng.uniform(-3, 3) for i in range(len(RULES))})
                txn.search(fair_every=rng.choice((0, 1, 3)))
                out = txn.publish(snap, GENESIS)
                self.assertEqual(out.status, expect.status, (edges, text))

    def test_matches_independent_oracle_on_horn_tasks(self):
        for cfg in (Config(), Config(depth=4, constants=14), Config(distractors=4, constants=14)):
            for i in range(30):
                task = generate("dev", i, cfg)
                rng = random.Random(i)
                truth = oracle(task.snapshot, task.query)
                txn = Transaction(task.snapshot, GENESIS, "t", task.query, budget(depth=64))
                txn.step(np.zeros(2), {k: rng.gauss(0, 1) for k in range(len(task.snapshot.rules))})
                txn.search(fair_every=rng.choice((0, 2)))
                out = txn.publish(task.snapshot, GENESIS)
                self.assertEqual(out.status, VERIFIED if truth else NONDERIVED)
                if truth:
                    self.assertTrue(verify(task.snapshot, task.snapshot.identity, task.query, out.proof))
                # Truncated budgets never contradict the oracle.
                for n in (1, 3, 8, 20):
                    for d in (1, 2, 64):
                        t = Transaction(task.snapshot, GENESIS, "t", task.query,
                                        budget(rule_visits=len(task.snapshot.rules) + n, depth=d))
                        t.search()
                        status = t.publish(task.snapshot, GENESIS).status
                        self.assertIn(status, (VERIFIED if truth else NONDERIVED, UNKNOWN))

    def test_deterministic(self):
        outs = []
        for _ in range(2):
            txn = self.txn()
            self.run_loop(txn, seed=3)
            txn.search(fair_every=2)
            outs.append(txn.publish(self.snap, self.tip))
        self.assertEqual(outs[0], outs[1])


class TestSpeculativeFailure(LedgerCase):
    def test_ledger_and_tip_unchanged_after_every_failure(self):
        failures = []

        def bad_step(t):
            self.run_loop(t, 1)
            with self.assertRaises(ValueError):
                t.step("not an array", {0: 1.0})

        def nonfinite(t):
            t.step([np.nan, 1.0], {0: 1.0})

        def cancelled(t):
            t.search(poll=lambda: True)

        def raising_poll(t):
            def poll():
                raise KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                t.search(poll=poll)

        def exhausted(t):
            t.search()

        failures = [(bad_step, AMPLE), (nonfinite, AMPLE), (cancelled, AMPLE),
                    (raising_poll, AMPLE), (exhausted, budget(rule_visits=10)),
                    (exhausted, budget(workspace_bytes=64)), (exhausted, budget(depth=1))]
        for fail, b in failures:
            txn = self.txn(b=b)
            fail(txn)
            if txn.closed is None and txn.report() is not None:
                out = txn.publish(self.snap, self.tip)
                self.assertEqual(out.status, UNKNOWN)
            self.assertUnchanged()
            self.assertEqual(self.store.read(self.tip)[0].identity, self.snap.identity)
        aborted = self.txn()
        aborted.search()
        with patch("logistream.core.transaction.verify", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                aborted.publish(self.snap, self.tip)
        self.assertEqual((aborted.closed, aborted.held_bytes, aborted.report()), ("aborted", 0, None))
        self.assertUnchanged()

    def test_stale_proof(self):
        old = self.txn()
        old.search()
        retract = Record("parent(b,c)", "operator", 200, "RETRACT", 2)
        new_tip = self.store.append(self.tip, [retract])
        new_snap = self.store.read(new_tip)[0]
        stale = old.publish(new_snap, new_tip)
        self.assertEqual((stale.status, stale.reason, stale.proof), (UNKNOWN, "stale", ()))
        self.assertEqual((stale.tip, stale.identity), (self.tip, self.snap.identity))
        self.assertFalse(stale.recheck(new_snap, new_tip, "ancestor(a,d)", "req-1"))
        # A checked old-version proof is not a current-version answer.
        old_proof = solve(self.snap, self.tip, "ancestor(a,d)").proof
        fresh = Transaction(new_snap, new_tip, "r", "ancestor(a,d)", AMPLE)
        self.assertTrue(fresh.propose(old_proof))
        out = fresh.publish(new_snap, new_tip)
        self.assertEqual((out.status, out.reason, out.usage.proof_checks), (UNKNOWN, "check failed", 1))
        # Restart under the remaining budget answers for the current version.
        again = self.txn()
        first = again.search().usage.rule_visits
        out = again.publish(new_snap, new_tip, restart=True)
        self.assertEqual((out.status, out.restarts, out.tip, out.version),
                         (NONDERIVED, 1, new_tip, new_snap.version))
        self.assertGreater(out.usage.rule_visits, first)
        tight = self.txn(b=budget(rule_visits=first + 5))
        tight.search()
        out = tight.publish(new_snap, new_tip, restart=True)
        self.assertEqual((out.status, out.reason, out.restarts), (UNKNOWN, "rule_visits", 1))
        no_check = self.txn(b=budget(proof_checks=0))
        no_check.search()
        out = no_check.publish(self.snap, self.tip)
        self.assertEqual((out.status, out.reason), (UNKNOWN, "proof_checks"))
        # Wrong-query and garbage proposals fail the independent checker.
        for proof in (solve(self.snap, self.tip, "ancestor(a,b)").proof, ((("x",), 0, ()),), ()):
            t = self.txn()
            t.propose(proof)
            self.assertEqual(t.publish(self.snap, self.tip).status, UNKNOWN)

    def test_no_mutation_through_aliases(self):
        memory = {"S": np.arange(6.0).reshape(2, 3)}
        txn = self.txn(memory=memory)
        self.assertFalse(np.shares_memory(txn._memory["S"], memory["S"]))
        memory["S"][:] = -1
        self.assertEqual(txn.read_memory("S").tolist(), [[0, 1, 2], [3, 4, 5]])
        view = txn.read_memory("S")
        view[:] = 7
        self.assertEqual(txn.read_memory("S")[0, 0], 0.0)
        h, logits = np.ones(4), {0: 1.0, 5: 2.0}
        txn.step(h, logits)
        self.assertFalse(np.shares_memory(txn._hidden, h))
        self.assertFalse(txn._hidden.flags.writeable)
        h[:] = 9.0
        logits[0] = 99.0
        logits[6] = 1.0
        self.assertEqual(txn.hidden().tolist(), [1.0] * 4)
        self.assertEqual(txn.scores(), {0: 1.0, 5: 2.0})
        out_h = txn.hidden()
        out_h[:] = 3.0
        txn.scores()[0] = -5.0
        self.assertEqual((txn.hidden()[0], txn.scores()[0]), (1.0, 1.0))
        arr = np.zeros(3)
        txn.cache_put("a", (arr, "x", 1))
        arr[:] = 5
        got = txn.cache_get("a")
        got[0][:] = 8
        self.assertEqual(txn.cache_get("a")[0].tolist(), [0.0, 0.0, 0.0])
        for bad in ([1, 2], {"k": 1}, (object(),), np.array(["s"])):
            with self.assertRaises(ValueError):
                txn.cache_put("b", bad)
        with self.assertRaises(ValueError):
            txn.propose([(("parent", "a", "b"), -1, ())])
        with self.assertRaises(ValueError):
            txn.propose(((("parent", "a", "b"), -1, []),))
        # Tampering with the caller's snapshot object after begin.
        snap = self.store.read(self.tip)[0]
        t2 = Transaction(snap, self.tip, "r", "ancestor(a,d)", AMPLE)
        t2.search()
        object.__setattr__(snap, "facts", frozenset())
        self.assertEqual(t2._snap.facts, self.snap.facts)
        self.assertEqual(t2.publish(snap, self.tip).reason, "stale")
        # A forged cached identity on a different snapshot is recomputed.
        t3 = self.txn()
        t3.search()
        forged = ancestor_snap(["ab", "bc", "cd", "de"], version=self.snap.version)
        forged.__dict__["identity"] = self.snap.identity
        self.assertEqual(t3.publish(forged, self.tip).reason, "stale")
        out = self.txn()
        out.search()
        out = out.publish(self.snap, self.tip)
        with self.assertRaises(FrozenInstanceError):
            out.status = UNKNOWN
        self.assertIs(type(out.proof), tuple)
        self.assertUnchanged()

    def test_version_aba(self):
        # (a) Same version and facts, hence same identity, but a different history.
        with tempfile.TemporaryDirectory() as d:
            other = Ledger(Path(d) / "other.sqlite")
            try:
                recs = [replace(r, source="other") for r in reports(self.edges)]
                tip2 = other.append(GENESIS, recs + admit(self.edges))
                snap2 = other.read(tip2)[0]
            finally:
                other.close()
        self.assertEqual((snap2.version, snap2.identity), (self.snap.version, self.snap.identity))
        self.assertNotEqual(tip2, self.tip)
        cases = [(snap2, tip2)]
        # (b) Same version counter, different facts.
        cases.append((ancestor_snap(["ab", "bd"], version=self.snap.version), self.tip))
        # (c) A -> B -> A: facts return after retract and readmit; version and tip move.
        t1 = self.store.append(self.tip, [Record("parent(b,c)", "op", 300, "RETRACT", 2)])
        t2 = self.store.append(t1, [Record("parent(b,c)", "op", 301, "ADMIT", 2)])
        back = self.store.read(t2)[0]
        self.assertEqual(back.facts, self.snap.facts)
        cases += [(back, t2), (Snapshot(self.snap.version, back.facts, RULES), t2),
                  (back, self.tip)]
        for snap, tip in cases:
            txn = self.txn()
            txn.search()
            out = txn.publish(snap, tip)
            self.assertEqual((out.status, out.reason), (UNKNOWN, "stale"))
        # (d) An equal pair (new objects, same content, same tip) is current, not ABA.
        txn = self.txn()
        txn.search()
        same = Snapshot(self.snap.version, frozenset(self.snap.facts), tuple(RULES))
        self.assertEqual(txn.publish(same, self.tip).status, VERIFIED)
        self.assertEqual(self.store.read(t2)[1][:len(self.before[6])], self.before[6])

    def test_simultaneous_revision_all_interleavings(self):
        """Deterministic interleaving harness over serialized operations."""
        retract = Record("parent(b,c)", "operator", 200, "RETRACT", 2)
        bad_batch = [Record("parent(a,c)", "s", 9), Record("parent(z,a)", "s", 10)]
        for writer in ("revise", "failed"):
            count = 0
            for schedule in interleavings(["begin", "search", "publish"],
                                          ["begin", "search", "publish"], ["write"]):
                count += 1
                store = Ledger(":memory:")
                try:
                    auth = {"tip": store.append(GENESIS, reports(self.edges) + admit(self.edges))}
                    rows0 = tuple(store.db.execute("SELECT * FROM events ORDER BY n"))
                    txns, began, outs = {}, {}, {}
                    for actor, op in schedule:
                        snap = store.read(auth["tip"])[0]
                        if op == "write":
                            if writer == "revise":
                                auth["tip"] = store.append(auth["tip"], [retract])
                            else:
                                with self.assertRaises(ValueError):
                                    store.append(auth["tip"], bad_batch)
                        elif op == "begin":
                            txns[actor] = Transaction(snap, auth["tip"], f"T{actor}",
                                                      "ancestor(a,d)", AMPLE)
                            began[actor] = auth["tip"]
                        elif op == "search":
                            txns[actor].search()
                        else:
                            out = txns[actor].publish(snap, auth["tip"], restart=actor == 1)
                            outs[actor] = (out, snap, auth["tip"], began[actor])
                    for actor, (out, snap, tip, start) in outs.items():
                        moved = start != tip
                        self.assertEqual(out.restarts, int(moved and actor == 1))
                        if moved and actor == 0:
                            self.assertEqual((out.status, out.reason), (UNKNOWN, "stale"))
                            continue
                        self.assertEqual((out.tip, out.identity, out.version),
                                         (tip, snap.identity, snap.version))
                        self.assertEqual(out.status, solve(snap, tip, "ancestor(a,d)").status)
                        self.assertEqual(out.status == VERIFIED,
                                         out.recheck(snap, tip, "ancestor(a,d)", f"T{actor}"))
                    rows = tuple(store.db.execute("SELECT * FROM events ORDER BY n"))
                    added = 1 if writer == "revise" else 0
                    self.assertEqual(rows[:len(rows0)], rows0)
                    self.assertEqual(len(rows), len(rows0) + added)
                finally:
                    store.close()
            self.assertEqual(count, 140)

    def test_revision_during_search(self):
        calls = []

        def poll():
            calls.append(1)
            if len(calls) == 2:
                self.new_tip = self.store.append(
                    self.tip, [Record("parent(c,d)", "operator", 200, "RETRACT", 3)])
            return False
        txn = self.txn()
        txn.search(poll=poll)
        new_snap = self.store.read(self.new_tip)[0]
        self.assertEqual(txn.publish(new_snap, self.new_tip).reason, "stale")
        # Reentrant use from the callback aborts the transaction.
        t2 = self.txn()
        with self.assertRaises(RuntimeError):
            t2.search(poll=lambda: t2.step(np.zeros(2), {}))
        self.assertEqual((t2.closed, t2.held_bytes), ("aborted", 0))
        t3 = self.txn()
        t3.search()
        with self.assertRaises(RuntimeError):
            t3.publish(new_snap, self.new_tip, restart=True,
                       poll=lambda: t3.publish(self.snap, self.tip))
        self.assertEqual(t3.closed, "aborted")
        self.assertEqual(ledger_state(self.store, self.new_tip)[0][:len(self.before[0])],
                         self.before[0])

    def test_exhausted_budget_at_each_counter(self):
        # loop_steps: capped, then nothing is charged or stored.
        t = self.txn(b=budget(loop_steps=2))
        signals = self.run_loop(t, 3)
        self.assertEqual([s.decision for s in signals], [LOOP, SEARCH, SEARCH])
        self.assertEqual(signals[2].reason, "loop_steps")
        h = t.hidden()
        t.step(np.full(6, 5.0), {0: 1.0})
        self.assertEqual((t.usage().loop_steps, t.hidden().tolist()), (2, h.tolist()))
        z = self.txn(b=budget(loop_steps=0))
        self.assertEqual(z.step(np.ones(2), {0: 1.0}).reason, "loop_steps")
        self.assertIsNone(z.hidden())
        z.search()
        self.assertEqual(z.publish(self.snap, self.tip).status, VERIFIED)
        # rule_visits, proof_checks, depth, workspace_bytes.
        outcomes = {}
        for name, value in (("rule_visits", 0), ("rule_visits", 600), ("proof_checks", 0),
                            ("depth", 2), ("workspace_bytes", 0), ("workspace_bytes", 4096)):
            t = self.txn(b=budget(**{name: value}))
            t.search()
            outcomes[name, value] = t.publish(self.snap, self.tip)
        for (name, _), out in outcomes.items():
            self.assertEqual((out.status, out.reason, out.proof), (UNKNOWN, name, ()))
        self.assertEqual(self.txn(b=budget(depth=3)).search().status, "CANDIDATE")
        # workspace_bytes for the loop, the cache and memory.
        small = self.txn(b=budget(workspace_bytes=100))
        self.assertEqual(small.step(np.ones(4), {0: 1.0}).decision, LOOP)       # 32+16 bytes
        s = small.step(np.ones(4), {i: 0.0 for i in range(4)})                  # 32+32+64
        self.assertEqual((s.decision, s.reason), (SEARCH, "workspace_bytes"))
        self.assertEqual((small.scores(), small.held_bytes), ({0: 1.0}, 48))
        self.assertTrue(small.cache_put("k", 1.0))
        self.assertFalse(small.cache_put("long", "x" * 100))
        self.assertIsNone(small.cache_get("long"))
        with self.assertRaises(ValueError):
            self.txn(b=budget(workspace_bytes=47), memory={"S": np.zeros(6)})
        self.assertUnchanged()

    def test_partial_write(self):
        t = self.txn()
        t.step(np.ones(3), {0: 1.0})
        state = (t.hidden().tolist(), t.scores(), t.usage(), t.held_bytes)
        for hidden, logits in ((np.ones(3), {0: True}), (np.ones(3), {len(RULES): 1.0}),
                               (np.ones(4), {0: 1.0}), (np.ones(3), [1.0])):
            with self.assertRaises(ValueError):
                t.step(hidden, logits)
            self.assertEqual((t.hidden().tolist(), t.scores(), t.usage(), t.held_bytes), state)
        s = t.step(np.ones(3), {0: float("inf")})
        self.assertEqual((s.decision, s.reason), (SEARCH, "nonfinite"))
        self.assertEqual((t.hidden().tolist(), t.scores(), t.held_bytes), state[:2] + (state[3],))
        self.assertEqual(t.usage().loop_steps, 2)          # the pass ran, so it is charged
        self.assertTrue(t.cache_put("k", (1, 2)))
        held = t.held_bytes
        with self.assertRaises(ValueError):
            t.cache_put("k", (1, [2]))
        self.assertEqual((t.cache_get("k"), t.held_bytes), ((1, 2), held))
        tight = self.txn(b=budget(workspace_bytes=40))
        self.assertTrue(tight.cache_put("k", "abc"))
        self.assertFalse(tight.cache_put("k", "y" * 60))
        self.assertEqual(tight.cache_get("k"), "abc")
        # A rolled-back ledger batch is no revision: the open transaction stays current.
        with self.assertRaises(ValueError):
            self.store.append(self.tip, [Record("parent(a,c)", "s", 9), Record("parent(z,a)", "s", 9)])
        self.assertUnchanged()
        t.search()
        self.assertEqual(t.publish(*self.store.read(self.tip)[::2]).status, VERIFIED)

    def test_cancellation(self):
        t = self.txn()
        self.run_loop(t, 2)
        t.cancel()
        t.cancel()
        self.assertEqual((t.closed, t.held_bytes), ("cancelled", 0))
        for call in (lambda: t.step(np.ones(2), {}), t.search, lambda: t.publish(self.snap, self.tip),
                     t.hidden, lambda: t.cache_put("k", 1), lambda: t.propose(())):
            with self.assertRaises(ValueError):
                call()
        polls = []
        t2 = self.txn()
        r = t2.search(poll=lambda: polls.append(1) or len(polls) >= 3)
        self.assertEqual((r.status, r.reason, t2.closed, t2.held_bytes),
                         (UNKNOWN, "cancelled", "cancelled", 0))
        self.assertEqual(len(polls), 3)
        t3 = self.txn()
        t3.search(poll=t3.cancel)
        self.assertEqual(t3.closed, "cancelled")
        t4 = self.txn()
        t4.search()
        stale_snap = ancestor_snap(self.edges, version=99)
        out = t4.publish(stale_snap, self.tip, restart=True, poll=lambda: True)
        self.assertEqual((out.status, out.reason, t4.closed), (UNKNOWN, "cancelled", "cancelled"))
        self.assertUnchanged()

    def test_invalid_inputs(self):
        snap, tip = self.snap, self.tip
        for args in ((tuple(snap.facts), tip, "r", "ancestor(a,b)", AMPLE),
                     (snap, None, "r", "ancestor(a,b)", AMPLE),
                     (snap, "abc", "r", "ancestor(a,b)", AMPLE),
                     (snap, tip.upper(), "r", "ancestor(a,b)", AMPLE),
                     (snap, tip + "0", "r", "ancestor(a,b)", AMPLE),
                     (snap, tip.encode(), "r", "ancestor(a,b)", AMPLE),
                     (snap, tip, "", "ancestor(a,b)", AMPLE),
                     (snap, tip, 7, "ancestor(a,b)", AMPLE),
                     (snap, tip, "x" * 129, "ancestor(a,b)", AMPLE),
                     (snap, tip, "r", "ancestor(a)", AMPLE),
                     (snap, tip, "r", "foo(a,b)", AMPLE),
                     (snap, tip, "r", ("ancestor", "a"), AMPLE),
                     (snap, tip, "r", ["ancestor", "a", "b"], AMPLE),
                     (snap, tip, "r", "ancestor(a,b)", (1, 2, 3, 4, 5))):
            with self.assertRaises(ValueError, msg=args[1:4]):
                Transaction(*args)
        for memory in ([np.zeros(2)], {1: np.zeros(2)}, {"S": np.array([np.nan])},
                       {"S": np.array([object()])}, {"S": "abc"}):
            with self.assertRaises(ValueError):
                self.txn(memory=memory)
        t = self.txn()
        t.step(np.ones(2), {0: 1.0})
        usage = t.usage()
        for hidden, logits, rule in (("ab", {}, None), (None, {}, None), ([True], {}, None),
                                     ([1j, 2j], {}, None), ([], {}, None), ([[1.0], [1.0, 2.0]], {}, None),
                                     (np.ones(2), {-1: 0.0}, None), (np.ones(2), {"0": 0.0}, None),
                                     (np.ones(2), {0: "x"}, None), (np.ones(2), {}, (0.1, 0.1))):
            with self.assertRaises(ValueError):
                t.step(hidden, logits, rule)
        self.assertEqual(t.usage(), usage)
        for kw in ({"fair_every": -1}, {"fair_every": True}, {"base_score": float("nan")},
                   {"poll": 3}):
            with self.assertRaises(ValueError):
                t.search(**kw)
        with self.assertRaises(ValueError):
            t.publish(snap, tip)                           # nothing to publish yet
        t.search()
        with self.assertRaises(ValueError):
            t.step(np.ones(2), {0: 1.0})
        for bad in ((tuple(snap.facts), tip), (snap, "0" * 63), (snap, None)):
            with self.assertRaises(ValueError):
                t.publish(*bad)
        with self.assertRaises(ValueError):
            t.publish(snap, tip, restart="yes")
        self.assertIsNone(t.closed)
        self.assertEqual(t.publish(snap, tip).status, VERIFIED)
        self.assertUnchanged()

    def test_no_fact_admission_path(self):
        for name in ("Ledger", "Record", "transition", "sqlite3", "ledger"):
            self.assertFalse(hasattr(T, name), name)
        txn = self.txn()
        txn.search()
        out = txn.publish(self.snap, self.tip)
        self.assertEqual(out.status, VERIFIED)
        with self.assertRaises(ValueError):
            self.store.append(self.tip, [out])
        self.assertUnchanged()
        self.assertNotIn(("parent", "a", "d"), self.store.read(self.tip)[0].facts)


if __name__ == "__main__":
    unittest.main()
