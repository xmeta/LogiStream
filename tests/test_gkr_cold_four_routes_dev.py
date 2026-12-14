"""One common #208 cold-start/retained-history correctness check, not a cost trial."""
from dataclasses import asdict
import unittest
from unittest.mock import call, patch

from logistream.core.gkr import Context, Query, evaluate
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
