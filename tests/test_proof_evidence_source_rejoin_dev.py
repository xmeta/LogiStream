"""#74/#44: checked proof shape and current source projection are separate."""
from dataclasses import replace
from fractions import Fraction as F
import unittest

from logistream.core.ledger import GENESIS, Ledger, Record, parse
from logistream.core.semantic_core import verify
from logistream.core.witness import WitnessSession
from reproduction.proof_evidence import Estimate, Identity, project


TIME, MODEL = 7, "origin-rejoin-dev"
AB = Record("parent(a,b)", "sensor-ab", TIME)
BC = Record("parent(b,c)", "sensor-bc", TIME)
CD = Record("parent(c,d)", "sensor-cd", TIME)
AC = Record("parent(a,c)", "sensor-ac", TIME)
NEW_BC = Record(BC.raw, "replacement-bc", TIME, "OBSERVED")
Q, OTHER = "ancestor(a,c)", "ancestor(a,d)"


def control(record, verb, i):
    return Record(record.raw, "operator", 12, verb, i)


def estimate(tip, i, record, low, high):
    return Estimate(tip, i, Identity(parse(record.raw, "parent"), TIME, MODEL), (low, high))


def checks_body(answer, snapshot, query):
    return verify(snapshot, snapshot.identity, parse(query, "ancestor"), answer.proof, 128)


def emit(store, tip, query, answer, estimates):
    return project(store, tip, query, (answer,), estimates, TIME, MODEL)


class ProofEvidenceSourceRejoin(unittest.TestCase):
    def setUp(self):
        self.store = Ledger(":memory:")
        self.addCleanup(self.store.close)
        self.session = WitnessSession()

    def start(self, records):
        admissions = tuple(control(r, "ADMIT", i) for i, r in enumerate(records, 1))
        tip = self.store.append(GENESIS, records + admissions)
        snap = self.store.read(tip)[0]
        return tip, snap, self.session.query(snap, tip, Q)

    def joined(self, tip, query, answer, estimates, path, sources, bounds):
        result = emit(self.store, tip, query, answer, estimates)
        self.assertEqual(result["status"], "OK")
        self.assertEqual(result["tip"], tip)
        support = result["support"]
        self.assertEqual(support["paths"], (path,))
        self.assertEqual(tuple(x.source for x in support["origins"]), sources)
        self.assertEqual(support["outer"], bounds)
        self.assertEqual(support["exact"], bounds)
        return result

    def first_two_estimates(self, tip):
        return (estimate(tip, 1, AB, F(4, 5), F(9, 10)),
                estimate(tip, 2, BC, F(3, 5), F(7, 10)))

    def test_origin_replaced_two_edge_body_survives(self):
        tip0, snap0, old = self.start((AB, BC, CD))
        old_rows = self.first_two_estimates(tip0)
        prior = self.joined(tip0, Q, old, old_rows, (1, 2),
                            (AB.source, BC.source), (F(2, 5), F(7, 10)))
        # Six existing rows; the replacement is raw occurrence 8, not ADMIT 9.
        tip = self.store.append(tip0, (control(BC, "RETRACT", 2), NEW_BC,
                                       control(NEW_BC, "ADMIT", 8)))
        snap, records, _ = self.store.read(tip)
        self.assertEqual((snap.facts, snap.rules), (snap0.facts, snap0.rules))
        self.assertEqual((records[1], records[7]), (BC, NEW_BC))
        self.assertFalse(old.recheck(snap, tip, Q))
        # Reuse the existing solver, not a proposed cache or a rewritten receipt.
        self.assertTrue(checks_body(old, snap, Q))
        current = self.session.query(snap, tip, Q)
        self.assertEqual(current.proof, old.proof)
        self.assertTrue(current.recheck(snap, tip, Q))

        # The obsolete result looks structurally applicable but would name ID 2.
        self.assertEqual(prior["support"]["paths"], ((1, 2),))
        current_a = estimate(tip, 1, AB, F(4, 5), F(9, 10))
        current_b = estimate(tip, 8, NEW_BC, F(2, 5), F(3, 5))
        self.assertEqual(emit(self.store, tip, Q, current,
                              (current_a, replace(old_rows[1], tip=tip))),
                         {"status": "UNKNOWN", "reason": "binding"})
        same_numbers = estimate(tip, 8, NEW_BC, F(3, 5), F(7, 10))
        still_same = self.joined(tip, Q, current, (current_a, same_numbers), (1, 8),
                                 (AB.source, NEW_BC.source), (F(2, 5), F(7, 10)))
        self.assertEqual(still_same["support"]["outer"], prior["support"]["outer"])
        self.joined(tip, Q, current, (current_a, current_b), (1, 8),
                    (AB.source, NEW_BC.source), (F(1, 5), F(3, 5)))

    def test_proof_lost_fallback_to_alternate_then_no_support(self):
        tip0, _, old = self.start((AB, BC, CD, AC))
        self.joined(tip0, Q, old, (estimate(tip0, 4, AC, F(7, 10), F(8, 10)),),
                    (4,), (AC.source,), (F(7, 10), F(4, 5)))
        tip = self.store.append(tip0, (control(AC, "RETRACT", 4),))
        snap = self.store.read(tip)[0]
        self.assertFalse(checks_body(old, snap, Q))
        fallback = self.session.query(snap, tip, Q)
        self.assertNotEqual(fallback.proof, old.proof)
        self.joined(tip, Q, fallback, self.first_two_estimates(tip), (1, 2),
                    (AB.source, BC.source), (F(2, 5), F(7, 10)))

        final = self.store.append(tip, (control(BC, "RETRACT", 2),))
        last = self.store.read(final)[0]
        self.assertFalse(checks_body(old, last, Q))
        self.assertFalse(checks_body(fallback, last, Q))
        absent = self.session.query(last, final, Q)
        self.assertEqual(absent.status, "NONDERIVED")
        self.assertEqual(emit(self.store, final, Q, absent, ()),
                         {"status": "UNKNOWN", "reason": "proof"})

    def test_same_tip_query_change_cannot_borrow_valid_proof(self):
        tip, snap, old = self.start((AB, BC, CD))
        self.assertTrue(old.recheck(snap, tip, Q))
        row_a, row_b = self.first_two_estimates(tip)
        row_c = estimate(tip, 3, CD, F(9, 10), F(1))
        for request, estimates, path, sources, bounds in (
            ("ancestor(b,c)", (row_b,), (2,), (BC.source,), (F(3, 5), F(7, 10))),
            (OTHER, (row_a, row_b, row_c), (1, 2, 3),
             (AB.source, BC.source, CD.source), (F(3, 10), F(7, 10))),
        ):
            with self.subTest(request=request):
                old = self.session.query(snap, tip, Q)
                self.assertFalse(checks_body(old, snap, request))
                new = self.session.query(snap, tip, request)
                self.assertNotEqual(old.query, new.query)
                self.joined(tip, request, new, estimates, path, sources, bounds)
                self.assertEqual(
                    emit(self.store, tip, request, replace(old, query=new.query), estimates),
                    {"status": "UNKNOWN", "reason": "proof"},
                )


if __name__ == "__main__":
    unittest.main()
