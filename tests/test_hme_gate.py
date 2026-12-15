from dataclasses import replace
import unittest

from logistream.experiments.hme_gate import Address, Kind, Version, read_plan, write_target


class GateTests(unittest.TestCase):
    def setUp(self):
        self.v = Version("tip", "schema", "router", "model", "tenant/time", 3)
        self.q = Address(self.v, Kind.BINDING, "parent", ("a", "b"), "child")

    def test_read_and_write_are_distinct(self):
        for kind in Kind:
            q = replace(self.q, kind=kind)
            self.assertEqual(read_plan(q, self.v, q, allowed=True, budget=2), (kind.value, "exact"))
            self.assertEqual(write_target(q, self.v, admitted=True), None if kind is Kind.SEARCH else q)
            self.assertIsNone(write_target(q, self.v, admitted=False))
            self.assertEqual(read_plan(q, self.v, q, allowed=True, budget=1), ("exact",))

    def test_equal_reconstructed_write_and_read_keys_share_the_plan(self):
        current = replace(self.v)
        key = write_target(self.q, current, admitted=True)
        self.assertEqual(key, self.q)
        query = replace(self.q, version=replace(self.v))
        self.assertEqual(query, key)
        self.assertIsNot(query, key)
        self.assertIsNot(query.version, current)
        self.assertEqual(read_plan(query, current, key, allowed=True, budget=1), ("exact",))
        self.assertEqual(read_plan(query, current, key, allowed=True, budget=2), ("R", "exact"))

    def test_untrusted_or_stale_requests_abstain(self):
        for budget in (True, 0, -1, float("nan"), float("inf")):
            self.assertFalse(read_plan(self.q, self.v, self.q, allowed=True, budget=budget))
        for allowed in (False, 1, None):
            self.assertFalse(read_plan(self.q, self.v, self.q, allowed=allowed, budget=2))
            self.assertIsNone(write_target(self.q, self.v, admitted=allowed))
        for field in vars(self.v):
            stale = replace(self.v, **{field: 2 if field == "watermark" else "other"})
            old = replace(self.q, version=stale)
            self.assertFalse(read_plan(old, self.v, old, allowed=True, budget=2))
            self.assertIsNone(write_target(old, self.v, admitted=True))
            self.assertEqual(read_plan(self.q, self.v, old, allowed=True, budget=2), ("exact",))

    def test_mismatch_is_not_negative_evidence(self):
        for candidate in (None, replace(self.q, arguments=("b", "a")), replace(self.q, role="parent"),
                          replace(self.q, predicate="ancestor"), replace(self.q, kind=Kind.FACT)):
            self.assertEqual(read_plan(self.q, self.v, candidate, allowed=True, budget=2), ("exact",))
        with self.assertRaises(ValueError):
            replace(self.q, kind="E")
        with self.assertRaises(ValueError):
            replace(self.v, watermark=True)
