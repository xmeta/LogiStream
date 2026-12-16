"""#74: current proof structure does not revive a retired evidence occurrence."""
from dataclasses import replace
from fractions import Fraction
import unittest

from logistream.core.ledger import GENESIS, Ledger, Record, solve
from reproduction.proof_evidence import AxiomLeaf, AxiomScope, Endpoint, Estimate, Identity, project


class ProofEvidenceOriginRevision(unittest.TestCase):
    def test_current_tip_does_not_rebind_an_inactive_original(self):
        # Reuse the public direct ancestor(a,c) fixture. The reports are
        # identical, not two independent observations; only one is ever active.
        report = Record("parent(a,c)", "sensor0", 7)
        query = "ancestor(a,c)"
        key = Identity(("parent", "a", "c"), 7, "M")
        bounds = (Fraction(2, 5), Fraction(3, 5))

        for operation in ("RETRACT", "EXPIRE"):
            with self.subTest(operation=operation):
                store = Ledger(":memory:")
                self.addCleanup(store.close)
                admission = Record(report.raw, "operator", 9, "ADMIT", 1)
                old_tip = store.append(GENESIS, (report, report, admission))
                old, _, _ = store.read(old_tip)
                old_answer = solve(old, old_tip, query)
                old_estimate = Estimate(old_tip, 1, key, bounds)
                prior = project(store, old_tip, query, (old_answer,), (old_estimate,), 7, "M")
                self.assertEqual(prior["support"]["paths"], ((1,),))
                self.assertEqual(prior["support"]["outer"], bounds)
                prior_axiom = self.project_axiom(store, old_tip, query, old_answer, old, 1, key)
                self.assertEqual(prior_axiom["support"]["axiom_sources"], ((1, report),))

                tip = store.append(old_tip, (
                    replace(admission, acquired=10, status=operation),
                    replace(admission, acquired=10, ref=2),
                ))
                snapshot, records, _ = store.read(tip)
                answer = solve(snapshot, tip, query)
                self.assertEqual((old.facts, old.rules), (snapshot.facts, snapshot.rules))
                self.assertEqual(records[:2], (report, report))
                self.assertEqual(old_answer.proof, answer.proof)
                self.assertTrue(answer.recheck(snapshot, tip, query))

                args = (store, tip, query, (answer,))
                active = Estimate(tip, 2, key, bounds)
                result = project(*args, (active,), 7, "M")
                self.assertEqual(result["support"]["paths"], ((2,),))
                self.assertEqual(result["support"]["outer"], bounds)
                self.assertEqual(result["support"]["origins"][0].estimate, active)
                # Same current proof, tip, event identity and numeric bounds.
                # Changing only the occurrence number must fail.
                stale = replace(old_estimate, tip=tip)
                self.assertEqual(project(*args, (stale,), 7, "M"),
                                 {"status": "UNKNOWN", "reason": "binding"})

                # Even a matching scope/snapshot and caller-supplied leaf
                # cannot authorize an inactive occurrence by updating its tip.
                for event, accepted in ((2, True), (1, False)):
                    got = self.project_axiom(store, tip, query, answer, snapshot, event, key)
                    if accepted:
                        self.assertEqual(got["support"]["paths"], ((2,),))
                        self.assertEqual(got["support"]["axiom_sources"], ((2, report),))
                    else:
                        self.assertEqual(got, {"status": "UNKNOWN", "reason": "axiom_binding"})

    @staticmethod
    def project_axiom(store, tip, query, answer, snapshot, event, key):
        endpoint = Endpoint(tip, event, key)
        scope = AxiomScope("T", tip, snapshot, (endpoint,))
        return project(store, tip, query, (answer,), (), key.time, key.model,
                       scope=scope, axioms=(AxiomLeaf(scope, endpoint),))
