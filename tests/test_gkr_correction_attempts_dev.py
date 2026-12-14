"""#208: distinguish attempted work from committed synthetic replay receipts."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from reproduction import gkr_correction_routes_dev as routes
from reproduction.gkr_correction_dev import BATCHES, day, observe


class StagedEvaluationError(Exception):
    """Injected failure, not a domain UNKNOWN answer."""


class CorrectionRouteAttemptBoundaries(unittest.TestCase):
    def test_eager_refresh_failure_after_first_subject_is_not_published(self):
        for route in ("full", "limited"):
            with self.subTest(route=route):
                replay = routes._Replay(route)
                for batch in BATCHES[:4]:
                    replay.publish(batch)
                old_state = replay.state
                old_trace = deepcopy(replay.trace)
                old_cells = deepcopy(old_state[2])
                attempts, completed = [], []
                fail = True

                def injected(store, query):
                    attempts.append(query.entity)
                    self.assertEqual(query.t_known, day(5))
                    self.assertEqual(tuple(store.log), (*old_state[1].log, *BATCHES[4]))
                    if fail and query.entity == "B":
                        raise StagedEvaluationError("injected after A")
                    answer = observe(store, query)
                    self.assertEqual(answer["deps"], ("ur",))
                    completed.append(query.entity)
                    return answer

                with patch.object(routes, "observe", side_effect=injected):
                    with self.assertRaisesRegex(StagedEvaluationError, "injected after A"):
                        replay.publish(BATCHES[4])
                    self.assertIs(replay.state, old_state)
                    self.assertEqual(replay.state[2], old_cells)
                    self.assertEqual(replay.trace, old_trace)
                    self.assertEqual(attempts, ["A", "B"])
                    self.assertEqual(completed, ["A"])
                    with self.assertRaisesRegex(ValueError, "outside published history"):
                        replay.read("A", 2, 5)

                    fail = False
                    replay.publish(BATCHES[4])

                # The publish trace records only the committed generation's
                # work. The externally observed attempt ledger includes retry.
                self.assertEqual(attempts, list("ABABC"))
                self.assertEqual(completed, list("AABC"))
                self.assertEqual(replay.trace[:-1], old_trace)
                self.assertEqual(replay.trace[-1]["refreshed"], list("ABC"))
                self.assertEqual(replay.state[0], 5)
                answer = replay.read("A", 2, 5)
                self.assertEqual((answer["status"], answer["deps"], answer["sources"]),
                                 ("UNKNOWN", ("ur",), ("audit-rule",)))

    def test_failed_lazy_miss_does_not_masquerade_as_reusable_unknown(self):
        replay = routes._Replay("lazy")
        replay.publish(BATCHES[0])
        before = deepcopy(replay.trace)
        attempts = []

        def injected(store, query):
            attempts.append(query.entity)
            if len(attempts) == 1:
                raise StagedEvaluationError("injected lazy miss")
            return observe(store, query)

        with patch.object(routes, "observe", side_effect=injected):
            with self.assertRaisesRegex(StagedEvaluationError, "injected lazy miss"):
                replay.read("B", 2, 1)
            self.assertNotIn("B", replay.state[2])
            self.assertEqual(replay.trace, before)
            first = replay.read("B", 2, 1)
            self.assertEqual((first["status"], first["deps"]), ("UNKNOWN", ("r",)))
            self.assertEqual(replay.read("B", 2, 1), first)

        self.assertEqual(attempts, ["B", "B"])
        self.assertEqual(replay.trace[-1]["reads"], [("B", "miss"), ("B", "hit")])
