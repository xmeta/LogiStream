from dataclasses import replace
import unittest

from logistream.core import faithfulness as fa
from logistream.core.semantic_core import Snapshot
from reproduction.witness_label_boundary_dev import LeafLabel, Observation, Provenance, Scope, evaluate_plan, plan_key, project

A = ("prami", "vepa", "nemi")
B = ("parent", "vepa", "nemi")
GOAL = ("likes", "vepa", "nemi")
BASE = Snapshot(7, frozenset(), ((GOAL, (A,)), (GOAL, (B,))))
READING = fa.Reading("r", frozenset((A, B)), GOAL)
SCOPE = Scope(BASE.identity, fa.reading_snapshot(BASE, READING).identity, "synthetic-v1", 7, GOAL, "+")
PROOF_A = ((A, -1, ()), (GOAL, 0, (0,)))
PROOF_B = ((B, -1, ()), (GOAL, 1, (0,)))
BAD_B = ((B, -1, ()), (GOAL, 0, (0,)))


def project_row(proof, labels):
    return project(BASE, READING, SCOPE, proof, labels)


A_LABEL = LeafLabel(SCOPE, A, fa.REFUTED, Provenance("oracle-a", "a" * 64))
B_LABEL = LeafLabel(SCOPE, B, fa.SUPPORTED, Provenance("oracle-b", "b" * 64))
PLAN = ("slot-1", "slot-2", "slot-3")
KEY = plan_key(PLAN, SCOPE)


class WitnessLabelTests(unittest.TestCase):
    def test_used_leaf_and_truthful_fault_markers(self):
        first = project_row(PROOF_A, (A_LABEL, B_LABEL))
        alternate = project_row(PROOF_B, (A_LABEL, B_LABEL))
        self.assertEqual(first["leaves"], ((A, fa.REFUTED, (("oracle-a", "a" * 64),)),))
        self.assertEqual(alternate["fault_axis"], "NO_OBSERVED_PREMISE_FAULT")
        self.assertEqual(first["fault_axis"], "REFUTED_USED_PREMISE")
        self.assertEqual(alternate["annotation_axis"], "PREMISE_TRUTH")
        self.assertNotEqual(first["witness"], alternate["witness"])
        self.assertEqual(first, project_row(PROOF_A, (A_LABEL, replace(B_LABEL, status=fa.REFUTED))))
        self.assertEqual(first["alternatives"], "UNOBSERVED")
        self.assertEqual(first["conclusion_truth"], fa.UNASSESSED)

    def test_scope_is_typed_and_binds_order_context_and_polarity(self):
        class Lookalike:
            pass

        for scope in (replace(SCOPE, version=7.0), replace(SCOPE, version=True),
                      replace(SCOPE, context=""), replace(SCOPE, polarity="-"), Lookalike()):
            row = project(BASE, READING, scope, PROOF_B, (B_LABEL,))
            self.assertEqual(row["observation"], "MALFORMED_SCOPE")
            self.assertFalse(row["eligible"])
        swapped = replace(SCOPE, query=(GOAL[0], GOAL[2], GOAL[1]))
        self.assertEqual(project(BASE, READING, swapped, PROOF_B, (B_LABEL,))["observation"],
                         "SCOPE_MISMATCH")
        wrong_predicate = replace(SCOPE, query=("prami", *GOAL[1:]))
        self.assertEqual(project(BASE, READING, wrong_predicate, PROOF_B, (B_LABEL,))["observation"],
                         "SCOPE_MISMATCH")
        wrong_context = replace(B_LABEL, scope=replace(SCOPE, context="elsewhere"))
        row = project_row(PROOF_B, (wrong_context,))
        self.assertEqual((row["observation"], row["leaves"], row["fault_axis"]),
                         ("OBSERVED", ((B, fa.UNASSESSED, ()),), "UNASSESSED"))

    def test_malformed_opposite_claim_and_proof_fail_closed(self):
        opposite = replace(B_LABEL, status=fa.REFUTED)
        for bad in (replace(opposite, provenance=True),
                    replace(opposite, provenance=Provenance("", "a" * 64)),
                    replace(opposite, scope=replace(SCOPE, version=7.0)),
                    vars(opposite)):
            row = project_row(PROOF_B, (B_LABEL, bad))
            self.assertEqual(row["observation"], "MALFORMED_ORACLE")
            self.assertFalse(row["eligible"])
        for malformed in ((), ((B, -1, ()), (GOAL, True, (0,))), list(PROOF_B)):
            self.assertEqual(project_row(malformed, (B_LABEL,))["observation"], "MALFORMED_PROOF")

    def test_independent_conflict_and_rejected_proof(self):
        opposite = replace(B_LABEL, status=fa.REFUTED, provenance=Provenance("oracle-c", "c" * 64))
        bad = project_row(BAD_B, (B_LABEL,))
        self.assertEqual((bad["observation"], bad["fault_axis"], bad["leaves"]),
                         ("INVALID_PROOF", "PROOF", ()))
        conflict = project_row(PROOF_B, (B_LABEL, opposite))
        self.assertEqual(conflict["leaves"], ((B, "CONFLICT",
                         (("oracle-b", "b" * 64), ("oracle-c", "c" * 64))),))
        self.assertFalse(conflict["eligible"])
        self.assertEqual(conflict["fault_axis"], "UNASSESSED")

    def test_plan_prevents_duplicate_or_new_ids_but_allows_same_witness(self):
        first = Observation(KEY, "slot-1", PROOF_B)
        for obs in ((first, first), (first, replace(first, proof=PROOF_A)),
                    (Observation(KEY, "invented", PROOF_B),), (Observation(KEY, "slot-2", None),)):
            with self.assertRaises(ValueError):
                evaluate_plan(PLAN, obs, BASE, READING, SCOPE, (B_LABEL,))
        with self.assertRaises(ValueError):
            evaluate_plan(("slot-1", "slot-1"), (), BASE, READING, SCOPE, (B_LABEL,))
        report = evaluate_plan(PLAN, (first, Observation(KEY, "slot-2", PROOF_B)),
                               BASE, READING, SCOPE, (B_LABEL,))
        self.assertEqual((report["trials"], report["eligible_selected_witnesses"]), (3, 2))
        a, b, missing = [row for _, row in report["rows"]]
        self.assertEqual(a["witness"], b["witness"])
        self.assertEqual((missing["observation"], missing["leaves"], missing["eligible"]),
                         ("UNOBSERVED", (), False))

    def test_unmodified_observation_cannot_cross_plan_or_context(self):
        record = Observation(KEY, "slot-1", PROOF_B)
        for plan, scope in ((("slot-1",), SCOPE),
                            (tuple(reversed(PLAN)), SCOPE),
                            (PLAN, replace(SCOPE, context="elsewhere"))):
            self.assertNotEqual(plan_key(plan, scope), KEY)
            with self.assertRaises(ValueError):
                evaluate_plan(plan, (record,), BASE, READING, scope, (B_LABEL,))
        for key in ("0" * 64, "malformed", True):
            with self.assertRaises(ValueError):
                evaluate_plan(PLAN, (replace(record, plan_key=key),),
                              BASE, READING, SCOPE, (B_LABEL,))
        new_plan = ("slot-1",)
        fresh = replace(record, plan_key=plan_key(new_plan, SCOPE))
        result = evaluate_plan(new_plan, (fresh,), BASE, READING, SCOPE, (B_LABEL,))
        self.assertEqual((result["trials"], result["eligible_selected_witnesses"]), (1, 1))
