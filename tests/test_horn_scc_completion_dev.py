import random
import unittest
from unittest.mock import patch

from reproduction import horn_scc_completion_dev as dev
from reproduction.horn_budget_solver import Meter, Query, make_index, oracle
from reproduction.horn_suspension_original_dev import run_suspended_original


class CompletionDevelopmentTests(unittest.TestCase):
    def test_same_candidate_with_and_without_scc_gate(self):
        q = Query(frozenset(), ((0, (1,)), (1, (0,)), (1, (2,))), 0)
        prod, _, _ = make_index(q, Meter(100))
        blocked = {0: 1, 1: 0, 2: 2}
        meter = Meter(100)
        meter.phase = "search"
        self.assertEqual(dev._closed_wait_cone(q, prod, set(), blocked, meter, scc=False),
                         {0, 1, 2})
        cone_work = meter.used
        self.assertIsNone(dev._closed_wait_cone(q, prod, set(), blocked, meter, scc=True))
        self.assertGreater(meter.used - cone_work, cone_work)
        del blocked[2]  # Pending external support is not an absent rule.
        for scc in (False, True):
            self.assertIsNone(dev._closed_wait_cone(q, prod, set(), blocked, meter, scc=scc))

    def test_scc_checkpoint_can_stop_with_unrelated_work_pending(self):
        # Q first waits on A. A's first route requests B; A's empty route
        # then resumes Q. B requests C, placing C's producer behind Q.
        # Q is waiting for itself when the checkpoint returns the closed SCC.
        q = Query(frozenset(), ((0, (1, 0)), (1, (2,)), (1, ()),
                               (2, (3,)), (3, ())), 0)
        real_check = dev.check_original
        with patch.object(dev, "check_original", wraps=real_check) as check:
            self.assertEqual(dev.run_completion_dev(q, 1000, mode="scc")[0], "NONDERIVED")
            check.assert_called_once()
            self.assertIs(check.call_args.args[0], q)
            self.assertEqual(check.call_args.args[1:3], (False, {0}))
        # Hide the alternative empty Q producer only from the search index. The independent checker must
        # reject the SCC certificate against the complete original input.
        q_plus = Query(q.facts, q.rules + ((0, ()),), q.goal)
        def incomplete(query, meter):
            p, c, e = make_index(query, meter)
            p[0].remove(len(query.rules) - 1)
            return p, c, e
        with patch.object(dev, "make_index", incomplete):
            self.assertEqual(dev.run_completion_dev(q_plus, 1000, mode="scc")[0], "INVALID")
        self.assertEqual(dev.run_completion_dev(q_plus, 1000, mode="scc")[0], "VERIFIED")

    def test_checkpoint_rechecks_blocker_after_fifo_resume(self):
        a, b, c, d, e = range(5)
        q = Query(frozenset(), ((a, (b,)), (b, (c, a)), (c, (d,)),
                                (c, ()), (d, (e,)), (e, ())), a)
        b_producer = 1

        # An independent full closure cannot tell whether we stopped early.
        closure = set(q.facts)
        while True:
            before = closure.copy()
            for head, body in q.rules:
                if all(premise in closure for premise in body):
                    closure.add(head)
            if closure == before:
                break
        self.assertEqual(closure, {c, d, e})

        real_cone = dev._closed_wait_cone
        for mode in ("cone", "scc"):
            with self.subTest(mode=mode):
                checkpoints = []

                def observe(query, producers, proven, blocked_on, meter, *, scc):
                    self.assertEqual(scc, mode == "scc")
                    reached, blocker = frozenset(proven), blocked_on.get(b_producer)
                    cut = real_cone(query, producers, proven, blocked_on, meter, scc=scc)
                    checkpoints.append((reached, blocker, None if cut is None else frozenset(cut)))
                    return cut

                with patch.object(dev, "_closed_wait_cone", observe), patch.object(
                    dev, "check_original", wraps=dev.check_original
                ) as check:
                    status, _ = dev.run_completion_dev(q, 1000, mode=mode)
                self.assertEqual(status, "VERIFIED" if q.goal in closure else "NONDERIVED")
                check.assert_called_once()
                self.assertIs(check.call_args.args[0], q)
                self.assertEqual(check.call_args.args[1:3], (False, {a, b}))

                # Match ordered states, not the number of FIFO checkpoints.
                prior = iter(checkpoints[:-1])
                self.assertTrue(any(c not in reached and blocker == c
                                    for reached, blocker, _ in prior), checkpoints)
                self.assertTrue(any(c in reached and blocker == c
                                    for reached, blocker, _ in prior), checkpoints)
                self.assertTrue(all(cut is None for _, _, cut in checkpoints[:-1]), checkpoints)
                reached, blocker, cut = checkpoints[-1]
                self.assertIn(c, reached)
                self.assertNotIn(e, reached)
                self.assertEqual((blocker, cut), (a, {a, b}))

    def test_support_withdrawal_and_common_budget(self):
        rules = ((0, (1,)), (1, (0,)), (1, (2,)), (9, ()))
        for facts, expected in (((), "NONDERIVED"), ((2,), "VERIFIED"), ((), "NONDERIVED")):
            q = Query(frozenset(facts), rules, 0)
            for mode in ("off", "cone", "scc"):
                with self.subTest(facts=facts, mode=mode):
                    status, ticks = dev.run_completion_dev(q, 1000, mode=mode)
                    self.assertEqual(status, expected)
                    self.assertEqual(dev.run_completion_dev(q, ticks - 1, mode=mode),
                                     ("UNKNOWN", ticks - 1))
                    self.assertEqual(dev.run_completion_dev(q, ticks, mode=mode), (status, ticks))
                    if mode == "off":
                        self.assertEqual((status, ticks), run_suspended_original(q, 1000))

    def test_development_differential(self):
        rng = random.Random(204)
        for _ in range(300):
            q = Query(frozenset(a for a in range(4) if rng.randrange(4) == 0),
                      tuple((rng.randrange(4), tuple(rng.randrange(4)
                             for _ in range(rng.randrange(4))))
                            for _ in range(rng.randrange(13))), rng.randrange(4))
            want = "VERIFIED" if oracle(q) else "NONDERIVED"
            for mode in ("off", "cone", "scc"):
                status, cost = dev.run_completion_dev(q, 10000, mode=mode)
                self.assertEqual(status, want)
                for cap in (0, cost - 1, cost, cost + 1):
                    status, used = dev.run_completion_dev(q, cap, mode=mode)
                    self.assertIn(status, ("UNKNOWN", want))
                    self.assertLessEqual(used, cap)
                    if mode == "off":
                        self.assertEqual((status, used), run_suspended_original(q, cap))
