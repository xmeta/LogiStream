import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from logistream.core.gkr import (
    CONDITIONAL, UNKNOWN, VALUE, Completeness, Context, Event, Fact, Result,
    Retraction, Rule, RuleException, Store, evaluate,
)
from logistream.core.gkr_clock import query_at_utc_v1
from logistream.core.gkr_replay import bind, pin, replay


D = date(2024, 3, 1)
NEXT = date(2024, 3, 2)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.s = Store()
        self.rule = Rule("v1", "*", D, "UTC", "spec", "Verified",
                         "age", "completed_years", 1, D)
        self.fact = Fact("b", "p", D, "UTC", "birth", "Observed",
                         "birth_date", date(2023, 3, 1), D)
        self.s.append(self.rule)
        self.s.append(self.fact)
        self.q = query_at_utc_v1("p", "age", valid_utc=datetime(2024, 3, 1, tzinfo=timezone.utc),
                                 known_through=D, context=Context("UTC"))
        self.snap = pin(self.s)
        self.b = bind(self.s, self.snap, self.q, 50)

    def test_independent_inputs(self):
        q = self.q
        self.assertEqual(self.b.inputs, (("v1", "spec", "Verified"), ("b", "birth", "Observed")))
        self.assertEqual(replay(self.s, self.snap, q, 50, self.b), evaluate(self.s, q))
        for change in (dict(entity="q"), dict(attribute="birth_date"), dict(t_valid=NEXT),
                       dict(t_known=NEXT), dict(context=Context("UTC", leap_birthday="mar1")),
                       dict(context=Context("UTC+01:00"))):
            self.assertIsNone(replay(self.s, self.snap, replace(q, **change), 50, self.b))
        for budget in (49, True, -1):
            self.assertIsNone(replay(self.s, self.snap, q, budget, self.b))
        self.assertIsNone(replay(self.s, pin(self.s), q, 50, self.b))
        self.assertEqual(self.s.log, [self.rule, self.fact])

    def test_date_query_replay_preserves_exact_zone_labels(self):
        for saved, other in (("UTC", "UTC+00:00"), ("UTC+00:00", "UTC"),
                             ("UTC+14:00", "UTC-14:00"), ("UTC-14:00", "UTC+14:00"),
                             ("Fixture/Local_Zone", "Fixture/local_Zone")):
            with self.subTest(saved=saved, other=other):
                store = Store()
                fact = replace(self.fact, tz=saved)
                store.append(fact)
                query = replace(self.q, attribute="birth_date", context=Context(saved))
                snap = pin(store)
                receipt = bind(store, snap, query, 50)
                self.assertIsNotNone(receipt)
                self.assertEqual(receipt.query.context.tz, saved)
                self.assertEqual((receipt.result.status, receipt.result.value, receipt.result.deps),
                                 (VALUE, fact.value, ("b",)))
                self.assertEqual(replay(store, snap, query, 50, receipt), receipt.result)

                different = replace(query, context=Context(other))
                self.assertEqual(evaluate(store, different).status, UNKNOWN)
                self.assertIsNone(replay(store, snap, different, 50, receipt))
                self.assertEqual(store.log, [fact])

    def test_modified_output(self):
        b = self.b
        self.assertEqual(b.result.value, 1)
        for change in (dict(value=True), dict(value=2), dict(rule=("v1", True)),
                       dict(trust="Verified"), dict(deps=()), dict(status="UNKNOWN")):
            self.assertIsNone(replay(self.s, self.snap, self.q, 50,
                                     replace(b, result=replace(b.result, **change))))
        for candidate in (replace(b, inputs=()), replace(b, version="other"), {}):
            self.assertIsNone(replay(self.s, self.snap, self.q, 50, candidate))

    def test_same_value_rule_change_and_retraction(self):
        self.s.append(replace(self.rule, rid="v2", version=2, known_at=NEXT))
        self.assertIsNone(replay(self.s, self.snap, self.q, 50, self.b))
        snap = pin(self.s)
        q = replace(self.q, t_known=NEXT)
        self.assertEqual(bind(self.s, snap, self.q, 50).result, self.b.result)
        b = bind(self.s, snap, q, 50)
        self.assertEqual((b.result.value, b.result.rule), (1, ("v2", 2)))
        self.s.append(Retraction("r", "p", NEXT, "UTC", "withdraw", "Observed", "b"))
        self.assertIsNone(replay(self.s, snap, q, 50, b))
        new = bind(self.s, pin(self.s), q, 50)
        self.assertEqual((new.result.status, new.result.deps), ("UNKNOWN", ("v2", "r")))

    def test_postponed_rule_reuses_version_but_not_the_withdrawn_id(self):
        # #87: on March 3 the March 2 notice is withdrawn and reissued for March 4.
        third, fourth = date(2024, 3, 3), date(2024, 3, 4)
        early = replace(self.rule, rid="early", version=2, known_at=NEXT,
                        effective_from=NEXT, evidence="first notice")
        self.s.append(early)
        self.s.append(Retraction("undo", "*", third, "UTC", "review", "Observed", "early"))
        self.s.append(replace(early, rid="later", known_at=third, effective_from=fourth,
                              evidence="corrected notice"))
        before = tuple(self.s.log)
        snap = pin(self.s)

        # The age is always 1. On the new knowledge cut v1 covers the gap;
        # transposing March 3 and 4 switches the selected rule.
        for valid, known, rule, deps in (
            (fourth, NEXT, ("early", 2), ("early", "b")),
            (third, third, ("v1", 1), ("undo", "v1", "b")),
            (third, fourth, ("v1", 1), ("undo", "v1", "b")),
            (fourth, third, ("later", 2), ("undo", "later", "b")),
        ):
            with self.subTest(valid=valid, known=known):
                q = replace(self.q, t_valid=valid, t_known=known)
                bound = bind(self.s, snap, q, 50)
                expected = Result(VALUE, 1, deps=deps, rule=rule, trust="Inferred")
                self.assertEqual(replay(self.s, snap, q, 50, bound), expected)
                if rule == ("later", 2):
                    stale = replace(bound, result=replace(expected, rule=("early", 2)))
                    self.assertIsNone(replay(self.s, snap, q, 50, stale))
        self.assertEqual(tuple(self.s.log), before)

    def test_adjacent_equal_exceptions_preserve_distinct_trust(self):
        # #86: only the valid day varies; both records are already known.
        third, fourth, fifth = (date(2024, 3, d) for d in (3, 4, 5))
        reviewed = RuleException("reviewed", "p", NEXT, "UTC", "review", "Verified",
                                 "age", 1, third, fourth)
        hypothesis = RuleException("tentative", "p", NEXT, "UTC", "guess", "Hypothesis",
                                   "age", 1, fourth, fifth)
        self.s.append(reviewed)
        self.s.append(hypothesis)
        original = tuple(self.s.log)
        snap = pin(self.s)
        rule = ("v1", 1)

        # Adjacent equal-valued exceptions are not interchangeable support.
        baseline = Result(VALUE, 1, deps=("v1", "b"), rule=rule, trust="Inferred")
        stronger = Result(VALUE, 1, deps=("v1", "reviewed"), rule=rule, trust="Inferred")
        weaker = Result(CONDITIONAL, 1, assumptions=("hypothetical input tentative",),
                        deps=("v1", "tentative"), rule=rule, trust="Hypothesis")
        expected = ((NEXT, baseline), (third, stronger), (fourth, weaker), (fifth, baseline))
        receipts = {}
        for day, result in expected:
            q = replace(self.q, t_valid=day, t_known=NEXT)
            self.assertEqual(evaluate(self.s, q), result, day)
            bound = bind(self.s, snap, q, 50)
            self.assertIsNotNone(bound, day)
            self.assertEqual(replay(self.s, snap, q, 50, bound), result, day)
            receipts[day] = bound

        current, previous = receipts[fourth], receipts[third]
        # Keep the current query and pin; substitute only the previous payload.
        reused = replace(current, result=previous.result, inputs=previous.inputs)
        self.assertIsNone(replay(self.s, snap, current.query, 50, reused))
        self.assertEqual(tuple(self.s.log), original)

    def test_same_knowledge_day_requires_exact_prefix_to_restore_history(self):
        # Same day, different committed prefixes: an as-of date is not a version.
        old_rows = tuple(self.s.log)
        corrected = replace(self.fact, rid="b-corrected", value=date(2022, 3, 1))
        withdrawal = Retraction("r", "p", D, "UTC", "withdraw", "Observed", "b")
        self.s.append(withdrawal)
        self.s.append(corrected)

        self.assertIsNone(replay(self.s, self.snap, self.q, 50, self.b))
        current = bind(self.s, pin(self.s), self.q, 50)
        self.assertEqual((current.result.status, current.result.value, current.result.deps),
                         (VALUE, 2, ("v1", "r", "b-corrected")))

        # Rebuild from a caller-held exact prefix, not from the current store
        # cut at the same date, and bind fresh to the reconstructed owner.
        historical = Store()
        for row in old_rows:
            historical.append(row)
        old_snap = pin(historical)
        self.assertIsNone(replay(historical, old_snap, self.q, 50, self.b))
        restored = bind(historical, old_snap, self.q, 50)
        self.assertEqual((restored.result.status, restored.result.value, restored.result.deps),
                         (VALUE, 1, ("v1", "b")))
        self.assertEqual(replay(historical, old_snap, self.q, 50, restored), restored.result)

        later = replace(self.q, t_known=NEXT)
        self.assertEqual(bind(historical, old_snap, later, 50).result, restored.result)
        self.assertIsNone(replay(historical, old_snap, later, 50, restored))
        self.assertEqual(tuple(historical.log), old_rows)
        self.assertEqual(tuple(self.s.log), old_rows + (withdrawal, corrected))

    def test_first_local_date_separates_zero_age_missing_and_clock_underflow(self):
        first, recorded = date.min, date(1, 1, 2)
        ctx = Context("UTC-01:00")
        boundary = datetime(1, 1, 1, 1, tzinfo=timezone.utc)
        store = Store()
        rule = Rule("r", "*", first, ctx.tz, "spec", "Verified",
                    "age", "completed_years", 1, first)
        birth = Fact("b", "p", recorded, ctx.tz, "birth", "Observed",
                     "birth_date", first, first)
        store.append(rule)
        store.append(birth)
        snap = pin(store)

        for known, expected in (
                (first, Result(UNKNOWN, reason="no birth_date known for 0001-01-01",
                               deps=("r",), rule=("r", 1))),
                (recorded, Result(VALUE, 0, deps=("r", "b"), rule=("r", 1),
                                  trust="Inferred"))):
            with self.subTest(known=known):
                query = query_at_utc_v1("p", "age", valid_utc=boundary,
                                       known_through=known, context=ctx)
                self.assertEqual((query.t_valid, query.t_known), (first, known))
                evaluated = evaluate(store, query)
                self.assertEqual(evaluated, expected)
                bound = bind(store, snap, query, 50)
                self.assertIsNotNone(bound)
                replayed = replay(store, snap, query, 50, bound)
                self.assertEqual(replayed, expected)
                if expected.status == VALUE:
                    # False == 0 in Python, but the age result is an int.
                    self.assertIs(type(evaluated.value), int)
                    self.assertIs(type(replayed.value), int)

        # The last microsecond before the first local day has no date Query.
        with self.assertRaisesRegex(ValueError, "local day outside supported date range"):
            query_at_utc_v1("p", "age", valid_utc=boundary - timedelta(microseconds=1),
                            known_through=recorded, context=ctx)
        self.assertEqual(tuple(store.log), (rule, birth))

    def test_calendar_overflow_remains_unknown_on_replay(self):
        end = date.max
        start = date(9999, 12, 30)
        store = Store()
        store.append(Rule("contract-v1", "*", start, "UTC", "rule-spec", "Verified",
                          "contract", "contract_status", 1, start))
        store.append(Event("sign", "k", start, "UTC", "signed", "Observed",
                           "sign", start, (("term_days", 1),)))
        store.append(Completeness("complete", "k", end, "UTC", "log", "Observed",
                                  ("sign", "renew", "cancel"), end))
        query = query_at_utc_v1("k", "contract",
                                valid_utc=datetime(9999, 12, 31, tzinfo=timezone.utc),
                                known_through=end, context=Context("UTC"))
        budget = 50
        before_snap = pin(store)
        before = bind(store, before_snap, query, budget)
        self.assertIsNotNone(before)
        self.assertEqual((before.result.status, before.result.value), (VALUE, "inactive"))
        self.assertEqual(replay(store, before_snap, query, budget, before), before.result)

        # The sign ends on the last representable date. Renewal would go one day past it.
        store.append(Event("renew", "k", end, "UTC", "renewed", "Observed",
                           "renew", end, (("term_days", 1),)))
        self.assertIsNone(replay(store, before_snap, query, budget, before))
        snap = pin(store)
        bound = bind(store, snap, query, budget)
        self.assertIsNotNone(bound)
        self.assertEqual((bound.result.status, bound.result.value), (UNKNOWN, None))
        self.assertIn("outside date range", bound.result.reason)
        self.assertEqual(bound.result.rule, ("contract-v1", 1))
        self.assertIn(("renew", "renewed", "Observed"), bound.inputs)
        self.assertEqual(replay(store, snap, query, budget, bound), bound.result)
        promoted = replace(bound, result=replace(bound.result, status=VALUE, value="active"))
        self.assertIsNone(replay(store, snap, query, budget, promoted))

    def test_transposed_dates_cannot_replay_an_identical_result(self):
        third, fourth, fifth = (date(2024, 3, day) for day in (3, 4, 5))
        override = RuleException("x", "p", fourth, "UTC", "late override", "Observed",
                                 "age", 7, third, fifth)
        original_rows = tuple(self.s.log)
        self.s.append(override)
        snap = pin(self.s)
        budget = 50

        # The first query knows about the override but precedes its validity.
        # In the transposed query it is valid but not yet known.
        left = replace(self.q, t_valid=NEXT, t_known=fourth)
        right = replace(left, t_valid=left.t_known, t_known=left.t_valid)
        baseline = Result(VALUE, 1, deps=("v1", "b"), rule=("v1", 1), trust="Inferred")
        a, b = bind(self.s, snap, left, budget), bind(self.s, snap, right, budget)
        for q, own, other in ((left, a, b), (right, b, a)):
            with self.subTest(q=q):
                self.assertIsNotNone(own)
                self.assertEqual(own.query, q)
                self.assertEqual(own.result, baseline)
                self.assertEqual(own.inputs, (("v1", "spec", "Verified"), ("b", "birth", "Observed")))
                self.assertEqual(replay(self.s, snap, q, budget, own), baseline)
                self.assertIsNone(replay(self.s, snap, q, budget, other))

        # These axes are not generally interchangeable: only the first of
        # these transpositions applies the late report.
        applies = replace(left, t_valid=third)
        hidden = replace(applies, t_valid=fourth, t_known=third)
        self.assertEqual(evaluate(self.s, applies),
                         Result(VALUE, 7, deps=("v1", "x"), rule=("v1", 1), trust="Inferred"))
        self.assertEqual(evaluate(self.s, hidden), baseline)
        self.assertEqual(tuple(self.s.log), original_rows + (override,))

    def test_explicit_observation_date_does_not_change_the_reading(self):
        sample = "synthetic_report"
        reading = Fact("reading", sample, D, "UTC", "fixture; observed=2024-03-01",
                       "Observed", "reading", 7, D, kind="DynamicObservation")
        value_query = replace(self.q, entity=sample, attribute="reading", t_known=NEXT)
        day_query = replace(value_query, attribute="observed_on")
        old_day_query = replace(day_query, t_known=D)
        expected_value = Result(VALUE, 7, deps=("reading",), trust="Observed",
                                kind="DynamicObservation")

        # The fixture registers two separate facts; no date is read from evidence.
        for observed_day, by_deadline in ((D, True), (NEXT, False)):
            with self.subTest(observed_day=observed_day):
                store = Store()
                store.append(reading)
                self.assertEqual(evaluate(store, value_query), expected_value)
                self.assertEqual(evaluate(store, day_query).status, UNKNOWN)

                observation = Fact("observation", sample, NEXT, "UTC", "dated fixture",
                                   "Observed", "observed_on", observed_day, D)
                store.append(observation)
                snap = pin(store)
                self.assertIsNotNone(snap)
                self.assertEqual(evaluate(store, value_query), expected_value)
                old = evaluate(store, old_day_query)
                self.assertEqual((old.status, old.value, old.deps), (UNKNOWN, None, ()))
                bound = bind(store, snap, day_query, 20)
                self.assertIsNotNone(bound)
                result = replay(store, snap, day_query, 20, bound)
                self.assertEqual(result, Result(VALUE, observed_day, deps=("observation",),
                                                trust="Observed", kind="BaseHistorical"))
                self.assertIs(type(result.value), date)
                self.assertEqual(result.value <= D, by_deadline)
                self.assertEqual(store.log, [reading, observation])

    def test_deferral_and_unsupported(self):
        b = bind(self.s, self.snap, self.q, 0)
        self.assertEqual(replay(self.s, self.snap, self.q, 0, b).status, "UNKNOWN")
        other = Store()
        for row in self.s.log:
            other.append(row)
        self.assertIsNone(bind(other, self.snap, self.q, 50))
        other.append(replace(self.fact, rid="mutable", value=[]))
        self.assertIsNone(pin(other))
        self.s.log.pop()
        self.assertIsNone(pin(self.s))
        self.assertIsNone(bind(self.s, self.snap, self.q, 50))
