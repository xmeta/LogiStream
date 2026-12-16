"""Hand-pinned value and provenance across two real derived transformations."""
from dataclasses import replace
from datetime import date
import unittest
from unittest.mock import patch

from logistream.core import gkr, gkr_replay
from reproduction import amc_exception_repeat_dev as dev

def day(n):
    return date(2022, 1, n)

R = gkr.Rule("r","*",day(1),"UTC","age-rule","Verified","age","completed_years",1,date.min)
B = gkr.Fact("b","p",day(1),"UTC","birth-source","Observed","birth_date",date(2000,1,1),date.min)
X = gkr.RuleException("x","p",day(4),"UTC","exception-source","Observed","age",22,day(5),day(7))
W = gkr.Retraction("w","p",day(8),"UTC","withdrawal-source","Observed","x")
GRID = tuple(gkr.Query("p","age",day(valid),day(known),gkr.Context("UTC"))
             for known in (7,8) for valid in (4,5,6,7))


def store(*rows):
    out = gkr.Store()
    for row in rows:
        out.append(row)
    return out


class RepeatExceptionTest(unittest.TestCase):
    def setUp(self):
        self.source = store(R,B,X,W)
        self.pin = gkr_replay.pin(self.source)

    def gate(self, plan, budget=100):
        return dev.check(self.source,self.pin,GRID,budget,plan)

    def test_supported_equivalence_and_actual_second_stage(self):
        first = dev.first(self.source,self.pin)
        self.assertEqual(first.fragments, ((day(5),day(6)),(day(6),day(7))))
        reordered = replace(first, fragments=first.fragments[::-1])
        self.assertNotEqual(first,reordered)
        expected = dev.Verdict(dev.Status.PASS,8,8)
        for form in (first,reordered):
            with patch.object(dev,"second",wraps=dev.second) as run:
                self.assertEqual(self.gate(form),dev.RepeatVerdict(dev.Status.PASS,expected,expected))
                run.assert_called_once_with(form)
        second = dev.second(reordered)
        self.assertIs(self.gate(second).status,dev.Status.REJECT)
        self.assertEqual((second.phase,second.fragments), (2,((day(5),day(7)),)))
        # Hand-pinned oracle for original and independently rebuilt C2;
        # the second stage was computed only from reordered C1.
        reconstructed, _ = dev._materialize(second)
        for j,q in enumerate(GRID):
            active = j in (1,2)
            withdrawn = j in (5,6)
            deps = ("r","x") if active else (("r","w","b") if withdrawn else ("r","b"))
            for s in (self.source,reconstructed):
                a = gkr.evaluate(s,q)
                self.assertEqual((a.status,a.value,a.trust,a.rule,a.deps),
                                 ("VALUE",22,"Inferred",("r",1),deps))

    def test_meaning_lost_in_c1_survives_to_c2_and_blocks_whole_candidate(self):
        first = dev.first(self.source,self.pin)
        cases = (
            (replace(first,fragments=first.fragments + ((day(7),day(8)),)), "interval"),
            (replace(first,withdrawal=None), "withdrawal"),
            (replace(first,exception=replace(first.exception,evidence="other")), "exception"),
            (replace(first,exception=replace(first.exception,status="Hypothesis")), "exception"),
        )
        for compromised, reason in cases:
            with self.subTest(reason=reason):
                final = dev.second(compromised)
                with patch.object(dev,"second",wraps=dev.second) as generate:
                    out = self.gate(compromised)
                    generate.assert_not_called()
                self.assertEqual((out.status,out.first.denominator),(dev.Status.REJECT,8))
                self.assertIn(reason,out.first.differences)
                self.assertTrue(any(type(q) is gkr.Query for q in out.first.differences))
                self.assertEqual((out.second.status,out.second.compared,out.second.denominator),
                                 (dev.Status.UNKNOWN,0,8))
                derived,_=dev._materialize(final)
                self.assertEqual(tuple(gkr.evaluate(derived,q).value for q in GRID),(22,)*8)
        # Entire omission cannot masquerade as a valid derived plan.
        self.assertIs(self.gate(replace(first,fragments=())).status,dev.Status.REJECT)

    def test_stale_and_inconclusive_are_not_success(self):
        source = store(R,B,X)
        old_pin = gkr_replay.pin(source)
        old = dev.first(source,old_pin)
        self.assertIs(dev.check(source,old_pin,GRID,100,old).status,dev.Status.PASS)
        source.append(W)
        current = gkr_replay.pin(source)
        for current_pin in (old_pin,current):
            stale = dev.check(source,current_pin,GRID,100,old)
            self.assertEqual((stale.status,stale.first.compared,stale.first.denominator),
                             (dev.Status.UNKNOWN,0,8))
        # Re-labeling the stale plan does not restore missing evidence.
        self.assertIs(dev.check(source,current,GRID,100,replace(old,snapshot=current)).status,dev.Status.REJECT)
        good = dev.first(source,current)
        with patch.object(dev,"second",wraps=dev.second) as generate:
            narrow = dev.check(source,current,GRID,1,good)
            generate.assert_not_called()
        self.assertIs(narrow.status,dev.Status.UNKNOWN)
        self.assertEqual((narrow.first.denominator,narrow.second.denominator),(8,8))
        self.assertLess(narrow.first.compared,8)

    def test_repaired_lookalike_c2_cannot_replace_the_bad_parent(self):
        first = dev.first(self.source,self.pin)
        damaged = replace(first,withdrawal=None)
        lookalike = replace(dev.second(damaged),withdrawal=W)
        self.assertEqual(lookalike,dev.second(first))
        self.assertIs(self.gate(lookalike).status,dev.Status.REJECT)
        with patch.object(dev,"second",return_value=lookalike) as generate:
            verdict = self.gate(damaged)
            generate.assert_not_called()
        self.assertEqual((verdict.first.status,verdict.second.compared),
                         (dev.Status.REJECT,0))

    def test_c2_only_fault_and_c2_unknown_are_distinct(self):
        first = dev.first(self.source,self.pin)
        actual = dev.second(first)
        variants = ((replace(actual,withdrawal=None),dev.Status.REJECT,8),
                    (replace(actual,snapshot=gkr_replay.pin(self.source)),dev.Status.UNKNOWN,0))
        for generated,expected,count in variants:
            with self.subTest(expected=expected):
                with patch.object(dev,"second",return_value=generated) as generate:
                    verdict = self.gate(first)
                    generate.assert_called_once_with(first)
                self.assertEqual((verdict.first.status,verdict.first.compared),(dev.Status.PASS,8))
                self.assertEqual((verdict.status,verdict.second.status,verdict.second.compared,
                                  verdict.second.denominator),(expected,expected,count,8))
        with patch.object(dev,"second",side_effect=ValueError("bad fold")) as generate:
            verdict = self.gate(first)
            generate.assert_called_once_with(first)
        self.assertEqual((verdict.status,verdict.first.compared,verdict.second.compared,
                          verdict.second.denominator),(dev.Status.UNKNOWN,8,0,8))
        self.assertEqual(verdict.second.differences,("second generation failed",))
