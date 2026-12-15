"""#118: public synthetic controls, not a parser defect or a cause classifier."""
from dataclasses import replace
from hashlib import sha256
import unittest

from logistream.core import faithfulness as fa
from logistream.core.semantic_core import Snapshot, verify


PEOPLE = frozenset({"mira", "reno"})
ACTIVE = b"la .mira. prami la .reno."
PASSIVE = b"la .mira. se prami la .reno."
ASK = b"xu la .mira. prami la .reno."
REVERSE_ASK = b"xu la .reno. prami la .mira."

P = ("prami", "mira", "reno")
Q = ("likes", "mira", "reno")
# Handwritten source annotations. Neither the question bytes nor these
# annotations are inputs to the caller-IR adapter or the proof checker.
ASSERTIONS = {ACTIVE: frozenset({P}), PASSIVE: frozenset({("prami", "reno", "mira")})}
QUESTIONS = {ASK: Q, REVERSE_ASK: ("likes", "reno", "mira")}
BASE = Snapshot(0, frozenset(), ((Q, (P,)),))
PROOF = ((P, -1, ()), (Q, 0, (0,)))


class AttributionControls(unittest.TestCase):
    def test_missing_assumption_record_is_not_a_broken_proof(self):
        sem = fa.translate("lojban", ACTIVE, PEOPLE, Q)
        reading, = sem.readings
        checked = fa.formalize(BASE, reading, proof=PROOF)
        self.assertEqual((checked.status, checked.assumptions), (fa.VERIFIED, frozenset({P})))

        # Remove only the bookkeeping for the reachable leaf, never the leaf.
        missing = replace(checked, assumptions=frozenset())
        snap = fa.reading_snapshot(BASE, reading)
        self.assertTrue(verify(snap, missing.identity, Q, missing.proof))
        rejected = fa.decide(BASE, sem, (missing,), {P: fa.REFUTED})
        self.assertEqual((rejected.status, rejected.reason), (fa.REJECT, "assumption mismatch"))
        self.assertEqual(rejected, fa.decide(BASE, sem, (missing,), {P: fa.SUPPORTED}))

        # Restore the record, not the proof. Lack of support is not refutation.
        for truth, expected in (({}, fa.UNASSESSED), ({P: fa.REFUTED}, fa.REFUTED),
                                ({P: fa.SUPPORTED}, fa.SUPPORTED)):
            with self.subTest(expected=expected):
                verdict = fa.decide(BASE, sem, (checked,), truth)
                self.assertEqual((verdict.status, verdict.proposition), (fa.ACCEPT, Q))
                self.assertEqual(verdict.premise_truth, ((P, expected),))
                self.assertEqual(verdict.grounded, expected == fa.SUPPORTED)

    def test_unfaithful_accept_does_not_locate_the_mismatch(self):
        active = fa.translate("lojban", ACTIVE, PEOPLE, Q)
        passive = fa.translate("lojban", PASSIVE, PEOPLE, Q)
        self.assertEqual(passive.readings[0].premises, ASSERTIONS[PASSIVE])
        # Deliberately inject the active reading under the passive source.
        # The real frontend above did not make this error.
        swapped = replace(passive, readings=active.readings)

        cases = (
            (active, ACTIVE, ASK, (True, True), "faithful_accept"),
            (swapped, PASSIVE, ASK, (False, True), "unfaithful_accept"),
            (active, ACTIVE, REVERSE_ASK, (True, False), "unfaithful_accept"),
        )
        verdicts = []
        for sem, fact, question, matches, label in cases:
            record = fa.formalize(BASE, sem.readings[0], proof=PROOF)
            verdict = fa.decide(BASE, sem, (record,), {P: fa.SUPPORTED})
            verdicts.append(verdict)
            with self.subTest(fact=fact, question=question):
                self.assertEqual((record.status, verdict.status), (fa.VERIFIED, fa.ACCEPT))
                self.assertEqual(verdict.provenance.source_sha256, sha256(fact).hexdigest())
                self.assertEqual(verdict.provenance.query_origin, "caller")
                assertions, asked = verdict.reading_ir[0]
                expected = ASSERTIONS[fact], QUESTIONS[question]
                self.assertEqual((assertions == expected[0], asked == expected[1]), matches)
                self.assertEqual(fa.outcome(verdict, frozenset({expected})), label)
        # Without the independent question reference, these are indistinguishable.
        self.assertEqual(verdicts[0], verdicts[2])
