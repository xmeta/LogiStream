"""Finite fixed-profile contrasts against direct and unconditional recheck."""
from collections import Counter
from dataclasses import replace
from enum import Enum
import json
from unittest import TestCase
from unittest.mock import patch

from reproduction import cellxgene_sex_profile_dev as native
from reproduction import cellxgene_recheck_selector_dev as selector


CAP = 4096
STREAM, PRINCIPAL = "fixture-stream", "trusted-fixture-principal"
MODES = ("whole", "cone", "suspended")
OLD, NEW = "5.2.0", "7.1.0"
WORM, HUMAN = "NCBITaxon:6239", "NCBITaxon:9606"
FEMALE = "PATO:0000383"
P, A = native.Presence, native.Availability


def input_case(schema, organism, presence=P.PRESENT, value=FEMALE,
               availability=A.AVAILABLE):
    return native.FieldInput(schema, "tissue", organism, presence, value,
                             availability, True)


# Independently labelled original finite queries, as in the frozen r3 plan.
# Do not build the expected facts by calling native._compile.
B5 = frozenset({1, 3, 12, 14, 15, 18})
B7 = frozenset({2, 3, 13, 16, 17, 18})
CASES = {
    "old_worm_female": (input_case(OLD, WORM), "ALLOW", 0, B5 | {4, 6, 9}),
    "new_worm_female": (input_case(NEW, WORM), "DENY", 5, B7 | {4, 6, 9}),
    "new_human_female": (input_case(NEW, HUMAN), "ALLOW", 4, B7 | {5, 6, 9}),
    "new_explicit_unknown": (input_case(NEW, WORM, P.PRESENT, "unknown", A.UNAVAILABLE),
                             "ALLOW", 7, B7 | {4, 8, 10}),
    "new_observed_absence": (input_case(NEW, WORM, P.ABSENT, None, A.UNASSESSED),
                             "DENY", 8, B7 | {4, 11}),
    "new_unobserved_field": (input_case(NEW, WORM, P.UNOBSERVED, None, A.UNASSESSED),
                             "UNKNOWN", None, B7 | {4}),
    "new_unobserved_organism_female": (input_case(NEW, None),
                                      "UNKNOWN", None, B7 | {6, 9}),
}
SEQUENCES = {
    "A_same_valid": ("old_worm_female",) * 8,
    "B_version_context_alternation": (
        "old_worm_female", "new_worm_female", "new_human_female",
        "old_worm_female", "new_human_female", "new_worm_female",
        "old_worm_female", "new_human_female"),
    "C_same_version_mixed": (
        "new_human_female", "new_human_female", "new_explicit_unknown",
        "new_worm_female", "new_unobserved_organism_female", "new_observed_absence",
        "new_unobserved_field", "new_human_female"),
}
RULES = (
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
ATOM_IDS = frozenset(range(1, 19)) | {20, 21}
EXPECTED_ROUTES = {
    "A_same_valid": ("INITIAL",) + ("RECHECKED",) * 7,
    "B_version_context_alternation": ("INITIAL",) + ("UNMATCHED",) * 7,
    "C_same_version_mixed": ("INITIAL", "RECHECKED", "UNMATCHED", "UNMATCHED",
                             "UNMATCHED", "INITIAL", "UNMATCHED", "INITIAL"),
}
# Unconditional attempted rechecks and fallback dispatches, no prior UNKNOWN.
UNCONDITIONAL_COUNTS = {
    "A_same_valid": (7, 0),
    "B_version_context_alternation": (7, 7),
    "C_same_version_mixed": (5, 4),
}


def quality(decision):
    return (decision.status, decision.reason, decision.binding,
            decision.allow, decision.deny)


def unconditional(case, prior, mode, cap):
    """Reference dispatch from the r3 historical plan, independent of selector."""
    if prior is None:
        initial = native.evaluate(case, cap, mode=mode)
        return initial, initial.used, 0, 0, 0, initial.used, 0
    checked = native.recheck(case, prior, cap)
    if checked.status != "UNKNOWN":
        return checked, checked.used, 1, 0, checked.used, 0, 0
    full = native.evaluate(case, cap - checked.used, mode=mode)
    return full, checked.used + full.used, 1, 1, checked.used, 0, full.used


class CellxgeneRecheckSelectorTests(TestCase):
    def new(self, mode="whole", stream=STREAM, principal=PRINCIPAL):
        return selector.RecheckSelector(stream=stream, principal=principal, mode=mode)

    def step(self, runner, case, cap=CAP, stream=STREAM, principal=PRINCIPAL):
        return runner.step(case, cap, stream=stream, principal=principal)

    def assertUnknown(self, decision):
        self.assertEqual(decision.status, "UNKNOWN")
        self.assertIsNone(decision.allow)
        self.assertIsNone(decision.deny)

    def verify_fixed(self, name, decision):
        case, expected, rule, facts = CASES[name]
        self.assertEqual(decision.status, expected)
        self.assertIs(type(decision.binding), bytes)
        bind = json.loads(decision.binding)
        self.assertEqual(bind[0], "cellxgene-sex-tissue-hand-grounded/1")
        self.assertEqual(bind[1][0], case.schema)
        self.assertEqual({x[0] for x in bind[2]}, ATOM_IDS)
        self.assertEqual(tuple((h, tuple(body)) for h, body in bind[3]), RULES)
        self.assertEqual(bind[4], [
            case.schema, case.tissue, case.organism, case.presence.value,
            case.value, case.availability.value, True])
        self.assertEqual(bind[5], sorted(facts))
        self.assertEqual(bind[6], [20, 21])
        reached = set(facts)
        while True:
            new = {head for head, body in RULES if set(body) <= reached} - reached
            if not new:
                break
            reached.update(new)
        self.assertEqual((20 in reached, 21 in reached),
                         {"ALLOW": (True, False), "DENY": (False, True),
                          "UNKNOWN": (False, False)}[expected])
        if expected == "UNKNOWN":
            self.assertUnknown(decision)
            return
        self.assertEqual(decision.reason, "")
        for goal, evidence in ((20, decision.allow), (21, decision.deny)):
            self.assertIs(type(evidence), native.Evidence)
            cert = evidence.certificate
            if goal == (20 if expected == "ALLOW" else 21):
                self.assertEqual(evidence.status, "VERIFIED")
                self.assertIs(type(cert), tuple)
                self.assertEqual(cert, (rule,))
                current = set(facts)
                for i in cert:
                    self.assertIs(type(i), int)
                    self.assertTrue(0 <= i < len(RULES))
                    head, body = RULES[i]
                    self.assertTrue(set(body) <= current)
                    current.add(head)
                self.assertIn(goal, current)
            else:
                self.assertEqual(evidence.status, "NONDERIVED")
                self.assertIs(type(cert), frozenset)
                self.assertTrue(all(type(x) is int and x in ATOM_IDS for x in cert))
                self.assertIn(goal, cert)
                self.assertTrue(facts.isdisjoint(cert))
                self.assertTrue(all(h not in cert or bool(cert.intersection(body))
                                    for h, body in RULES))

    def test_fixed_r3_72_requests_all_modes_and_dispatch(self):
        self.assertEqual(native.RULES, RULES)
        for series, names in SEQUENCES.items():
            for mode in MODES:
                with self.subTest(series=series, mode=mode):
                    runner = self.new(mode)
                    prev = None
                    routes = []
                    counts = Counter()
                    for name in names:
                        case = CASES[name][0]
                        baseline = native.evaluate(case, CAP, mode=mode)
                        old, used, retry, fallback, rt, it, ft = unconditional(
                            case, prev, mode, CAP)
                        counts.update(baseline=baseline.used, old=used,
                                      old_recheck=retry, old_fallback=fallback,
                                      old_recheck_ticks=rt, old_initial_ticks=it,
                                      old_fallback_ticks=ft)
                        self.assertLessEqual(used, CAP)
                        with (patch.object(native, "recheck", wraps=native.recheck) as rc,
                              patch.object(native, "evaluate", wraps=native.evaluate) as full):
                            actual = self.step(runner, case)
                        self.assertEqual(actual.recheck_calls, rc.call_count)
                        self.assertEqual(actual.full_calls, full.call_count)
                        routes.append(actual.route)
                        counts.update(selected=actual.used, selected_recheck=actual.recheck_calls,
                                      selected_full=actual.full_calls)
                        self.assertEqual(actual.used, actual.recheck_ticks + actual.full_ticks)
                        self.assertLessEqual(actual.used, CAP)
                        self.assertEqual(quality(actual.decision), quality(baseline))
                        self.assertEqual(quality(old), quality(baseline))
                        for result in (baseline, old, actual.decision):
                            self.verify_fixed(name, result)
                        prev = old if old.status != "UNKNOWN" else None
                    self.assertEqual(tuple(routes), EXPECTED_ROUTES[series])
                    self.assertEqual((counts["old_recheck"], counts["old_fallback"]),
                                     UNCONDITIONAL_COUNTS[series])
                    self.assertEqual(counts["selected_recheck"], routes.count("RECHECKED"))
                    self.assertEqual(counts["selected_full"], 8 - routes.count("RECHECKED"))
                    self.assertEqual(counts["old"], counts["old_recheck_ticks"]
                                     + counts["old_initial_ticks"] + counts["old_fallback_ticks"])
                    # Rejecting a mismatching binding costs zero logical ticks
                    # in the current adapter; skipping dispatch is not a new
                    # measured wall-time benefit. Do not require a historic
                    # absolute tick total on future kernels.
                    self.assertLessEqual(counts["selected"], counts["old"])

    def test_exact_comparison_no_spoofed_equality_hash_or_representation(self):
        runner = self.new()
        good = CASES["old_worm_female"][0]

        class Bomb:
            def __eq__(self, other):
                raise AssertionError("arbitrary equality")
            def __hash__(self):
                raise AssertionError("arbitrary hash")
            def __str__(self):
                raise AssertionError("arbitrary stringification")

        class FakeStr(str):
            def __eq__(self, other):
                raise AssertionError("str-subclass equality")
            def __hash__(self):
                raise AssertionError("str-subclass hash")

        class FakeField(native.FieldInput):
            def __eq__(self, other):
                raise AssertionError("field-subclass equality")

        class ForeignPresence(Enum):
            PRESENT = "present"

        for name in ("schema", "tissue", "organism", "presence", "value",
                     "availability", "profile_complete"):
            with self.subTest(field=name):
                self.assertEqual(self.step(runner, good).decision.status, "ALLOW")
                with patch.object(native, "recheck",
                                  side_effect=AssertionError("unexpected recheck")):
                    result = self.step(runner, replace(good, **{name: Bomb()}))
                self.assertEqual(result.route, "UNMATCHED")
                self.assertUnknown(result.decision)
                self.assertEqual(result.recheck_calls, 0)
                self.assertEqual(result.full_calls, 1)
                self.assertEqual(self.step(runner, good).route, "INITIAL")
        for malformed in (replace(good, schema=FakeStr(good.schema)),
                          replace(good, organism=FakeStr(good.organism)),
                          replace(good, profile_complete=1),
                          replace(good, presence=ForeignPresence.PRESENT),
                          Bomb(), FakeField(good.schema, good.tissue, good.organism,
                                            good.presence, good.value, good.availability,
                                            good.profile_complete)):
            self.step(runner, good)
            with patch.object(native, "recheck",
                              side_effect=AssertionError("unexpected recheck")):
                result = self.step(runner, malformed)
            self.assertEqual(result.route, "UNMATCHED")
            self.assertUnknown(result.decision)
        # An internal, invalid comparison key is not accepted as equality.
        self.assertFalse(selector._same_key((Bomb(),), selector._exact_key(good)))
        self.assertFalse(selector._same_key(Bomb(), selector._exact_key(good)))
        self.step(runner, good)
        with (patch.object(native, "recheck", side_effect=AssertionError("scope recheck")),
              patch.object(native, "evaluate", side_effect=AssertionError("scope evaluate"))):
            self.assertUnknown(self.step(runner, good, stream=Bomb()).decision)
            self.assertUnknown(self.step(runner, good, principal=FakeStr(PRINCIPAL)).decision)
        self.assertEqual(self.step(runner, good).route, "INITIAL")

    def test_all_seven_fields_gate_match_and_immutable_key_is_captured(self):
        case = CASES["old_worm_female"][0]
        k = selector._exact_key(case)
        for name, other in (("schema", NEW), ("tissue", "cell line"),
                            ("organism", HUMAN), ("presence", P.ABSENT),
                            ("value", "unknown"), ("availability", A.UNASSESSED),
                            ("profile_complete", False)):
            with self.subTest(field=name):
                self.assertFalse(selector._same_key(k, selector._exact_key(
                    replace(case, **{name: other}))))
        self.assertTrue(selector._same_key(k, selector._exact_key(replace(case))))
        runner = self.new()
        self.assertEqual(self.step(runner, case).route, "INITIAL")
        self.assertEqual(self.step(runner, replace(case)).route, "RECHECKED")
        # Deliberate in-process mutation of an otherwise frozen input object
        # must not mutate our retained immutable comparison key.
        copy = replace(case)
        another = self.new()
        self.step(another, copy)
        object.__setattr__(copy, "schema", NEW)
        result = self.step(another, copy)
        self.assertEqual(result.route, "UNMATCHED")
        self.assertEqual(result.decision.status, "DENY")

    def test_scope_isolation_no_receipt_import_and_no_stale_state(self):
        runner = self.new()
        case = CASES["old_worm_female"][0]
        original = self.step(runner, case)
        for stream, principal in (("other", PRINCIPAL), (STREAM, "other"), (None, PRINCIPAL)):
            self.step(runner, case)
            with (patch.object(native, "recheck",
                               side_effect=AssertionError("scope recheck")),
                  patch.object(native, "evaluate",
                               side_effect=AssertionError("scope evaluate"))):
                result = self.step(runner, case, stream=stream, principal=principal)
            self.assertEqual(result.route, "OUTSIDE_STREAM")
            self.assertUnknown(result.decision)
            self.assertEqual((result.recheck_calls, result.full_calls, result.used), (0, 0, 0))
            self.assertEqual(self.step(runner, case).route, "INITIAL")
        with self.assertRaises(TypeError):
            runner.step(case, CAP, stream=STREAM, principal=PRINCIPAL,
                        receipt=original.decision)
        # A second instance starts independently even with the same label
        # values; a different mode/principal/stream is also a new instance.
        for fresh, stream, principal in (
            (self.new(), STREAM, PRINCIPAL),
            (self.new("cone"), STREAM, PRINCIPAL),
            (self.new(stream="other"), "other", PRINCIPAL),
            (self.new(principal="other"), STREAM, "other"),
        ):
            self.assertEqual(self.step(fresh, case, stream=stream,
                                       principal=principal).route, "INITIAL")
        for cap in (True, -1, 2.0):
            self.step(runner, case)
            with self.assertRaises(ValueError):
                self.step(runner, case, cap)
            self.assertEqual(self.step(runner, case).route, "INITIAL")

    def test_same_input_corrupt_own_receipt_uses_real_recheck_and_fallback(self):
        case = CASES["old_worm_female"][0]
        other = CASES["new_worm_female"][0]
        for mode in MODES:
            with self.subTest(mode=mode):
                runner = self.new(mode)
                own = self.step(runner, case).decision
                invalid_proof = replace(own, allow=replace(own.allow, certificate=(5,)))
                old_binding = replace(own, binding=native.evaluate(other, CAP,
                                                                  mode=mode).binding)
                for bad in (invalid_proof, old_binding, object()):
                    # Test-only injection into private state simulates an
                    # in-process corrupt own receipt, not a receipt import API.
                    runner._receipt = bad
                    checked = native.recheck(case, bad, CAP)
                    self.assertUnknown(checked)
                    with (patch.object(native, "recheck", wraps=native.recheck) as rc,
                          patch.object(native, "evaluate", wraps=native.evaluate) as run):
                        result = self.step(runner, case)
                    rc.assert_called_once_with(case, bad, CAP)
                    run.assert_called_once_with(case, CAP - checked.used, mode=mode)
                    self.assertEqual(result.route, "FALLBACK")
                    self.assertEqual(result.recheck_reason, checked.reason)
                    self.assertEqual(result.recheck_ticks, checked.used)
                    self.assertEqual(result.used, checked.used + result.decision.used)
                    self.assertEqual(quality(result.decision), quality(own))

    def test_budget_bounds_and_unknown_erase_receipt(self):
        case = CASES["old_worm_female"][0]
        for mode in MODES:
            baseline = native.evaluate(case, CAP, mode=mode)
            full_need = baseline.used
            check_need = native.recheck(case, baseline, CAP).used
            self.assertGreater(full_need, 0)
            self.assertGreater(check_need, 0)
            runner = self.new(mode)
            insufficient = self.step(runner, case, full_need - 1)
            self.assertUnknown(insufficient.decision)
            self.assertLessEqual(insufficient.used, full_need - 1)
            self.assertTrue(insufficient.decision.reason)
            enough = self.step(runner, case, full_need)
            self.assertEqual(enough.route, "INITIAL")
            self.assertEqual(quality(enough.decision), quality(baseline))
            self.assertEqual(self.step(runner, case, check_need).route, "RECHECKED")
            below = self.step(runner, case, check_need - 1)
            self.assertEqual(below.route, "FALLBACK")
            self.assertUnknown(below.decision)
            self.assertLessEqual(below.used, check_need - 1)
            self.assertTrue(below.recheck_reason)
            self.assertTrue(below.decision.reason)
            self.assertEqual(self.step(runner, case).route, "INITIAL")
            # Independent boundary for the fallback after a metered invalid proof.
            invalid = replace(baseline, allow=replace(baseline.allow, certificate=(5,)))
            bad_check = native.recheck(case, invalid, CAP)
            self.assertUnknown(bad_check)
            self.assertGreater(bad_check.used, 0)
            required = bad_check.used + full_need
            runner._receipt = invalid
            below = self.step(runner, case, required - 1)
            self.assertEqual(below.route, "FALLBACK")
            self.assertUnknown(below.decision)
            self.assertLessEqual(below.used, required - 1)
            self.assertEqual(self.step(runner, case).route, "INITIAL")
            runner._receipt = invalid
            exact = self.step(runner, case, required)
            self.assertEqual(exact.route, "FALLBACK")
            self.assertEqual(exact.used, required)
            self.assertEqual(quality(exact.decision), quality(baseline))
