"""#86 GKR contract tests, including an independent day-stepping reference."""
from dataclasses import replace
from datetime import date, datetime, timedelta
import random
import unittest

from logistream.core.gkr import (
    CONDITIONAL, UNKNOWN, VALUE, Completeness, Context, Event, Fact, Query, Retraction,
    Rule, RuleException, Store, completed_years, evaluate)

TZ = "Asia/Tokyo"
C = Context(TZ)
D = date


def hdr(rid, entity, known, status="Reported"):
    return dict(rid=rid, entity=entity, known_at=known, tz=TZ, evidence="synthetic:" + rid, status=status)


def ev(rid, entity, kind, at, known=None, **payload):
    return Event(**hdr(rid, entity, known or at), kind_name=kind, at=at,
                 payload=tuple(sorted(payload.items())))


def rule(rid, attribute, function, version=1, effective=D(1900, 1, 1), known=D(1900, 1, 1)):
    return Rule(**hdr(rid, "*", known, "Verified"), attribute=attribute, function=function,
                version=version, effective_from=effective)


def q(entity, attribute, t_valid, t_known=None, context=C):
    return Query(entity, attribute, t_valid, t_known or t_valid, context)


# ---- independent reference: walk day by day, no shared code -----------------

def ref_age(birth, t, policy):
    """Count anniversaries on or before t, one year at a time."""
    if t < birth:
        return None
    age = 0
    for y in range(birth.year + 1, t.year + 1):
        try:
            anniversary = D(y, birth.month, birth.day)
        except ValueError:  # 29 Feb in a common year
            anniversary = D(y, 2, 28) if policy == "feb28" else D(y, 3, 1)
        age += anniversary <= t
    return age


def ref_tenure(spans, t):
    days, d = 0, min((s for s, _ in spans), default=t)
    while d < t:
        if any(s <= d and (e is None or d < e) for s, e in spans):
            days += 1
        d += timedelta(days=1)
    return days


def stores():
    s = Store()
    s.append(rule("r-age", "age", "completed_years", known=D(2000, 1, 1)))
    s.append(rule("r-ten", "tenure", "tenure_days", known=D(2000, 1, 1)))
    s.append(rule("r-con", "contract", "contract_status", known=D(2000, 1, 1)))
    s.append(rule("r-stk", "stock", "stock_level", known=D(2000, 1, 1)))
    s.append(rule("r-sp", "spouse", "spouse", known=D(2000, 1, 1)))
    return s


class AgeTests(unittest.TestCase):
    def setUp(self):
        self.s = stores()
        self.s.append(Fact(**hdr("b1", "p1", D(2001, 1, 1), "Observed"), attribute="birth_date",
                           value=D(1990, 6, 15), valid_from=D(1990, 6, 15)))

    def test_age_without_periodic_writes(self):
        for t, years in ((D(2020, 6, 14), 29), (D(2020, 6, 15), 30), (D(2031, 1, 1), 40)):
            r = evaluate(self.s, q("p1", "age", t, D(2001, 1, 1)))
            self.assertEqual((r.status, r.value), (VALUE, years))
            self.assertEqual(r.trust, "Inferred")       # never stronger than Inferred
            self.assertEqual(r.rule, ("r-age", 1))
            self.assertIn("b1", r.deps)
        self.assertEqual(len(self.s.log), 6)              # nothing was written by queries

    def test_not_known_yet_and_before_birth(self):
        self.assertEqual(evaluate(self.s, q("p1", "age", D(2020, 1, 1), D(2000, 6, 1))).status, UNKNOWN)
        r = evaluate(self.s, q("p1", "age", D(1980, 1, 1), D(2005, 1, 1)))
        self.assertEqual(r.status, UNKNOWN)

    def test_leap_day_policy_is_explicit(self):
        self.assertEqual(completed_years(D(2000, 2, 29), D(2001, 2, 28), "feb28"), 1)
        self.assertEqual(completed_years(D(2000, 2, 29), D(2001, 2, 28), "mar1"), 0)
        self.assertEqual(completed_years(D(2000, 2, 29), D(2004, 2, 29), "mar1"), 4)

    def test_reference_agreement(self):
        rng = random.Random(86)
        for _ in range(400):
            b = D(1950, 1, 1) + timedelta(days=rng.randrange(30000))
            t = b + timedelta(days=rng.randrange(-400, 30000))
            for p in ("feb28", "mar1"):
                self.assertEqual(completed_years(b, t, p), ref_age(b, t, p), (b, t, p))
        b = D(2000, 2, 29)
        for k in range(0, 3000):
            t = b + timedelta(days=k)
            for p in ("feb28", "mar1"):
                self.assertEqual(completed_years(b, t, p), ref_age(b, t, p), (t, p))

    def test_bitemporal_correction(self):
        self.s.append(Retraction(**hdr("x1", "p1", D(2010, 1, 1)), target="b1"))
        self.s.append(Fact(**hdr("b2", "p1", D(2010, 1, 1), "Observed"), attribute="birth_date",
                           value=D(1991, 6, 15), valid_from=D(1991, 6, 15)))
        old = evaluate(self.s, q("p1", "age", D(2020, 7, 1), D(2009, 12, 31)))
        new = evaluate(self.s, q("p1", "age", D(2020, 7, 1), D(2010, 1, 1)))
        self.assertEqual((old.value, new.value), (30, 29))
        self.assertIn("b1", [r.rid for r in self.s.log])  # raw record kept

    def test_conflict_is_unknown(self):
        self.s.append(Fact(**hdr("b3", "p1", D(2002, 1, 1)), attribute="birth_date",
                           value=D(1990, 6, 16), valid_from=D(1990, 6, 16)))
        r = evaluate(self.s, q("p1", "age", D(2020, 1, 1), D(2003, 1, 1)))
        self.assertEqual(r.status, UNKNOWN)
        self.assertIn("conflicting", r.reason)

    def test_exception_overrides_rule(self):
        self.s.append(RuleException(**hdr("e1", "p1", D(2002, 1, 1)), attribute="age", value="sealed",
                                    valid_from=D(2010, 1, 1), valid_to=D(2011, 1, 1)))
        self.assertEqual(evaluate(self.s, q("p1", "age", D(2010, 5, 1), D(2003, 1, 1))).value, "sealed")
        self.assertEqual(evaluate(self.s, q("p1", "age", D(2011, 5, 1), D(2003, 1, 1))).value, 20)

    def test_late_equal_age_exception_switches_origin_only_in_interval(self):
        # #90 development oracle: a provenance change is not a value change.
        birth_control = D(1980, 1, 1)
        self.s.append(Fact(**hdr("b-control", "p2", D(2001, 1, 1), "Observed"),
                           attribute="birth_date", value=birth_control, valid_from=birth_control))
        old_rows = tuple(self.s.log)
        old_known, arrived = D(2020, 8, 1), D(2020, 8, 2)
        e = RuleException(**hdr("e-late", "p1", arrived, "Observed"), attribute="age",
                          value=30, valid_from=D(2020, 7, 10), valid_to=D(2020, 7, 12))
        self.s.append(e)

        # Hand-written origins outside, at the start, inside, and at the
        # exclusive end. Historical and control reads always use their birth fact.
        cuts = ((D(2020, 7, 9), "b1"), (D(2020, 7, 10), "e-late"),
                (D(2020, 7, 11), "e-late"), (D(2020, 7, 12), "b1"))
        for valid, present_origin in cuts:
            for known, age_origin in ((old_known, "b1"), (arrived, present_origin)):
                for person, years, origin in (("p1", 30, age_origin), ("p2", 40, "b-control")):
                    with self.subTest(person=person, valid=valid, known=known):
                        result = evaluate(self.s, q(person, "age", valid, known))
                        self.assertEqual(
                            (result.status, result.value, result.trust, result.deps, result.rule),
                            (VALUE, years, "Inferred", ("r-age", origin), ("r-age", 1)),
                        )
        self.assertEqual(tuple(self.s.log), old_rows + (e,))

    def test_rule_versions(self):
        self.s.append(rule("r-age2", "age", "completed_years", version=2,
                           effective=D(2030, 1, 1), known=D(2002, 1, 1)))
        self.assertEqual(evaluate(self.s, q("p1", "age", D(2029, 1, 1), D(2003, 1, 1))).rule, ("r-age", 1))
        self.assertEqual(evaluate(self.s, q("p1", "age", D(2031, 1, 1), D(2003, 1, 1))).rule, ("r-age2", 2))
        self.assertEqual(evaluate(self.s, q("p1", "age", D(2031, 1, 1), D(2001, 6, 1))).rule, ("r-age", 1))

    def test_hypothesis_input_is_conditional(self):
        s = stores()
        s.append(Fact(**hdr("h", "p2", D(2001, 1, 1), "Hypothesis"), attribute="birth_date",
                      value=D(1990, 1, 1), valid_from=D(1990, 1, 1)))
        r = evaluate(s, q("p2", "age", D(2020, 1, 1), D(2002, 1, 1)))
        self.assertEqual((r.status, r.trust), (CONDITIONAL, "Hypothesis"))


class EventRuleTests(unittest.TestCase):
    def test_tenure_open_world_is_conditional(self):
        s = stores()
        s.append(ev("h1", "w", "hire", D(2010, 4, 1)))
        s.append(ev("l1", "w", "leave", D(2012, 4, 1)))
        s.append(ev("h2", "w", "hire", D(2015, 1, 1)))
        r = evaluate(s, q("w", "tenure", D(2016, 1, 1)))
        expected = ref_tenure([(D(2010, 4, 1), D(2012, 4, 1)), (D(2015, 1, 1), None)], D(2016, 1, 1))
        self.assertEqual((r.status, r.value), (CONDITIONAL, expected))
        self.assertTrue(r.assumptions)
        s.append(Completeness(**hdr("c1", "w", D(2016, 1, 1)), kinds=("hire", "leave"), through=D(2016, 1, 1)))
        r = evaluate(s, q("w", "tenure", D(2016, 1, 1)))
        self.assertEqual((r.status, r.value), (VALUE, expected))
        self.assertEqual(evaluate(s, q("w", "tenure", D(2016, 1, 2))).status, CONDITIONAL)

    def test_late_leave_coverage_and_its_withdrawal(self):
        s = stores()
        hired, through, filed, withdrawn = (D(2024, 1, i) for i in range(1, 5))
        s.append(ev("h", "w", "hire", hired))
        s.append(Completeness(**hdr("hires", "w", through), kinds=("hire",), through=through))
        s.append(Completeness(**hdr("leaves", "w", filed), kinds=("leave",), through=through))
        s.append(Retraction(**hdr("undo", "w", withdrawn), target="leaves"))
        before = tuple(s.log)

        # Hired on day 1: one day worked by day 2, two by day 3.
        # Only day 2 at the filing cut has both event kinds covered.
        for valid, known, days, status, evidence in (
            (through, through, 1, CONDITIONAL, ("hires",)),
            (through, filed, 1, VALUE, ("hires", "leaves")),
            (through, withdrawn, 1, CONDITIONAL, ("hires", "undo")),
            (filed, through, 2, CONDITIONAL, ()),
            (filed, filed, 2, CONDITIONAL, ()),
            (filed, withdrawn, 2, CONDITIONAL, ()),
        ):
            with self.subTest(valid=valid, known=known):
                result = evaluate(s, q("w", "tenure", valid, known))
                self.assertEqual((result.status, result.value, result.deps),
                                 (status, days, ("r-ten", "h") + evidence))
                self.assertEqual(bool(result.assumptions), status == CONDITIONAL)
        self.assertEqual(tuple(s.log), before)

    def test_tenure_reference_random(self):
        rng = random.Random(7)
        for i in range(60):
            s, spans, d, k = stores(), [], D(2000, 1, 1), 0
            for _ in range(rng.randrange(1, 4)):
                d += timedelta(days=rng.randrange(1, 400))
                end = d + timedelta(days=rng.randrange(1, 400))
                s.append(ev("h%d" % k, "w", "hire", d)); k += 1
                if rng.random() < 0.8:
                    s.append(ev("l%d" % k, "w", "leave", end)); k += 1
                    spans.append((d, end)); d = end
                else:
                    spans.append((d, None)); break
            t = d + timedelta(days=rng.randrange(0, 300))
            s.append(Completeness(**hdr("c", "w", t), kinds=("hire", "leave"), through=t))
            r = evaluate(s, q("w", "tenure", t))
            self.assertEqual((r.status, r.value), (VALUE, ref_tenure(spans, t)), i)

    def test_inconsistent_events_unknown(self):
        s = stores()
        s.append(ev("l1", "w", "leave", D(2010, 1, 1)))
        self.assertEqual(evaluate(s, q("w", "tenure", D(2011, 1, 1))).status, UNKNOWN)

    def test_contract(self):
        s = stores()
        s.append(ev("s1", "k", "sign", D(2020, 1, 1), term_days=365))
        s.append(ev("r1", "k", "renew", D(2020, 12, 1), term_days=365))
        s.append(Completeness(**hdr("c", "k", D(2023, 1, 1)), kinds=("sign", "renew", "cancel"),
                              through=D(2023, 1, 1)))
        self.assertEqual(evaluate(s, q("k", "contract", D(2021, 6, 1), D(2023, 1, 1))).value, "active")
        self.assertEqual(evaluate(s, q("k", "contract", D(2022, 1, 1), D(2023, 1, 1))).value, "inactive")
        s.append(ev("x", "k", "cancel", D(2021, 3, 1), known=D(2023, 2, 1)))
        old = evaluate(s, q("k", "contract", D(2021, 6, 1), D(2023, 1, 1)))
        new = evaluate(s, q("k", "contract", D(2021, 6, 1), D(2023, 2, 1)))
        self.assertEqual((old.value, new.value), ("active", "inactive"))

    def test_stock_needs_initial_and_events(self):
        s = stores()
        self.assertEqual(evaluate(s, q("sku", "stock", D(2020, 1, 1))).status, UNKNOWN)
        s.append(Fact(**hdr("i", "sku", D(2020, 1, 1), "Observed"), attribute="initial_stock",
                      value=10, valid_from=D(2020, 1, 1)))
        s.append(ev("a", "sku", "receive", D(2020, 1, 5), qty=5))
        s.append(ev("b", "sku", "ship", D(2020, 1, 9), qty=12))
        r = evaluate(s, q("sku", "stock", D(2020, 1, 10)))
        self.assertEqual((r.status, r.value), (CONDITIONAL, 3))
        s.append(ev("c", "sku", "ship", D(2020, 1, 11), qty=4))
        self.assertEqual(evaluate(s, q("sku", "stock", D(2020, 1, 12))).status, UNKNOWN)

    def test_spouse_at_time(self):
        s = stores()
        s.append(ev("m", "p", "marry", D(2005, 5, 5), partner="q"))
        s.append(ev("d", "p", "divorce", D(2010, 5, 5), partner="q"))
        s.append(Completeness(**hdr("c", "p", D(2011, 1, 1)), kinds=("marry", "divorce"), through=D(2011, 1, 1)))
        self.assertEqual(evaluate(s, q("p", "spouse", D(2008, 1, 1), D(2011, 1, 1))).value, "q")
        self.assertEqual(evaluate(s, q("p", "spouse", D(2010, 6, 1), D(2011, 1, 1))).value, "none")


class ReviewRegressionTests(unittest.TestCase):
    """Findings of the independent review of PR #165."""

    def test_refuted_retraction_keeps_hire_until_actual_retraction(self):
        s = stores()
        first, second, third = (D(2020, 1, i) for i in (1, 2, 3))
        s.append(ev("h", "w", "hire", first))
        s.append(Retraction(**hdr("void", "w", second, "Refuted"), target="h"))
        s.append(Completeness(**hdr("c", "w", second), kinds=("hire", "leave"), through=second))
        s.append(Retraction(**hdr("withdraw", "w", third), target="h"))
        before = evaluate(s, q("w", "tenure", second, second))
        after = evaluate(s, q("w", "tenure", second, third))
        self.assertEqual((before.status, before.value), (VALUE, 1))
        self.assertIn("h", before.deps)
        self.assertEqual((after.status, after.value), (VALUE, 0))
        self.assertEqual([r.rid for r in s.log[-4:]], ["h", "void", "c", "withdraw"])

    def test_event_payload_requires_unique_keys(self):
        day = D(2020, 1, 1)
        for payload in ((("qty", 1), ("qty", 5)), (("qty", 1), ("qty", 1)),
                        (("qty",),), (("qty", []),), (("qty", 2), ("id", "a"))):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                Event(**hdr("a", "sku", day), kind_name="receive", at=day, payload=payload)

    def test_contract_end_date_range(self):
        day = D(9999, 12, 30)
        s = stores()
        s.append(ev("s", "k", "sign", day, term_days=1))
        self.assertEqual(evaluate(s, q("k", "contract", day)).value, "active")
        self.assertEqual(evaluate(s, q("k", "contract", D.max)).value, "inactive")
        s.append(ev("r", "k", "renew", D.max, term_days=1))
        self.assertEqual(evaluate(s, q("k", "contract", D.max)).status, UNKNOWN)
        for term in (1, 10**12):
            s = stores()
            s.append(ev("s", "k", "sign", D.max, term_days=term))
            self.assertEqual(evaluate(s, q("k", "contract", D.max)).status, UNKNOWN)

    def stock_with_withdrawal(self, status, tz=TZ, entity="sku", kind="receive", at=None):
        s = stores()
        first, second, third = (D(2020, 1, i) for i in (1, 2, 3))
        s.append(Fact(**hdr("i", "sku", first), attribute="initial_stock",
                      value=10, valid_from=first))
        s.append(ev("e", entity, kind, at or second, known=second, qty=5))
        s.append(Completeness(**hdr("c", "sku", second), kinds=("receive", "ship"), through=second))
        s.append(Retraction(**dict(hdr("x", entity, third, status), tz=tz), target="e"))
        return s, q("sku", "stock", second, third)

    def test_hypothetical_withdrawal_is_not_unconditional(self):
        s, query = self.stock_with_withdrawal("Hypothesis")
        before = evaluate(s, q("sku", "stock", query.t_valid))
        self.assertEqual((before.status, before.value), (VALUE, 15))
        self.assertNotIn("x", before.deps)
        result = evaluate(s, query)
        self.assertEqual((result.status, result.value, result.trust), (CONDITIONAL, 10, "Hypothesis"))
        self.assertIn("x", result.deps)
        self.assertIn("hypothetical input x", result.assumptions)
        self.assertNotIn("e", [r.rid for r in s.asof(query.t_known)])
        self.assertEqual(evaluate(s, query, budget=5).status, UNKNOWN)
        self.assertEqual(evaluate(s, query, budget=6), result)

    def test_withdrawal_tz_and_refutation(self):
        s, query = self.stock_with_withdrawal("Reported", "UTC")
        result = evaluate(s, query)
        self.assertEqual(result.status, UNKNOWN)
        self.assertIn("x", result.deps)
        self.assertIn("UTC", result.reason)
        s, query = self.stock_with_withdrawal("Refuted", "UTC")
        result = evaluate(s, query)
        self.assertEqual((result.status, result.value), (VALUE, 15))
        self.assertNotIn("x", result.deps)

    def test_unrelated_withdrawals_do_not_taint_stock(self):
        for change in (dict(entity="other"), dict(kind="hire"), dict(at=D(2020, 1, 1))):
            with self.subTest(change=change):
                s, query = self.stock_with_withdrawal("Hypothesis", "UTC", **change)
                result = evaluate(s, query)
                self.assertEqual((result.status, result.value), (VALUE, 10))
                self.assertNotIn("x", result.deps)
                self.assertFalse(result.assumptions)

    def test_direct_observation_kind(self):
        day = D(2020, 1, 1)
        s = stores()
        for kind in ("DynamicObservation", "BaseHistorical"):
            s.append(Fact(**hdr(kind, "sku", day), attribute="price", value=8,
                          valid_from=day, kind=kind))
            result = evaluate(s, q("sku", "price", day))
            if kind == "DynamicObservation":
                self.assertEqual((result.status, result.value, result.kind), (VALUE, 8, kind))
            else:
                self.assertEqual(result.status, UNKNOWN)

    def test_refuted_completeness_is_ignored(self):
        s = stores()
        s.append(ev("h", "w", "hire", D(2010, 1, 1)))
        s.append(Completeness(**hdr("c", "w", D(2011, 1, 1), "Refuted"), kinds=("hire", "leave"),
                              through=D(2011, 1, 1)))
        r = evaluate(s, q("w", "tenure", D(2011, 1, 1)))
        self.assertEqual(r.status, CONDITIONAL)
        self.assertNotIn("c", r.deps)

    def test_refuted_newer_initial_stock_does_not_hide_events(self):
        s = stores()
        s.append(Fact(**hdr("i", "sku", D(2020, 1, 1), "Observed"), attribute="initial_stock",
                      value=10, valid_from=D(2020, 1, 1)))
        s.append(ev("a", "sku", "receive", D(2020, 1, 5), qty=5))
        s.append(Fact(**hdr("j", "sku", D(2020, 1, 6), "Refuted"), attribute="initial_stock",
                      value=10, valid_from=D(2020, 1, 6)))
        self.assertEqual(evaluate(s, q("sku", "stock", D(2020, 1, 10))).value, 15)
        day = D(2020, 1, 10)
        s.append(Completeness(**hdr("c", "sku", day), kinds=("receive", "ship"), through=day))
        result = evaluate(s, q("sku", "stock", day))
        self.assertEqual((result.status, result.value), (VALUE, 15))
        self.assertNotIn("j", result.deps)

    def test_completeness_cannot_cover_the_future(self):
        with self.assertRaises(ValueError):
            Completeness(**hdr("c", "w", D(2011, 1, 1)), kinds=("hire",), through=D(2012, 1, 1))

    def test_rule_time_zone_mismatch_is_unknown(self):
        s = Store()
        s.append(Rule(**dict(hdr("r", "*", D(2000, 1, 1), "Verified"), tz="UTC"), attribute="age",
                      function="completed_years", version=1, effective_from=D(1900, 1, 1)))
        s.append(Fact(**hdr("b", "p", D(2001, 1, 1)), attribute="birth_date",
                      value=D(1990, 1, 1), valid_from=D(1990, 1, 1)))
        self.assertEqual(evaluate(s, q("p", "age", D(2020, 1, 1), D(2002, 1, 1))).status, UNKNOWN)

    def test_same_day_events_follow_registration_order(self):
        s = stores()
        s.append(ev("z-hire", "w", "hire", D(2010, 1, 1)))
        s.append(ev("a-leave", "w", "leave", D(2010, 1, 1)))
        r = evaluate(s, q("w", "tenure", D(2011, 1, 1)))
        self.assertEqual(r.value, 0)

    def test_renew_after_cancel_is_rejected(self):
        s = stores()
        s.append(ev("s1", "k", "sign", D(2020, 1, 1), term_days=365))
        s.append(ev("x", "k", "cancel", D(2020, 6, 1)))
        s.append(ev("r", "k", "renew", D(2020, 6, 1), term_days=365))
        self.assertEqual(evaluate(s, q("k", "contract", D(2020, 7, 1))).status, UNKNOWN)
        s2 = stores()
        s2.append(ev("s1", "k", "sign", D(2020, 1, 1), term_days=365))
        s2.append(ev("x", "k", "cancel", D(2020, 6, 1)))
        s2.append(ev("s2", "k", "sign", D(2020, 6, 1), term_days=30))
        self.assertEqual(evaluate(s2, q("k", "contract", D(2020, 6, 15))).value, "active")

    def test_unrelated_completeness_not_a_dependency(self):
        s = stores()
        s.append(Fact(**hdr("b", "p", D(2001, 1, 1)), attribute="birth_date",
                      value=D(1990, 1, 1), valid_from=D(1990, 1, 1)))
        s.append(ev("m", "p", "marry", D(2001, 1, 1), partner="q"))
        s.append(Completeness(**hdr("c", "p", D(2002, 1, 1), "Hypothesis"), kinds=("hire",),
                              through=D(2002, 1, 1)))
        r = evaluate(s, q("p", "spouse", D(2002, 1, 1)))
        self.assertNotIn("c", r.deps)
        self.assertEqual(r.trust, "Inferred")


class RejectionTests(unittest.TestCase):
    def test_no_implicit_clock_or_context(self):
        for bad in (None, "2020-01-01", datetime(2020, 1, 1)):
            with self.assertRaises(ValueError):
                Query("p", "age", bad, D(2020, 1, 1), C)
            with self.assertRaises(ValueError):
                Query("p", "age", D(2020, 1, 1), bad, C)
        with self.assertRaises(ValueError):
            Query("p", "age", D(2020, 1, 1), D(2020, 1, 1), None)
        with self.assertRaises(ValueError):
            Context("")
        with self.assertRaises(ValueError):
            Context(TZ, calendar="julian")

    def test_invalid_fixed_offset_is_rejected_by_context_and_record(self):
        day = D(2026, 1, 1)
        record = Fact(**hdr("sample", "p", day), attribute="reading", value=7, valid_from=day)
        for label in ("UTC+14:01", "UTC-14:01", "UTC+09:60", "UTC-09:60", "UTC+99:00",
                      "UTC+９９:００", "UTC+０９:００", "UTC-٠٩:٠٠", "UTC+9:00", "UTC-00:00"):
            with self.subTest(label=label):
                with self.assertRaises(ValueError):
                    Context(label)
                with self.assertRaises(ValueError):
                    replace(record, tz=label)

    def test_time_zone_mismatch_is_unknown(self):
        s = stores()
        s.append(Fact(**hdr("b", "p", D(2001, 1, 1)), attribute="birth_date",
                      value=D(1990, 1, 1), valid_from=D(1990, 1, 1)))
        r = evaluate(s, q("p", "age", D(2020, 1, 1), D(2002, 1, 1), Context("UTC")))
        self.assertEqual(r.status, UNKNOWN)

    def test_bad_records(self):
        with self.assertRaises(ValueError):
            rule("r", "age", "eval")                       # rules carry no code
        with self.assertRaises(ValueError):
            Fact(**hdr("f", "p", D(2001, 1, 1)), attribute="x", value=1,
                 valid_from=D(2001, 1, 2), valid_to=D(2001, 1, 1))
        with self.assertRaises(ValueError):
            Fact(**hdr("f", "p", D(2001, 1, 1), "Certain"), attribute="x", value=1, valid_from=D(2001, 1, 1))
        with self.assertRaises(ValueError):
            Fact(**dict(hdr("f", "p", D(2001, 1, 1)), evidence=""), attribute="x", value=1,
                 valid_from=D(2001, 1, 1))
        s = stores()
        with self.assertRaises(ValueError):
            s.append(ev("old", "p", "hire", D(1999, 1, 1)))  # transaction time went backwards
        with self.assertRaises(ValueError):
            s.append(rule("r-age", "age", "completed_years", known=D(2000, 1, 1)))
        with self.assertRaises(ValueError):
            s.append(Retraction(**hdr("x", "p", D(2001, 1, 1)), target="missing"))

    def test_ambiguous_rule_version_and_budget(self):
        s = stores()
        s.append(Fact(**hdr("b", "p", D(2001, 1, 1)), attribute="birth_date",
                      value=D(1990, 1, 1), valid_from=D(1990, 1, 1)))
        self.assertEqual(evaluate(s, q("p", "age", D(2020, 1, 1), D(2002, 1, 1)), budget=0).status, UNKNOWN)
        s.append(rule("r-dup", "age", "completed_years", known=D(2002, 1, 1)))
        r = evaluate(s, q("p", "age", D(2020, 1, 1), D(2003, 1, 1)))
        self.assertEqual(r.status, UNKNOWN)
        self.assertIn("ambiguous", r.reason)

    def test_refuted_and_unknown_attribute(self):
        s = stores()
        s.append(Fact(**hdr("b", "p", D(2001, 1, 1), "Refuted"), attribute="birth_date",
                      value=D(1990, 1, 1), valid_from=D(1990, 1, 1)))
        self.assertEqual(evaluate(s, q("p", "age", D(2020, 1, 1), D(2002, 1, 1))).status, UNKNOWN)
        self.assertEqual(evaluate(s, q("p", "height", D(2020, 1, 1), D(2002, 1, 1))).status, UNKNOWN)


if __name__ == "__main__":
    unittest.main()
