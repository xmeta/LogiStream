"""Hand-written finite oracle for the R02 private candidate ledger."""
from contextlib import redirect_stdout
from dataclasses import replace
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from reproduction import r02_candidate_ledger_dev as ledger

FIXTURE_TEXT = None
EXPECTED = {
    "A": {"raw": (2, 1), "distinct": (3, 2)},
    "B": {"raw": (3, 2), "distinct": (3, 2)},
}
EXPECTED_ROWS = [
    {"A": ((0, 0), (1, 1)), "B": ((1, 1), (1, 1))},
    {"A": ((1, 1), (1, 1)), "B": ((1, 1), (1, 1))},
    {"A": ((0, 0), (0, 0)), "B": ((0, 0), (0, 0))},
    {"A": ((1, 0), (1, 0)), "B": ((1, 0), (1, 0))},
]


def fixture_text():
    if FIXTURE_TEXT is not None:  # read-only test executor, with unchanged bytes
        return FIXTURE_TEXT
    return (Path(ledger.__file__).with_name("r02_candidate_ledger_dev_fixture.json")
            .read_text(encoding="utf-8"))


def pair(v):
    return (v["candidate_hit"], v["verified_answer_hit"])


def report(case, oid, leaf):
    item = next(x for x in case.occurrences if x.oid == oid)
    return ledger.Receipt(case.frame(), ledger.AUTHORITY, item.oid, item.key, item.origin, leaf, "VERIFIED")


class CandidateLedgerTests(unittest.TestCase):
    def setUp(self):
        self.inputs = ledger.load_fixture(fixture_text())
        self.profile = ledger.Profile(**self.inputs["profile"])

    def scenario(self, index=1):
        return ledger.fixture_case(self.inputs["rows"][index], self.profile)

    def test_fixed_totals_match_hand_written_oracle(self):
        x = ledger.run_fixture(self.inputs)
        self.assertEqual(x["all_requests"], 4)
        self.assertEqual({a: {v: pair(x["totals"][a][v]) for v in ("raw", "distinct")}
                          for a in ("A", "B")}, EXPECTED)
        self.assertEqual([{a: (pair(r[a]["raw"]), pair(r[a]["distinct"])) for a in ("A", "B")}
                          for r in x["rows"]], EXPECTED_ROWS)

    def test_shared_multiset_and_scan_profile_are_mandatory(self):
        c, a, b, receipts = self.scenario(0)
        self.assertEqual(ledger.compare(c, a, b, receipts)["frame"], c.frame())
        with self.assertRaises(ValueError):
            ledger.compare(c, a, ("RA", "G1", "G1"), receipts)
        with self.assertRaises(ValueError):
            ledger.compare(c, a, b[:-1], receipts)
        with self.assertRaises(ValueError):
            ledger.compare(c, a, list(b), receipts)
        with self.assertRaises(ValueError):
            ledger.compare(c, a, b, {**receipts, "x": None})

    def repeated(self, scan):
        c, _, _, _ = self.scenario(0)
        c = replace(c, profile=ledger.Profile(scan, 2, 2, 2),
                    occurrences=tuple(x for x in c.occurrences if x.oid != "RB"), declared=("RA", "RA", "G1"))
        return ledger.compare(c, ("RA", "RA", "G1"), ("G1", "RA", "RA"), {"G1": report(c, "G1", "leaf-G1")})

    def test_repeat_consumes_raw_slots_without_duplicate_semantic_credit(self):
        x = self.repeated(3)
        self.assertEqual(pair(x["A"]["raw"]), (0, 0))
        self.assertEqual(pair(x["A"]["distinct"]), (1, 1))
        self.assertEqual(x["A"]["raw"]["selected_emissions"], 2)
        self.assertEqual(x["A"]["distinct"]["distinct_slots"], 2)
        self.assertEqual(x["A"]["groups"][0]["origins"][0]["raw_emissions"], ["RA", "RA"])
        self.assertEqual(x["A"]["scan_count"], 3)
        self.assertEqual(x["A"]["distinct"]["receipt_checks"], 1)
        self.assertEqual(pair(x["B"]["raw"]), (1, 1))

    def test_distinct_view_never_rescans_past_physical_prefix(self):
        x = self.repeated(2)
        self.assertEqual(x["A"]["scan_count"], 2)
        self.assertEqual(x["A"]["unobserved_emissions"], 1)
        self.assertEqual(x["A"]["distinct"]["distinct_slots"], 1)
        self.assertEqual(x["A"]["distinct"]["answer_status"], "UNKNOWN")
        self.assertEqual(pair(x["B"]["distinct"]), (1, 1))

    def test_duplicate_origins_remain_distinct_but_answer_is_one(self):
        c, a, b, receipts = self.scenario()
        for arm in ("A", "B"):
            x = ledger.compare(c, a, b, receipts)[arm]
            self.assertEqual(x["distinct"]["distinct_slots"], 1)
            self.assertEqual(pair(x["distinct"]), (1, 1))
            self.assertEqual({v["origin"]["raw_id"] for v in x["groups"][0]["origins"]}, {"s1", "s2"})
            self.assertEqual({o["raw_id"] for o in x["distinct"]["verified_origins"]}, {"s1", "s2"})

    def test_valid_receipt_does_not_transfer_to_other_origin_with_identical_key(self):
        c, a, b, receipts = self.scenario()
        del receipts["G2"]
        for arm in ("A", "B"):
            x = ledger.compare(c, a, b, receipts)[arm]["distinct"]
            self.assertEqual(pair(x), (1, 1))
            self.assertEqual([o["raw_id"] for o in x["verified_origins"]], ["s1"])
            self.assertEqual({p["occurrence"]: p["reason"] for p in x["checks"]},
                             {"G1": "VERIFIED_SYNTHETIC", "G2": "NO_INDEPENDENT_RECEIPT"})

    def test_trusted_receipt_mutated_by_one_scope_axis_is_denied(self):
        c, a, b, receipts = self.scenario()
        for field, value in [("context", "W9"), ("day", "2040-01-03"), ("revision", "v1")]:
            with self.subTest(field=field):
                altered = {k: replace(v, key=replace(v.key, **{field: value})) for k, v in receipts.items()}
                for arm in ("A", "B"):
                    x = ledger.compare(c, a, b, altered)[arm]["distinct"]
                    self.assertEqual(pair(x), (1, 0))
                    self.assertEqual(x["answer_status"], "UNKNOWN")
                    self.assertEqual({i["reason"] for i in x["checks"]}, {"RECEIPT_BINDING_MISMATCH"})

    def test_pinned_occurrence_and_source_span_are_not_replaceable(self):
        c, a, b, v = self.scenario()
        candidates = [
            replace(v["G1"], oid="G2"),
            replace(v["G1"], origin=replace(v["G1"].origin, end=8)),
            v["G2"],
        ]
        for changed in candidates:
            x = ledger.compare(c, a, b, {"G1": changed})["A"]["distinct"]
            self.assertEqual(pair(x), (1, 0))
            self.assertEqual(x["checks"][0]["reason"], "RECEIPT_BINDING_MISMATCH")

    def test_verified_label_needs_real_fixture_leaf_for_same_origin(self):
        c, a, b, v = self.scenario()
        for leaf in ("leaf-G2", "leaf-absent"):
            x = ledger.compare(c, a, b, {"G1": replace(v["G1"], leaf=leaf)})["A"]["distinct"]
            self.assertEqual(pair(x), (1, 0))
            self.assertEqual(x["checks"][0]["reason"], "TRUSTED_LEAF_MISMATCH")
        wrong_authority = ledger.compare(c, a, b, {"G1": replace(v["G1"], authority="candidate")})
        self.assertEqual(wrong_authority["A"]["distinct"]["checks"][0]["reason"], "UNTRUSTED_CHECKER")

    def test_same_proposition_different_time_context_or_version_stays_unknown(self):
        c, a, b, receipts = self.scenario(2)
        self.assertEqual(len(c.facts), 3)
        for arm in ("A", "B"):
            x = ledger.compare(c, a, b, receipts)[arm]
            self.assertEqual(x["distinct_seen"], 3)
            self.assertEqual(x["distinct"]["receipt_checks"], 0)
            self.assertEqual(x["distinct"]["answer_status"], "UNKNOWN")
            self.assertEqual({i["reason"] for i in x["distinct"]["checks"]}, {"WRONG_TYPED_READING"})

    def test_unobserved_proof_and_receipt_cap_are_different_reasons(self):
        c, a, b, receipts = self.scenario(3)
        self.assertEqual(len(c.facts), 1)  # current leaf exists; confirmation is absent
        x = ledger.compare(c, a, b, receipts)["A"]["distinct"]
        self.assertEqual(pair(x), (1, 0))
        self.assertEqual(x["checks"][0]["reason"], "NO_INDEPENDENT_RECEIPT")
        d = replace(c, profile=replace(c.profile, receipts=0))
        x = ledger.compare(d, a, b, {"GP": report(d, "GP", "leaf-GP")})["A"]["distinct"]
        self.assertEqual(pair(x), (1, 0))
        self.assertEqual(x["receipt_checks"], 0)
        self.assertEqual(x["checks"][0]["reason"], "RECEIPT_CAP")

    def test_frame_binds_profile_input_and_initial_trust_state_not_arm_order(self):
        c, a, b, receipts = self.scenario()
        self.assertEqual(c.frame(), replace(c, declared=tuple(reversed(c.declared)), facts=tuple(reversed(c.facts))).frame())
        for d in [replace(c, input_id="second-query"), replace(c, facts=c.facts[:-1]), replace(c, profile=replace(c.profile, receipts=2))]:
            self.assertNotEqual(c.frame(), d.frame())
            y = ledger.compare(d, a, b, receipts)["A"]["distinct"]
            self.assertEqual(y["answer_status"], "UNKNOWN")
            self.assertEqual({v["reason"] for v in y["checks"][:1]}, {"RECEIPT_BINDING_MISMATCH"})

    def test_provenance_grouping_does_not_reorder_occurrence_checks(self):
        c, _, _, _ = self.scenario()
        g1, g2 = c.occurrences
        g3 = replace(g1, oid="G3")
        c = replace(c, profile=replace(c.profile, receipts=2),
                    occurrences=(g1, g2, g3), declared=("G1", "G2", "G3"))
        x = ledger.compare(c, c.declared, c.declared, {"G2": report(c, "G2", "leaf-G2")})["A"]["distinct"]
        self.assertEqual(pair(x), (1, 1))
        self.assertEqual([i["reason"] for i in x["checks"]],
                         ["NO_INDEPENDENT_RECEIPT", "VERIFIED_SYNTHETIC", "RECEIPT_CAP"])

    def test_types_bounds_and_duplicate_fixture_keys_fail_closed(self):
        c, _, _, _ = self.scenario()
        with self.assertRaises(ValueError):
            ledger.Profile(3, True, 2, 3)
        with self.assertRaises(ValueError):
            ledger.Profile(1, 2, 1, 1)
        with self.assertRaises(ValueError):
            replace(c.target, day="20400102")
        with self.assertRaises(ValueError):
            ledger.load_fixture('{"profile":{},"profile":{}}')
        with self.assertRaises(ValueError):
            replace(c, facts=(c.facts[0], c.facts[0]))

    def test_normal_entry_from_stdin_is_deterministic_and_uses_all_slots(self):
        turns = []
        for _ in (1, 2):
            with patch.object(sys, "argv", ["r02_candidate_ledger_dev", "--stdin"]), patch.object(sys, "stdin", io.StringIO(fixture_text())), redirect_stdout(io.StringIO()) as s:
                ledger.main()
                turns.append(s.getvalue())
        self.assertEqual(turns[0], turns[1])
        x = json.loads(turns[0])
        self.assertEqual(x["all_requests"], 4)
        self.assertEqual(len(x["rows"]), 4)


if __name__ == "__main__":
    unittest.main()
