from dataclasses import replace
from random import Random
import unittest

from logistream.experiments.incremental_audit import IncrementalAudit
from pathlib import Path
import tempfile

from logistream.experiments.symbolic_baselines import (
    ClosureRoute, CommonVerifier, RawLog, SQLiteRoute, SearchRoute, Verdict, restore)
from logistream.experiments.versioned_rows import SparseSupports
from reproduction.unified_audit import forge

ROUTES = {"search": SearchRoute, "sqlite": SQLiteRoute, "closure": ClosureRoute}


def stream(seed, steps=60, nodes=9, slots=30):
    """Versions with cycles, duplicate supports, objections and withdrawals."""
    rng = Random(seed)
    for _ in range(steps):
        changes = []
        for _ in range(rng.randrange(1, 4)):
            fact = None if rng.randrange(5) == 0 else (
                rng.randrange(6) == 0, rng.randrange(nodes), rng.randrange(nodes))
            changes.append((rng.randrange(slots), fact))
        queries = [(rng.randrange(nodes), rng.randrange(nodes)) for _ in range(6)]
        yield changes, queries


def valid(memory, answer, query, expected):
    """Independent of CommonVerifier: a true outcome with a chain of live records."""
    if answer.tip != memory.tip or outcome(answer) != expected:
        return False
    x = query[0]
    for n in answer.path:
        fact = memory._fact(n)
        if not fact or fact[0] or fact[1] != x:
            return False
        x = fact[2]
    if answer.path and x != query[1]:
        return False
    return answer.objection is None or memory._fact(answer.objection) == (True, *query)


def outcome(answer):
    if type(answer) is Verdict:
        return answer.reachable, answer.objection is not None
    return bool(answer.path), answer.objection is not None


class Routes(unittest.TestCase):
    def test_outcomes_match_the_canonical_route(self):
        for seed in range(12):
            reference = SparseSupports()
            routes = {(name, proofs): make(proofs=proofs)
                      for name, make in ROUTES.items() for proofs in (True, False)}
            for changes, queries in stream(seed):
                for slot, fact in changes:
                    reference.update(slot, fact)
                    for route in routes.values():
                        route.update(slot, fact)
                for q in queries:
                    expected = reference.ask(*q)
                    for key, route in routes.items():
                        answer = route.ask(*q)
                        with self.subTest(seed=seed, route=key, query=q):
                            self.assertEqual(answer.tip, reference.tip)
                            self.assertEqual(outcome(answer), outcome(expected))

    def test_closure_rebuilds_only_after_the_first_answer(self):
        route = ClosureRoute()
        for slot, (x, y) in enumerate([(0, 1), (1, 2), (2, 3), (5, 6)]):
            route.update(slot, (False, x, y))
        self.assertEqual(route.rebuilt, 0)
        self.assertTrue(route.ask(0, 3).path)
        self.assertEqual(route.rebuilt, 4)
        route.update(1, None)  # nodes 0 and 1 reached 1
        self.assertFalse(route.ask(0, 3).path)
        self.assertEqual(route.rebuilt, 5)  # 0 rebuilt, 1 lost its only edge

    def test_self_reachability_needs_a_cycle(self):
        for name, make in ROUTES.items():
            route = make()
            route.update(0, (False, 1, 2))
            with self.subTest(name):
                self.assertFalse(route.ask(1, 1).path)
                route.update(1, (False, 2, 1))
                self.assertEqual(len(route.ask(1, 1).path), 2)


class Verifier(unittest.TestCase):
    def run_stream(self, seed, make):
        producer, verifier = make(), CommonVerifier()
        canonical, audit = SparseSupports(), IncrementalAudit()
        base, end, old = bytes(32), 0, bytes(32)
        counts = dict(questions=0, forged=0, valid_forgeries=0)
        for changes, queries in stream(seed):
            for slot, fact in changes:
                producer.update(slot, fact)
                canonical.update(slot, fact)
            history = producer.history
            self.assertTrue(verifier.advance(base, history[end:], producer.tip))
            self.assertTrue(audit.advance(base, history[end:], producer.tip))
            base, end = producer.tip, len(history)
            for q in queries:
                answer = producer.ask(*q)
                counts["questions"] += 1
                # The common verifier also accepts canonical evidence.
                self.assertTrue(verifier.verify(base, [(q, answer)]), (seed, q, answer))
                self.assertTrue(verifier.verify(base, [(q, canonical.ask(*q))]))
                expected = outcome(canonical.ask(*q))
                for bad in forge(answer, old):
                    counts["forged"] += 1
                    # A path extended along a self-loop is still a valid proof.
                    counts["valid_forgeries"] += valid(canonical, bad, q, expected)
                    self.assertEqual(verifier.verify(base, [(q, bad)]),
                                     valid(canonical, bad, q, expected), (seed, q, bad))
                # Everything the canonical audit rejects, the common one rejects too.
                for bad in forge(canonical.ask(*q), old):
                    self.assertFalse(audit.verify(base, [(q, bad)]))
                    if not valid(canonical, bad, q, expected):
                        self.assertFalse(verifier.verify(base, [(q, bad)]))
            old = base
        return counts

    def test_valid_answers_pass_and_forgeries_fail(self):
        for name, make in ROUTES.items():
            for seed in range(8):
                with self.subTest(route=name, seed=seed):
                    counts = self.run_stream(seed, make)
                    self.assertEqual(counts["forged"], 4 * counts["questions"])
                    self.assertLess(counts["valid_forgeries"], counts["questions"])

    def test_rejects_withdrawn_records_and_hidden_objections(self):
        producer, verifier = SearchRoute(), CommonVerifier()
        producer.update(0, (False, 1, 2))
        producer.update(1, (False, 2, 3))
        good = producer.ask(1, 3)
        producer.update(1, (False, 2, 4))
        producer.update(2, (False, 2, 3))
        producer.update(3, (True, 1, 3))
        self.assertTrue(verifier.advance(bytes(32), producer.history, producer.tip))
        stale = replace(good, tip=producer.tip, objection=5)  # record 2 is withdrawn
        self.assertFalse(verifier.verify(producer.tip, [((1, 3), stale)]))
        fresh = producer.ask(1, 3)
        self.assertEqual((fresh.path, fresh.objection), ((1, 4), 5))
        self.assertTrue(verifier.verify(producer.tip, [((1, 3), fresh)]))
        self.assertFalse(verifier.verify(producer.tip, [((1, 3), replace(fresh, objection=None))]))
        self.assertFalse(verifier.verify(producer.tip, [((1, 3), replace(fresh, path=()))]))

    def test_refuses_a_ledger_that_does_not_match_the_trusted_tip(self):
        producer, verifier = SearchRoute(), CommonVerifier()
        producer.update(0, (False, 1, 2))
        self.assertFalse(verifier.advance(bytes(32), producer.history, bytes(32)))
        self.assertFalse(verifier.verify(producer.tip, [((1, 2), producer.ask(1, 2))]))



class SQLiteWork(unittest.TestCase):
    def test_each_vertex_is_expanded_at_most_once(self):
        route = SQLiteRoute()
        slot = 0
        for x in range(200):  # a long chain
            route.update(slot, (False, x, x + 1))
            slot += 1
        route.update(slot, (False, 5, 5))  # a self-loop
        slot += 1
        for x in range(1000, 1600):  # unrelated edges
            route.update(slot, (False, x, x + 1))
            slot += 1
        for x in range(0, 200, 7):  # shortcuts make many paths
            route.update(slot, (False, x, x + 3))
            slot += 1
        for x in (150, 120):  # cycles back into the chain
            route.update(slot, (False, x, 10))
            slot += 1
        before = route.expanded
        self.assertEqual(route._hops(0, 200)[-1], 200)
        # Vertices 0..200 at most, never the unrelated ones, never twice.
        self.assertLessEqual(route.expanded - before, 201)
        before = route.expanded
        self.assertFalse(route._reachable(0, 1000))
        self.assertLessEqual(route.expanded - before, 201)
        before = route.expanded
        self.assertEqual(route.ask(5, 5).path, (route._record(5, 5),))
        self.assertEqual(route.expanded - before, 1)


class Restart(unittest.TestCase):
    def test_every_route_recovers_from_the_raw_log(self):
        for name, make in ROUTES.items():
            with tempfile.TemporaryDirectory() as d, self.subTest(route=name):
                log_path = Path(d) / "ledger.log"
                db = str(Path(d) / "edges.sqlite")
                opened = (lambda **k: SQLiteRoute(db, **k)) if name == "sqlite" else make
                route, log, end = opened(), RawLog(log_path), 0
                for changes, queries in stream(3):
                    for slot, fact in changes:
                        route.update(slot, fact)
                    log.append(route.history[end:])
                    end = len(route.history)
                    route.commit()
                    log.flush()
                log.close()
                expected = {q: route.ask(*q) for _, qs in stream(4) for q in qs}
                if name == "sqlite":
                    route.close()
                    again = restore(SQLiteRoute(db, resume=True), RawLog.load(log_path))
                else:
                    again = restore(make(), RawLog.load(log_path))
                self.assertEqual(again.tip, route.tip)
                for q, answer in expected.items():
                    self.assertEqual(again.ask(*q), answer)

    def test_a_torn_version_is_dropped_and_cut_before_appending(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ledger.log"
            route, log = SearchRoute(), RawLog(path)
            route.update(0, (False, 1, 2))
            log.append(route.history)
            log.flush()
            first = list(route.history)
            # A crash inside the next version: one whole record, one torn.
            route.update(1, (False, 2, 3))
            route.update(2, (False, 3, 4))
            log.append(route.history[1:2])
            log.file.write(route.history[2][:7])
            log.file.flush()
            log.close()
            self.assertEqual(RawLog.load(path), first)
            # Recover, append the next version, recover again.
            again = restore(SearchRoute(), RawLog.load(path))
            log = RawLog(path)
            again.update(1, (False, 2, 5))
            log.append(again.history[1:])
            log.flush()
            log.close()
            self.assertEqual(RawLog.load(path), again.history)
            third = restore(SearchRoute(), RawLog.load(path))
            self.assertEqual(third.tip, again.tip)
            self.assertTrue(third.ask(1, 5).path)

    def test_an_uncommitted_log_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "ledger.log"
            path.write_bytes(b'[0,[false,1,2]]\n[1,[fal')
            self.assertEqual(RawLog.load(path), [])
            RawLog(path).close()
            self.assertEqual(path.read_bytes(), b"")

    def test_sqlite_refuses_a_table_that_disagrees_with_the_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "edges.sqlite")
            route = SQLiteRoute(db)
            route.update(0, (False, 1, 2))
            route.update(1, (False, 2, 3))
            history = list(route.history)
            route.close()
            with self.assertRaises(ValueError):
                restore(SQLiteRoute(db, resume=True), history[:1])


if __name__ == "__main__":
    unittest.main()
