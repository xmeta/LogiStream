"""#77: same-evidence caller targets, not a raw-question parser or panel run."""
from dataclasses import replace
from hashlib import sha256
from itertools import product
import unittest

from logistream.core import faithfulness as fa
from logistream.core.semantic_core import Snapshot, verify
from tests.test_faithfulness_attribution_dev import ACTIVE, ASK, P, PEOPLE, QUESTIONS, REVERSE_ASK


# Reuse the public #118 source and its two fixed reference questions. The
# two synthetic rules make both targets provable from the very same premise;
# they are not a claim that the underlying relation is symmetric.
RAW_QUESTIONS = (ASK, REVERSE_ASK)
TARGETS = tuple(QUESTIONS[raw] for raw in RAW_QUESTIONS)
PREMISES = frozenset({P})
BASE = Snapshot(0, frozenset(), tuple((q, (P,)) for q in TARGETS))


class CallerTargetControl(unittest.TestCase):
    def test_same_evidence_and_valid_proofs_do_not_bind_raw_question(self):
        records = {}
        truth = {P: fa.SUPPORTED}  # Same for matched and crossed records.
        for i, target in enumerate(TARGETS):
            sem = fa.translate("lojban", ACTIVE, PEOPLE, target)
            reading, = sem.readings
            self.assertEqual((reading.premises, reading.query), (PREMISES, target))
            self.assertEqual(sem.provenance, fa.Provenance(
                sha256(ACTIVE).hexdigest(), "lojban", fa.FRONTEND, "caller"))
            # Supply each witness directly, not by asking the producer which
            # proposition its proof establishes.
            proof = ((P, -1, ()), (target, i, (0,)))
            snap = fa.reading_snapshot(BASE, reading)
            self.assertTrue(verify(snap, snap.identity, target, proof))
            formal = fa.formalize(BASE, reading, proof)
            self.assertEqual((formal.status, formal.derivable), (fa.VERIFIED, PREMISES | set(TARGETS)))
            verdict = fa.decide(BASE, sem, (formal,), truth)
            self.assertEqual((verdict.status, verdict.proposition, verdict.grounded),
                             (fa.ACCEPT, target, True))
            self.assertEqual(verdict.premise_truth, ((P, fa.SUPPORTED),))
            records[target] = sem, formal, verdict

        _, a, _ = records[TARGETS[0]]
        _, b, _ = records[TARGETS[1]]
        self.assertNotEqual(a.proof, b.proof)
        self.assertEqual(replace(a, proposition=b.proposition, proof=b.proof), b)

        labels = []
        for raw, target in product(RAW_QUESTIONS, TARGETS):
            with self.subTest(raw=raw, caller=target):
                _, other, verdict = records[target]
                wanted = QUESTIONS[raw]  # Reference only; not passed to the system.
                label = fa.outcome(verdict, frozenset({(PREMISES, wanted)}))
                self.assertEqual(label, "faithful_accept" if target == wanted else "unfaithful_accept")
                labels.append(label)
                if target != wanted:
                    sem_wanted, _, _ = records[wanted]
                    # Both records were verified under the same snapshot. The
                    # checker rejects reusing the other target's proof anyway.
                    crossed = fa.decide(BASE, sem_wanted, (other,), truth)
                    self.assertEqual((crossed.status, crossed.reason), (fa.REJECT, "target substitution"))
                    retargeted = replace(other, proposition=wanted)
                    relabeled = fa.decide(BASE, sem_wanted, (retargeted,), truth)
                    self.assertEqual((relabeled.status, relabeled.reason), (fa.REJECT, "invalid proof"))
        counts = fa.tally(labels)
        self.assertEqual((counts["n"], counts["counts"]["faithful_accept"],
                          counts["counts"]["unfaithful_accept"]), (4, 2, 2))
