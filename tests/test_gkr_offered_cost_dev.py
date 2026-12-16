"""#208: synthetic accounting counterexamples, not a benchmark or decision rule.

Every route supplies the same public #215 answers. A-D inject artificial tick
charges and failures *after* replay; they are not labels for the four routes.
One tick counter serves as both charge and completion coordinate only here.
"""
import unittest
from typing import NamedTuple

from reproduction import gkr_correction_routes_dev as routes
from reproduction.gkr_correction_attempt_receipt_dev import _same
from reproduction.gkr_correction_dev import BATCHES
from tests.test_gkr_correction_dev import expected_answer


CAP = 10
TIMEOUT = object()


class Summary(NamedTuple):
    offered: int
    correct: int
    timed_out: int
    wrong: int
    consumed: int
    p95_correct_tick: int | None


def _account(expected, attempts):
    """Test-only: one terminal attempt per offer; match the entire answer."""
    completed = []
    consumed = timed_out = wrong = 0
    for oracle, (charge, answer) in zip(expected, attempts, strict=True):
        if type(charge) is not int or not 0 < charge <= CAP:
            raise ValueError("invalid synthetic charge")
        consumed += charge
        if answer is TIMEOUT:
            if charge != CAP:
                raise ValueError("timeout before synthetic cap")
            timed_out += 1
        elif _same(answer, oracle):
            completed.append(charge)
        else:
            wrong += 1
    # Nearest rank over offers, not the conditional distribution of successes.
    # An unattained rank has no observed tick, even when the cap was charged.
    n = len(expected)
    rank = (95 * n + 99) // 100
    p95 = sorted(completed)[rank - 1] if 0 < rank <= len(completed) else None
    return Summary(n, len(completed), timed_out, wrong, consumed, p95)


class OfferedCost(unittest.TestCase):
    def test_same_charge_different_completion_and_lower_charge_worse_tail(self):
        expected = tuple(expected_answer(label, 2) for label in ("original", "missing", "corrected"))
        for route in routes.ROUTES:
            with self.subTest(route=route):
                replay = routes._Replay(route)
                for batch in BATCHES[:2]:
                    replay.publish(batch)
                old = replay.read("A", 2, 1)  # historical, after correction
                missing = replay.read("B", 2, 2)  # genuine domain UNKNOWN
                current = replay.read("A", 2, 2)
                # A and B consume 12 each, but A's successful-only mean (1 vs 4)
                # hides the censored offer. C trades a lower total for a later tail.
                a = _account(expected, [(1, old), (1, missing), (CAP, TIMEOUT)])
                b = _account(expected, [(4, old), (4, missing), (4, current)])
                c = _account(expected, [(1, old), (2, missing), (8, current)])
                d = _account(expected, [(3, old), (2, old), (3, current)])  # invent B's value
                self.assertEqual(a, Summary(3, 2, 1, 0, 12, None))
                self.assertEqual(b, Summary(3, 3, 0, 0, 12, 4))
                self.assertEqual(c, Summary(3, 3, 0, 0, 11, 8))
                self.assertEqual(d, Summary(3, 2, 0, 1, 8, None))
                # Neither a correct status nor a correct value alone suffices.
                for wrong in (dict(missing, reason="other"), dict(missing, sources=())):
                    self.assertEqual(_account(expected, [(3, old), (2, wrong), (3, current)]), d)

    def test_attained_rank_is_not_a_correctness_gate(self):
        oracle = expected_answer("missing", 2)
        offers = (oracle,) * 20
        # 19 of 20 correct answers attain rank 19, not full correctness.
        attempts = [(CAP, TIMEOUT), (7, oracle)] + [(1, oracle)] * 18
        self.assertEqual(_account(offers, attempts), Summary(20, 19, 1, 0, 35, 7))
        attempts[1] = (CAP, TIMEOUT)
        self.assertEqual(_account(offers, attempts), Summary(20, 18, 2, 0, 38, None))
        with self.assertRaises(ValueError):
            _account(offers, attempts[1:])  # do not silently drop a timeout
