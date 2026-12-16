"""Independent UTC/date and support oracles for a synthetic A -> B -> A table."""
from copy import deepcopy
from hashlib import sha256
import unittest

from reproduction.gkr_age_transition_table_dev import bind, check
from reproduction.gkr_age_wire_dev import canonical, encode, parse
from tests.test_gkr_month_age import RULE, OLD, WITHDRAW, NEW


class AgeTransitionTableTests(unittest.TestCase):
    def setUp(self):
        self.raw = canonical(encode((RULE, OLD, WITHDRAW, NEW)))
        self.scope = dict(digest=sha256(self.raw).hexdigest(), ends=[2, 4], selected=4,
                          entity="p", valid_utc="2026-12-20T00:00:00+00:00",
                          known_through="2026-12-02", tz="UTC", calendar="gregorian",
                          leap="feb28", budget=100)
        self.table = dict(region="synthetic-region", version="fixed",
                          start="2026-12-19T00:00:00+00:00", end="2026-12-22T00:00:00+00:00",
                          initial=480, changes=[["2026-12-19T15:30:00+00:00", 540],
                                                ["2026-12-20T15:30:00+00:00", 480]])

    def test_each_switch_and_repeated_local_wall_time(self):
        # At the second switch the local wall clock returns to 23:30.
        # 15:00Z (+09) and 16:00Z (+08) both denote local midnight Dec 21.
        cases = [
            ("2026-12-19T00:00:00+00:00", 480, "2026-12-19", [25]),
            ("2026-12-19T15:29:59.999999+00:00", 480, "2026-12-19", [25]),
            ("2026-12-19T15:30:00+00:00", 540, "2026-12-20", [26]),
            ("2026-12-20T15:00:00+00:00", 540, "2026-12-21", [26]),
            ("2026-12-20T15:29:59.999999+00:00", 540, "2026-12-21", [26]),
            ("2026-12-20T15:30:00+00:00", 480, "2026-12-20", [26]),
            ("2026-12-20T16:00:00+00:00", 480, "2026-12-21", [26]),
        ]
        receipts = {}
        for utc, offset, day, age in cases:
            s = dict(self.scope, valid_utc=utc)
            current = bind(self.raw, s, self.table)
            x = parse(current)
            self.assertEqual((x["offset_minutes"], x["derived"]["valid_day"],
                              x["derived"]["result"]["value"]), (offset, day, age))
            self.assertEqual([row[1]["rid"] for row in x["derived"]["sources"]], ["r", "u", "d"])
            self.assertEqual(check(self.raw, s, self.table, current), current)
            receipts[utc] = current
        s = dict(self.scope, valid_utc=cases[-1][0])
        self.assertIsNone(check(self.raw, s, self.table, receipts[cases[3][0]]))

    def test_same_answer_different_full_table_and_history(self):
        a = bind(self.raw, self.scope, self.table)
        b_table = deepcopy(self.table)
        b_table["changes"][1][0] = "2026-12-20T16:30:00+00:00"
        b = bind(self.raw, self.scope, b_table)
        # At this UTC the current offset, evidence and full inner wire bytes agree.
        self.assertEqual(parse(a)["derived"], parse(b)["derived"])
        self.assertIsNone(check(self.raw, self.scope, b_table, a))
        self.assertEqual(check(self.raw, self.scope, b_table, b), b)
        old_scope = dict(self.scope, selected=2, known_through="2026-12-01",
                         valid_utc="2026-12-19T15:30:00+00:00")
        old = bind(self.raw, old_scope, self.table)
        old_packet = parse(old)["derived"]
        self.assertEqual(old_packet["result"]["value"], [25, 26])
        self.assertEqual([row[1]["rid"] for row in old_packet["sources"]], ["r", "m"])
        self.assertIsNone(check(self.raw, self.scope, self.table, old))

    def test_independent_commit_and_knowledge_cuts_at_same_utc(self):
        scope = dict(self.scope, valid_utc="2026-12-19T15:30:00+00:00")
        recent = bind(self.raw, scope, self.table)
        self.assertEqual(parse(recent)["derived"]["result"]["value"], [26])
        for changes in (dict(selected=2), dict(known_through="2026-12-01")):
            with self.subTest(changes=changes):
                old_scope = dict(scope, **changes)
                fresh = bind(self.raw, old_scope, self.table)
                inner = parse(fresh)["derived"]
                self.assertEqual(inner["valid_day"], "2026-12-20")
                self.assertEqual(inner["result"]["value"], [25, 26])
                self.assertEqual([row[1]["rid"] for row in inner["sources"]], ["r", "m"])
                self.assertIsNone(check(self.raw, old_scope, self.table, recent))
                self.assertIsNone(check(self.raw, scope, self.table, fresh))
                self.assertEqual(check(self.raw, old_scope, self.table, fresh), fresh)

    def test_redundant_switch_is_allowed_and_bound(self):
        table = deepcopy(self.table)
        table["changes"].insert(1, ["2026-12-20T12:00:00+00:00", 540])
        scope = dict(self.scope, valid_utc="2026-12-20T15:00:00+00:00")
        original = bind(self.raw, scope, self.table)
        expanded = bind(self.raw, scope, table)
        self.assertEqual(parse(expanded)["offset_minutes"], 540)
        self.assertEqual(parse(original)["derived"], parse(expanded)["derived"])
        self.assertEqual(parse(expanded)["table"], table)
        self.assertIsNone(check(self.raw, scope, table, original))
        self.assertIsNone(check(self.raw, scope, self.table, expanded))
        self.assertEqual(check(self.raw, scope, table, expanded), expanded)

    def test_outside_and_malformed_rule_tables(self):
        for at in ("2026-12-18T23:59:59+00:00", self.table["end"],
                   "2026-12-19T00:00:00+01:00"):
            self.assertIsNone(bind(self.raw, dict(self.scope, valid_utc=at), self.table))
        for change in (
            { "changes": list(reversed(self.table["changes"])) },
            { "changes": [self.table["changes"][0], self.table["changes"][0]] },
            { "changes": [self.table["changes"][0], [self.table["end"], 480]] },
            { "changes": [self.table["changes"][0], ["2026-12-20T15:30:00", 480]] },
            { "changes": [self.table["changes"][0], ["2026-12-20T15:30:00+00:00", 841]] },
            { "initial": True },
        ):
            with self.subTest(change=change):
                self.assertIsNone(bind(self.raw, self.scope, self.table | change))
