import unittest
from dataclasses import replace
from datetime import date

from logistream.core import gkr as g, gkr_replay as replay
from reproduction.gkr_spouse_view_dev import NoSpouse, Partner, SpouseView, check

D0, D1, D2, D3 = (date(2001, 1, day) for day in range(1, 5))
KINDS = ("marry", "divorce")
BUDGET = 64


def hdr(rid, known, *, subject="p", status="Observed"):
    return dict(rid=rid, entity=subject, known_at=known, tz="UTC",
                evidence="fixture:" + rid, status=status)


def rule():
    return g.Rule(**hdr("r", D0, subject="*", status="Verified"), attribute="spouse",
                  function="spouse", version=1, effective_from=D0)


def complete(rid, known, kinds=KINDS):
    return g.Completeness(**hdr(rid, known), kinds=kinds, through=D2)


def event(rid, kind, partner, *, known=D1, at=D1):
    return g.Event(**hdr(rid, known), kind_name=kind, at=at,
                   payload=() if partner is None else (("partner", partner),))


def ask(known=D3):
    return g.Query("p", "spouse", D2, known, g.Context("UTC"))


def store(*rows):
    s = g.Store()
    for row in (rule(), *rows):
        s.append(row)
    return s


def receipt(s, q, budget=BUDGET):
    pin = replay.pin(s)
    return pin, replay.bind(s, pin, q, budget)


class SpouseViewTests(unittest.TestCase):
    def test_identical_whole_results_from_two_real_origins(self):
        q = ask()
        for coverage in (KINDS, ("marry",)):
            with self.subTest(coverage=coverage):
                a = store(complete("c1", D2, coverage), complete("c2", D2))
                b = store(event("c1", "marry", "none", known=D2, at=D2), complete("c2", D2))
                ap, av = receipt(a, q)
                bp, bv = receipt(b, q)
                self.assertEqual(av.result, bv.result)
                self.assertEqual(av.result.deps, ("r", "c1", "c2"))
                self.assertEqual(av.result.status, g.VALUE)
                self.assertEqual(av.result.value, "none")
                self.assertEqual(check(a, ap, q, BUDGET, av), SpouseView(av.result, NoSpouse()))
                self.assertEqual(check(b, bp, q, BUDGET, bv), SpouseView(bv.result, Partner("none")))
                self.assertIsNone(check(a, ap, q, BUDGET, bv))
                self.assertIsNone(check(b, bp, q, BUDGET, av))

    def test_same_day_divorce_withdrawal_and_replacement(self):
        # Same-day append order is marry, divorce. At the earlier knowledge
        # date only that sequence is visible; later the divorce is withdrawn.
        s = store(event("m", "marry", "none"),
                  event("d", "divorce", "none", known=D1),
                  complete("c", D2),
                  g.Retraction(**hdr("undo", D3), target="d"))
        old_q, new_q = ask(D2), ask(D3)
        op, ov = receipt(s, old_q)
        np, nv = receipt(s, new_q)
        self.assertEqual(check(s, op, old_q, BUDGET, ov).relation, NoSpouse())
        self.assertEqual(check(s, np, new_q, BUDGET, nv).relation, Partner("none"))
        self.assertEqual(ov.result.value, nv.result.value)
        self.assertIn("undo", nv.result.deps)
        self.assertIsNone(check(s, np, new_q, BUDGET, ov))
        s.append(g.Retraction(**hdr("undo-m", D3), target="m"))
        s.append(event("new", "marry", "none ", known=D3))
        self.assertIsNone(check(s, np, new_q, BUDGET, nv))
        pin, bound = receipt(s, new_q)
        self.assertEqual(check(s, pin, new_q, BUDGET, bound).relation, Partner("none "))
        reverse = store(event("d", "divorce", "none"), event("m", "marry", "none"))
        pin, bound = receipt(reverse, new_q)
        self.assertEqual(bound.result.status, g.UNKNOWN)
        self.assertEqual(check(reverse, pin, new_q, BUDGET, bound), SpouseView(bound.result, None))

    def test_preserve_conditional_unknown_and_refuse_non_rule_candidates(self):
        q = ask()
        for s, relation, status in (
            (store(), NoSpouse(), g.CONDITIONAL),
            (store(event("m", "marry", "NONE")), Partner("NONE"), g.CONDITIONAL),
            (store(event("m", "marry", None)), None, g.UNKNOWN),
        ):
            pin, bound = receipt(s, q)
            self.assertEqual(bound.result.status, status)
            self.assertEqual(check(s, pin, q, BUDGET, bound), SpouseView(bound.result, relation))
            self.assertIsNone(check(s, pin, q, BUDGET, replace(bound, result=replace(bound.result, deps=()))))
            self.assertIsNone(check(s, pin, q, BUDGET - 1, bound))
        override = store(g.RuleException(**hdr("x", D2), attribute="spouse",
                                        value="none", valid_from=D1, valid_to=D3))
        pin, bound = receipt(override, q)
        self.assertEqual(bound.result.value, "none")
        self.assertIsNone(check(override, pin, q, BUDGET, bound))
        raw = g.Store()
        raw.append(g.Fact(**hdr("f", D2), attribute="spouse", value="none", valid_from=D1))
        pin, bound = receipt(raw, q)
        self.assertIsNone(check(raw, pin, q, BUDGET, bound))

    def test_unresolved_rule_or_scan_preserves_unknown_without_relation(self):
        q = ask()
        limited = store(event("m", "marry", "none"))
        pin, bound = receipt(limited, q, 0)
        self.assertEqual(bound.result.status, g.UNKNOWN)
        self.assertEqual(check(limited, pin, q, 0, bound), SpouseView(bound.result, None))
        ambiguous = store(replace(rule(), rid="another"))
        pin, bound = receipt(ambiguous, q)
        self.assertEqual(bound.result.status, g.UNKNOWN)
        self.assertIn("ambiguous", bound.result.reason)
        self.assertEqual(check(ambiguous, pin, q, BUDGET, bound), SpouseView(bound.result, None))
        override = store(g.RuleException(**hdr("x", D2), attribute="spouse",
                                        value="none", valid_from=D1, valid_to=D3))
        pin, bound = receipt(override, q, 1)
        self.assertEqual(bound.result.status, g.UNKNOWN)
        self.assertEqual(check(override, pin, q, 1, bound), SpouseView(bound.result, None))
        pin, bound = receipt(override, q)
        self.assertEqual(bound.result.status, g.VALUE)
        self.assertIsNone(check(override, pin, q, BUDGET, bound))
