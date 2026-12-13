"""Public Python shape and no-implicit-migration checks, not a wire decoder."""
from dataclasses import fields
from datetime import date, datetime
import json
from pathlib import Path
import unittest

from logistream.core import gkr as g, ledger


CONTRACT = Path(__file__).resolve().parents[1] / "docs" / "gkr-contract-v1.json"


def shape(cls):
    return [f"{f.name}:{f.type.__name__}" for f in fields(cls)]


class GkrContractTests(unittest.TestCase):
    def test_v1_python_shape(self):
        spec = json.loads(CONTRACT.read_text(encoding="utf-8"))
        ctx = g.Context("UTC")
        header = shape(g.Record)
        variants = (g.Fact, g.Event, g.Rule, g.RuleException, g.Completeness, g.Retraction)
        for cls in variants:
            self.assertEqual(shape(cls)[:len(header)], header)
        self.assertEqual(spec, {
            "schema_version": "gkr-python/1",
            "scope": "synthetic-in-memory-only",
            "wire_format": None,
            "implicit_migrations": [],
            "header": header,
            "records": {cls.__name__: shape(cls)[len(header):] for cls in variants},
            "Context": shape(g.Context),
            "Query": shape(g.Query),
            "Result": shape(g.Result),
            "context_defaults": {"calendar": ctx.calendar, "leap_birthday": ctx.leap_birthday},
            "rule_functions": sorted(g.RULES),
            "trust_strongest_first": list(g.STATUS_ORDER),
            "excluded_input_status": "Refuted",
            "result_statuses": [g.VALUE, g.CONDITIONAL, g.UNKNOWN],
        })
        self.assertEqual(g.INPUT_STATUSES, set(spec["trust_strongest_first"]) | {"Refuted"})

    def test_as_known_calendar_and_trust(self):
        birth = date(2000, 2, 29)
        known = date(2022, 1, 1)
        valid = date(2023, 2, 28)
        store = g.Store()
        store.append(g.Rule("rule", "*", birth, "UTC", "fixture:r", "Verified",
                            "age", "completed_years", 1, birth))
        store.append(g.Fact("b", "p", known, "UTC", "fixture:b", "Hypothesis",
                            "birth_date", birth, birth))
        original = tuple(store.log)

        def ask(as_of=known, context=g.Context("UTC"), budget=10):
            return g.evaluate(store, g.Query("p", "age", valid, as_of, context), budget)

        self.assertEqual(ask(date(2021, 12, 31)).status, g.UNKNOWN)
        for policy, expected in (("feb28", 23), ("mar1", 22)):
            result = ask(context=g.Context("UTC", leap_birthday=policy))
            self.assertEqual((result.status, result.value, result.trust),
                             (g.CONDITIONAL, expected, "Hypothesis"))
            self.assertEqual(result.deps, ("rule", "b"))
            self.assertEqual(result.rule, ("rule", 1))
            self.assertTrue(result.assumptions)
        self.assertEqual(ask(context=g.Context("Asia/Tokyo")).status, g.UNKNOWN)
        self.assertEqual(ask(budget=0).status, g.UNKNOWN)
        self.assertEqual(tuple(store.log), original)

    def test_no_implicit_clock_or_status_translation(self):
        day = date(2026, 1, 1)
        for bad in (None, day.isoformat(), datetime(2026, 1, 1)):
            for valid, known in ((bad, day), (day, bad)):
                with self.subTest(valid=valid, known=known), self.assertRaises(ValueError):
                    g.Query("p", "age", valid, known, g.Context("UTC"))
        with self.assertRaises(ValueError):
            g.Fact("b", "p", day, "UTC", "fixture:b", "REPORTED", "birth_date", day, day)

    def test_ledger_records_are_not_interchangeable(self):
        day = date(2026, 1, 1)
        store = g.Store()
        raw = ledger.Record("parent(a,b)", "fixture", 1)
        with self.assertRaises(ValueError):
            store.append(raw)
        self.assertEqual(store.log, [])
        fact = g.Fact("b", "p", day, "UTC", "fixture:b", "Reported", "birth_date", day, day)
        history, active = [], {}
        with self.assertRaises(ValueError):
            ledger.transition(history, active, fact)
        self.assertEqual((history, active), ([], {}))
        ledger.transition(history, active, raw)
        self.assertEqual((history, active), ([raw], {}))


class GkrValueAndScopeTests(unittest.TestCase):
    day = date(2000, 1, 1)
    now = date(2020, 1, 1)

    def ask(self, store, attribute, entity="p", when=None):
        return g.evaluate(store, g.Query(entity, attribute, when or self.now,
                                         self.now, g.Context("UTC")))

    def test_missing_direct_value_does_not_imply_known_or_conditional(self):
        for kind in ("BaseHistorical", "DynamicObservation"):
            for status in ("Observed", "Hypothesis"):
                store = g.Store()
                store.append(g.Fact("f", "p", self.day, "UTC", "fixture:f", status,
                                    "reading", valid_from=self.day, kind=kind))
                result = self.ask(store, "reading")
                self.assertEqual((result.status, result.value, result.deps),
                                 (g.UNKNOWN, None, ("f",)))
                self.assertTrue(result.reason)
                self.assertEqual(len(store.log), 1)

    def test_false_like_values_are_not_missing(self):
        for value in (0, False, "", ()):
            store = g.Store()
            store.append(g.Fact("f", "p", self.day, "UTC", "fixture:f", "Observed",
                                "reading", value, self.day))
            result = self.ask(store, "reading")
            self.assertEqual((result.status, result.trust), (g.VALUE, "Observed"))
            self.assertIs(result.value, value)

    def test_only_global_rules_no_partial_registration(self):
        store = g.Store()
        store.append(g.Fact("b", "p", self.day, "UTC", "fixture:b", "Observed",
                            "birth_date", self.day, self.day))
        before = tuple(store.log)

        def register(entity):
            store.append(g.Rule("r", entity, self.day, "UTC", "fixture:r", "Verified",
                                "age", "completed_years", 1, self.day))

        for entity in ("other", "p", " *", "", None, 0, True):
            with self.subTest(entity=entity), self.assertRaises(ValueError):
                register(entity)
            self.assertEqual(tuple(store.log), before)
            self.assertEqual(self.ask(store, "age").status, g.UNKNOWN)
        register("*")  # same ID remains available
        result = self.ask(store, "age")
        self.assertEqual((result.status, result.value, result.deps), (g.VALUE, 20, ("r", "b")))

    def test_missing_override_is_local_and_never_falls_back(self):
        store = g.Store()
        store.append(g.Rule("r", "*", self.day, "UTC", "fixture:r", "Verified",
                            "age", "completed_years", 1, self.day))
        for who in ("p", "other"):
            store.append(g.Fact(who, who, self.day, "UTC", "birth", "Observed",
                                "birth_date", self.day, self.day))
        store.append(g.RuleException("x", "p", self.day, "UTC", "exception", "Reported",
                                     "age", None, self.day, self.now))
        result = self.ask(store, "age", when=date(2019, 1, 1))
        self.assertEqual((result.status, result.deps, result.rule),
                         (g.UNKNOWN, ("r", "x"), ("r", 1)))
        self.assertEqual(self.ask(store, "age", "other", date(2019, 1, 1)).value, 19)
        self.assertEqual(self.ask(store, "age").value, 20)
