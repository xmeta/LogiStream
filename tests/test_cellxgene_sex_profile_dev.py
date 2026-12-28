"""Frozen, hand-labelled cases for the limited CELLxGENE profile."""
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from reproduction import cellxgene_sex_profile_dev as profile
from reproduction.cellxgene_sex_profile_dev import (
    Availability as A, FieldInput, Presence as P, evaluate, recheck,
)
from reproduction.horn_budget_solver import Query
from reproduction.horn_indexed_original_dev import run_horn_original_arm
from reproduction.horn_original_check import check_original

CAP = 4096
OLD, NEW = "5.2.0", "7.1.0"
WORM, HUMAN = "NCBITaxon:6239", "NCBITaxon:9606"
FEMALE, MALE = "PATO:0000383", "PATO:0000384"
MODES = ("whole", "cone", "suspended")


def row(schema, organism, presence, value, availability, **changes):
    return replace(FieldInput(schema, "tissue", organism, presence, value,
                              availability, True), **changes)


def female(schema, organism):
    return row(schema, organism, P.PRESENT, FEMALE, A.AVAILABLE)


# Independent pins from the two fixed schema files and PATO release commits.
# Both the dictionary and source ranges are compared, not just the rule results.
EXPECTED_SOURCES = (
    ("5.2.0",
     ("chanzuckerberg/single-cell-curation",
      "c843f93e8c93b36ae22374cbf950524ad0031c99",
      "8944cf14eeadf8cf85d70674870644a8e347b91f", "schema/5.2.0/schema.md",
      ((207, 223), (831, 847), (982, 997))),
     ("pato-ontology/pato", "aaa3e95b84def3d852234dd770af35752423d745",
      "d4517c745a48a754b2a27cf87f41958a7d79503c", "pato.obo",
      ((2282, 2297),))),
    ("7.1.0",
     ("chanzuckerberg/single-cell-curation",
      "c843f93e8c93b36ae22374cbf950524ad0031c99",
      "9e8394c505b1fc884e0687e3325130434b1b6b88", "schema/7.1.0/schema.md",
      ((219, 240), (1003, 1024), (1225, 1246))),
     ("pato-ontology/pato", "3c8f76d30e446a621932c84260d0a3887e73dc54",
      "2f19ce44686d6a3cb957acdea9c8dbf25c63274e", "pato.obo",
      ((2287, 2302),))),
)
EXPECTED_ATOMS = (
    (1, "schema_5_2_0"), (2, "schema_7_1_0"), (3, "tissue"),
    (4, "taxon_6239"), (5, "taxon_9606"),
    (6, "pato_0000383"), (7, "pato_0000384"), (8, "literal_unknown"),
    (9, "available"), (10, "unavailable"), (11, "observed_field_absent"),
    (12, "source_5"), (13, "source_7"),
    (14, "pato_2023_female_descendant"), (15, "pato_2023_male_descendant"),
    (16, "pato_2025_female_nonobsolete"), (17, "pato_2025_male_nonobsolete"),
    (18, "declared_profile_complete"), (20, "field_allow"), (21, "field_deny"),
)

# Deliberately independent transcription of the nine fixed rule IDs.
# Facts and labels below do not call or duplicate the input converter.
EXPECTED_RULES = (
    (20, (1, 3, 6, 9, 12, 14, 18)),
    (20, (1, 3, 7, 9, 12, 15, 18)),
    (20, (1, 3, 8, 10, 12, 18)),
    (21, (1, 3, 11, 12, 18)),
    (20, (2, 3, 5, 6, 9, 13, 16, 18)),
    (21, (2, 3, 4, 6, 9, 13, 16, 18)),
    (20, (2, 3, 7, 9, 13, 17, 18)),
    (20, (2, 3, 8, 10, 13, 18)),
    (21, (2, 3, 11, 13, 18)),
)
B5 = frozenset((1, 3, 12, 14, 15, 18))
B7 = frozenset((2, 3, 13, 16, 17, 18))
# Ordered version-specific observations: expected local decision, exact
# positive rule ID if decided, independent original facts (None = scope reject).
CASES = (
    ("old worm female", female(OLD, WORM), "ALLOW", 0, B5 | {4, 6, 9}),
    ("new worm female", female(NEW, WORM), "DENY", 5, B7 | {4, 6, 9}),
    ("new human female", female(NEW, HUMAN), "ALLOW", 4, B7 | {5, 6, 9}),
    ("new worm male", row(NEW, WORM, P.PRESENT, MALE, A.AVAILABLE),
     "ALLOW", 6, B7 | {4, 7, 9}),
    ("new explicit unknown", row(NEW, WORM, P.PRESENT, "unknown", A.UNAVAILABLE),
     "ALLOW", 7, B7 | {4, 8, 10}),
    ("new observed absent", row(NEW, WORM, P.ABSENT, None, A.UNASSESSED),
     "DENY", 8, B7 | {4, 11}),
    ("new organism unobserved", female(NEW, None), "UNKNOWN", None, B7 | {6, 9}),
    ("new field unobserved", row(NEW, WORM, P.UNOBSERVED, None, A.UNASSESSED),
     "UNKNOWN", None, B7 | {4}),
    ("unsupported schema", female("7.2.0", WORM), "UNKNOWN", None, None),
    ("explicit old request again", female(OLD, WORM), "ALLOW", 0, B5 | {4, 6, 9}),
    ("old explicit unknown", row(OLD, WORM, P.PRESENT, "unknown", A.UNAVAILABLE),
     "ALLOW", 2, B5 | {4, 8, 10}),
    ("old observed absent", row(OLD, WORM, P.ABSENT, None, A.UNASSESSED),
     "DENY", 3, B5 | {4, 11}),
)


class CellxgeneProfileTests(unittest.TestCase):
    def assert_no_evidence(self, decision):
        self.assertEqual(decision.status, "UNKNOWN")
        self.assertIsNone(decision.allow)
        self.assertIsNone(decision.deny)

    def test_frozen_table_and_original_certificates(self):
        self.assertEqual(profile.RULES, EXPECTED_RULES)
        self.assertEqual(profile.ATOMS, EXPECTED_ATOMS)
        self.assertEqual(profile.SOURCES, EXPECTED_SOURCES)
        for mode in MODES:
            for name, case, expected, rule_id, facts in CASES:
                with self.subTest(mode=mode, case=name):
                    result = evaluate(case, CAP, mode=mode)
                    self.assertEqual(result.status, expected)
                    self.assertLessEqual(result.used, CAP)
                    if facts is None:
                        self.assert_no_evidence(result)
                        self.assertTrue(result.reason.startswith("scope:"))
                        self.assertEqual(result.used, 0)
                        self.assertIsNone(result.binding)
                        continue
                    # Bind the full expected Query and dictionary for all
                    # supported rows, including those with no decision.
                    expected_binding = json.dumps(
                        ("cellxgene-sex-tissue-hand-grounded/1",
                         EXPECTED_SOURCES[0 if case.schema == OLD else 1],
                         EXPECTED_ATOMS, EXPECTED_RULES,
                         (case.schema, case.tissue, case.organism,
                          case.presence.value, case.value,
                          case.availability.value, True),
                         tuple(sorted(facts)), (20, 21)),
                        separators=(",", ":"), ensure_ascii=True,
                    ).encode("ascii")
                    self.assertIs(type(result.binding), bytes)
                    self.assertEqual(result.binding, expected_binding)
                    if expected == "UNKNOWN":
                        self.assert_no_evidence(result)
                        # The independent expected finite facts can license
                        # two cuts, but neither is an explicit DENY derivation.
                        for goal in (20, 21):
                            q = Query(facts, EXPECTED_RULES, goal)
                            arm = run_horn_original_arm(q, CAP, mode=mode)
                            self.assertEqual(arm.status, "NONDERIVED")
                            self.assertIs(type(arm.certificate), frozenset)
                            self.assertEqual(check_original(q, False, arm.certificate,
                                                            CAP)[0], "NONDERIVED")
                        continue
                    positive = result.allow if expected == "ALLOW" else result.deny
                    negative = result.deny if expected == "ALLOW" else result.allow
                    self.assertEqual(positive.status, "VERIFIED")
                    self.assertEqual(positive.certificate, (rule_id,))
                    self.assertEqual(negative.status, "NONDERIVED")
                    self.assertIs(type(negative.certificate), frozenset)
                    # Verify exported evidence against our hand-labelled
                    # original facts, not an input rebuilt by the adapter.
                    for goal, evidence in ((20, result.allow), (21, result.deny)):
                        status, _ = check_original(Query(facts, EXPECTED_RULES, goal),
                                                   evidence.status == "VERIFIED",
                                                   evidence.certificate, CAP)
                        self.assertEqual(status, evidence.status)
                    self.assertEqual(recheck(case, result, CAP).status, expected)

    def test_budget_minus_one_never_exports_partial_evidence(self):
        for mode in MODES:
            for name, case, expected, _, _ in CASES:
                if expected == "UNKNOWN":
                    continue
                with self.subTest(mode=mode, case=name):
                    accepted = evaluate(case, CAP, mode=mode)
                    self.assertGreater(accepted.used, 0)
                    at_limit = evaluate(case, accepted.used, mode=mode)
                    self.assertEqual(at_limit, accepted)
                    below = evaluate(case, accepted.used - 1, mode=mode)
                    self.assert_no_evidence(below)
                    self.assertLessEqual(below.used, accepted.used - 1)
                    self.assert_no_evidence(evaluate(case, 0, mode=mode))
                    checked = recheck(case, accepted, CAP)
                    self.assertEqual(checked.status, expected)
                    self.assertGreater(checked.used, 0)
                    self.assertEqual(recheck(case, accepted, checked.used), checked)
                    below = recheck(case, accepted, checked.used - 1)
                    self.assert_no_evidence(below)
                    self.assertLessEqual(below.used, checked.used - 1)
                    self.assert_no_evidence(recheck(case, accepted, 0))

    def test_old_and_other_context_receipts_never_reused(self):
        old_input, new_input, human_input = (
            female(OLD, WORM), female(NEW, WORM), female(NEW, HUMAN))
        for mode in MODES:
            old = evaluate(old_input, CAP, mode=mode)
            new = evaluate(new_input, CAP, mode=mode)
            human = evaluate(human_input, CAP, mode=mode)
            self.assertEqual((old.status, new.status, human.status),
                             ("ALLOW", "DENY", "ALLOW"))
            self.assert_no_evidence(recheck(new_input, old, CAP))
            self.assert_no_evidence(recheck(human_input, new, CAP))
            self.assert_no_evidence(recheck(old_input, human, CAP))
            self.assert_no_evidence(recheck(female(NEW, None), human, CAP))
            self.assertEqual(recheck(old_input, old, CAP).status, "ALLOW")
            self.assertNotEqual(old.binding, new.binding)
            self.assertNotEqual(new.binding, human.binding)

    def test_tampered_binding_or_evidence_never_accepted(self):
        case = female(OLD, WORM)
        original = evaluate(case, CAP)
        changed = json.loads(original.binding)
        changed[1][1][1] = "0" * 40  # source commit
        bad_pin = replace(original, binding=json.dumps(
            changed, separators=(",", ":")).encode("ascii"))
        changed = json.loads(original.binding)
        changed[1][2][1] = "0" * 40  # ontology commit
        bad_ontology = replace(original, binding=json.dumps(
            changed, separators=(",", ":")).encode("ascii"))
        changed = json.loads(original.binding)
        changed[3].reverse()  # original rule ID order
        bad_rule_order = replace(original, binding=json.dumps(
            changed, separators=(",", ":")).encode("ascii"))
        invalid_proof = replace(original, allow=replace(original.allow, certificate=(5,)))
        invalid_cut = replace(original, deny=replace(original.deny,
                                                      certificate=frozenset((21,))))
        swapped = replace(original, status="DENY", allow=original.deny, deny=original.allow)
        mutable_proof = replace(original, allow=replace(original.allow, certificate=[0]))
        for wrong in (bad_pin, bad_ontology, bad_rule_order, invalid_proof, invalid_cut,
                      swapped, mutable_proof, replace(original, status="DENY"),
                      replace(original, binding=bytearray(original.binding)), None):
            with self.subTest(wrong=type(wrong).__name__):
                self.assert_no_evidence(recheck(case, wrong, CAP))

    def test_cut_and_proof_ids_are_within_the_finite_profile(self):
        case = female(OLD, WORM)
        original = evaluate(case, CAP)
        facts = B5 | {4, 6, 9}
        deny_query = Query(facts, EXPECTED_RULES, 21)
        allow_query = Query(facts, EXPECTED_RULES, 20)
        cut = original.deny.certificate
        # The generic checker legitimately accepts a superset blocking atom
        # outside our vocabulary; this finite-profile adapter must not.
        rogue_cut = cut | {19}
        self.assertEqual(check_original(deny_query, False, rogue_cut, CAP)[0],
                         "NONDERIVED")
        for bad_cut in (rogue_cut, cut | {0}, cut | {-1}, cut | {22},
                        cut | {True}, cut | {19.0}, cut - {21}, cut | {1},
                        frozenset(range(len(EXPECTED_ATOMS) + 1))):
            with self.subTest(cut=bad_cut):
                tampered = replace(original, deny=replace(original.deny,
                                                         certificate=bad_cut))
                self.assert_no_evidence(recheck(case, tampered, CAP))
        for bad_proof in ((len(EXPECTED_RULES),), (-1,), (False,), (0.0,),
                          (0,) * (len(EXPECTED_RULES) + 1)):
            with self.subTest(proof=bad_proof):
                tampered = replace(original, allow=replace(original.allow,
                                                          certificate=bad_proof))
                self.assert_no_evidence(recheck(case, tampered, CAP))
        # Apply the same boundary before export, not only upon recheck.
        allow_arm = run_horn_original_arm(allow_query, CAP, mode="whole")
        deny_arm = run_horn_original_arm(deny_query, CAP, mode="whole")
        with patch.object(profile, "run_horn_original_arm", side_effect=(
                allow_arm, replace(deny_arm, certificate=rogue_cut))):
            self.assert_no_evidence(evaluate(case, 2 * CAP))
        with patch.object(profile, "run_horn_original_arm", side_effect=(
                replace(allow_arm, certificate=(0,) * (len(EXPECTED_RULES) + 1)),
                deny_arm)):
            self.assert_no_evidence(evaluate(case, 2 * CAP))

    def test_binding_checks_expected_query_not_receipt_custody(self):
        worm_case, human_case = female(OLD, WORM), female(OLD, HUMAN)
        worm, human = evaluate(worm_case, CAP), evaluate(human_case, CAP)
        self.assertNotEqual(worm.binding, human.binding)
        self.assert_no_evidence(recheck(human_case, worm, CAP))
        # This proof and cut also hold on the expected human Query. A freshly
        # bound presentation of that valid evidence is intentionally accepted;
        # no signature, origin authenticity, or historic issuance is attested.
        self.assertEqual(recheck(human_case, replace(worm, binding=human.binding),
                                 CAP).status, "ALLOW")

    def test_scope_and_type_conflicts(self):
        good = female(NEW, WORM)
        for bad in (
            None, replace(good, schema=(OLD, NEW)), replace(good, tissue="cell line"),
            replace(good, organism=(WORM, HUMAN)), replace(good, organism="NCBITaxon:1"),
            replace(good, presence="present"), replace(good, availability="available"),
            replace(good, availability=A.UNAVAILABLE), replace(good, value="unknown"),
            replace(good, value="PATO:0001340"), replace(good, profile_complete=False),
            replace(good, profile_complete=1), replace(good, presence=P.ABSENT),
            replace(good, presence=P.UNOBSERVED, value=None),
        ):
            result = evaluate(bad, CAP)
            self.assert_no_evidence(result)
            self.assertEqual(result.used, 0)
            self.assertIsNone(result.binding)
        for cap in (True, -1, 1.5):
            with self.assertRaises(ValueError):
                evaluate(good, cap)
        with self.assertRaises(ValueError):
            evaluate(good, CAP, mode="unknown")

    def test_local_unobserved_vs_explicit_and_conflict_statuses(self):
        # Missing context for female cannot justify the non-worm branch.
        self.assert_no_evidence(evaluate(female(NEW, None), CAP))
        # Male is allowed in both 7.1.0 organism branches for tissue.
        self.assertEqual(evaluate(row(NEW, None, P.PRESENT, MALE, A.AVAILABLE),
                                  CAP).status, "ALLOW")
        # Unavailable is explicitly permitted, without implying that another
        # required field or the complete dataset is valid.
        self.assertEqual(evaluate(row(NEW, None, P.PRESENT, "unknown", A.UNAVAILABLE),
                                  CAP).status, "ALLOW")
        self.assert_no_evidence(evaluate(row(NEW, WORM, P.PRESENT, "unknown", A.UNASSESSED),
                                         CAP))
        self.assert_no_evidence(evaluate(row(NEW, WORM, P.UNOBSERVED, None, A.UNASSESSED),
                                         CAP))
        for pair in (("VERIFIED", "VERIFIED"), ("NONDERIVED", "NONDERIVED"),
                     ("VERIFIED", "UNKNOWN"), ("INVALID", "VERIFIED")):
            self.assertEqual(profile._status(*pair), "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
