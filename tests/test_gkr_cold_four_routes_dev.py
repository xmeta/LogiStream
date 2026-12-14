"""One common #208 cold-start/retained-history correctness check, not a cost trial."""
from dataclasses import asdict
from datetime import date
import unittest
from unittest.mock import call, patch

from logistream.core.gkr import Context, Fact, Query, Retraction, Rule, Store, evaluate
from reproduction import gkr_cold_rebuild_dev as cold, gkr_correction_routes_dev as routes


def _query(person, known):
    return Query(person, "age", cold.VALID, known, Context("UTC"))


def _oracle(store, query):
    # Fresh evaluation on the physically separate raw prefix for the requested
    # knowledge day, not the route's live state, cached cell or source scan.
    result = evaluate(store, query)
    sources = tuple(store._ids[rid].evidence for rid in result.deps)
    return dict(asdict(result), sources=sources)


class ColdFourRoutes(unittest.TestCase):
    def test_same_cold_start_correction_and_retained_history(self):
        old, current = cold.OLD_KNOWN, cold.CURRENT_KNOWN
        a_old, a_now = _query("A", old), _query("A", current)
        b_old, b_now = _query("B", old), _query("B", current)
        steps = (
            (old, cold.OLD_IDS, (a_old, b_old)),
            (current, cold.CURRENT_IDS, (a_now, a_old, a_now, b_now)),
        )
        prefix = {known: cold._rebuild(len(ids))[0] for known, ids, _ in steps}
        # The hand-written answer landmarks guard against a common oracle error.
        for q, status, value in ((a_old, "VALUE", 26), (a_now, "VALUE", 25),
                                 (b_old, "UNKNOWN", None), (b_now, "UNKNOWN", None)):
            observed = _oracle(prefix[q.t_known], q)
            self.assertEqual((observed["status"], observed["value"]), (status, value))

        refreshes = dict(direct=("", ""), full=("ABC", "ABC"),
                         limited=("ABC", "A"), lazy=("", ""))
        paths = dict(
            direct=(("direct", "direct"), ("direct", "history", "direct", "direct")),
            full=(("hit", "hit"), ("hit", "history", "hit", "hit")),
            limited=(("hit", "hit"), ("hit", "history", "hit", "hit")),
            lazy=(("miss", "miss"), ("miss", "history", "hit", "hit")),
        )
        self.assertEqual(routes.ROUTES, ("direct", "full", "limited", "lazy"))
        for arm in routes.ROUTES:
            replay = routes._Replay(arm)
            epoch, empty, cells = replay.state
            self.assertEqual((epoch, tuple(empty.log), empty._ids, cells), (0, (), {}, {}))
            for i, (known, ids, requests) in enumerate(steps):
                with self.subTest(arm=arm, cut=known):
                    before = replay.state[1]
                    n = len(before.log)
                    delta = tuple(cold._decode(raw) for raw in cold.RAW[n:len(ids)])
                    staged = routes._stage(before, delta)
                    raw = tuple(prefix[known].log)
                    self.assertEqual(tuple(staged.log), raw)
                    self.assertEqual(tuple(staged._ids), ids)
                    wanted_paths = paths[arm][i]
                    with patch.object(routes, "observe", wraps=routes.observe) as observed:
                        replay._commit(staged, delta, cold.VALID)
                        self.assertIs(replay.state[1], staged)
                        self.assertEqual(observed.call_args_list, [
                            call(staged, _query(p, known)) for p in refreshes[arm][i]
                        ])
                        observed.reset_mock()
                        for q in requests:
                            got = replay._read(q, cold.VALID)
                            self.assertEqual(got, _oracle(prefix[q.t_known], q), q)
                        self.assertEqual(observed.call_args_list, [
                            call(staged, q) for q, path in zip(requests, wanted_paths)
                            if path != "hit"
                        ])
                    self.assertEqual(tuple(path for _, path in replay.trace[-1]["reads"]),
                                     wanted_paths)
                    self.assertEqual(tuple(staged.log), raw)
                    self.assertEqual(tuple(staged._ids), ids)

    def test_old_knowledge_recovers_exact_sources_after_equal_value_withdrawal(self):
        first, additional, withdrawn = (date(2026, 1, d) for d in (1, 2, 3))
        a_birth, b_birth = date(2000, 1, 1), date(1990, 1, 1)
        batches = (
            (Rule("r", "*", first, "UTC", "age rule", "Verified",
                  "age", "completed_years", 1, first),
             Fact("a1", "A", first, "UTC", "first record", "Observed",
                  "birth_date", a_birth, first),
             Fact("b", "B", first, "UTC", "unrelated record", "Observed",
                  "birth_date", b_birth, first)),
            (Fact("a2", "A", additional, "UTC", "independent record", "Observed",
                  "birth_date", a_birth, first),),
            (Retraction("u", "A", withdrawn, "UTC", "withdrawal", "Observed", "a1"),),
        )
        a0, a1, a2 = (_query("A", k) for k in (first, additional, withdrawn))
        b0, b1, b2 = (_query("B", k) for k in (first, additional, withdrawn))
        schedule = ((a0, b0), (a1, b1), (a2, a0, a1, a2, b2))
        # Identical value and status do not imply that the answer is reusable.
        origins = {
            a0: (26, ("r", "a1"), ("age rule", "first record")),
            a1: (26, ("r", "a1", "a2"), ("age rule", "first record", "independent record")),
            a2: (26, ("r", "u", "a2"), ("age rule", "withdrawal", "independent record")),
            **{q: (36, ("r", "b"), ("age rule", "unrelated record")) for q in (b0, b1, b2)},
        }
        per_cut = {}
        raw = ()
        for batch in batches:
            raw += batch
            store = Store()
            for row in raw:
                store.append(row)
            per_cut[batch[0].known_at] = store

        for arm in routes.ROUTES:
            replay = routes._Replay(arm)
            for i, (batch, requests) in enumerate(zip(batches, schedule)):
                staged = routes._stage(replay.state[1], batch)
                replay._commit(staged, batch, cold.VALID)
                with self.subTest(arm=arm, cut=batch[0].known_at), patch.object(
                    routes, "observe", wraps=routes.observe,
                ) as observed:
                    for q in requests:
                        expected = _oracle(per_cut[q.t_known], q)
                        value, deps, sources = origins[q]
                        self.assertEqual((expected["status"], expected["value"],
                                          expected["deps"], expected["sources"]),
                                         ("VALUE", value, deps, sources))
                        self.assertEqual(replay._read(q, cold.VALID), expected, q)
                    if i == 2:
                        evaluated = {
                            "direct": requests, "full": (a0, a1),
                            "limited": (a0, a1), "lazy": (a2, a0, a1),
                        }[arm]
                        self.assertEqual(observed.call_args_list,
                                         [call(staged, q) for q in evaluated])
                    self.assertEqual(tuple(staged.log), tuple(per_cut[batch[0].known_at].log))
