"""Fixed UTC contract boundaries for #87; not a civil-law policy."""
from dataclasses import replace
from datetime import date
import unittest

from logistream.core import gkr, gkr_replay


def day(n):
    return date(2031, 1, n)


def event(rid, known, at, kind, term=None):
    payload = () if term is None else (("term_days", term),)
    return gkr.Event(rid, "k", day(known), "UTC", "src:" + rid, "Observed",
                     kind, day(at), payload)


RULE = gkr.Rule("rule", "*", day(1), "UTC", "spec", "Verified",
                "contract", "contract_status", 1, day(1))
SIGN = event("sign", 1, 1, "sign", 2)  # exclusive end day 3
FUTURE = event("future", 2, 6, "cancel")
RENEW = event("z-renew", 3, 3, "renew", 2)  # new exclusive end day 5
CANCEL = event("a-cancel", 3, 3, "cancel")
COVER = gkr.Completeness("cover", "k", day(3), "UTC", "src:cover", "Observed",
                         ("sign", "renew", "cancel"), day(3))
UNDO_CANCEL = gkr.Retraction("undo-cancel", "k", day(4), "UTC", "audit:cancel",
                             "Observed", "a-cancel")
UNDO_COVER = gkr.Retraction("undo-cover", "k", day(5), "UTC", "audit:cover",
                            "Observed", "cover")
BUDGET = 60


def query(valid, known, tz="UTC"):
    return gkr.Query("k", "contract", day(valid), day(known), gkr.Context(tz))


def store(rows):
    result = gkr.Store()
    for row in rows:
        result.append(row)
    return result


def check(store_, q, budget=BUDGET):
    mark = gkr_replay.pin(store_)
    vote = gkr_replay.bind(store_, mark, q, budget)
    return gkr_replay.replay(store_, mark, q, budget, vote)


class ContractTemporalBoundaryTests(unittest.TestCase):
    def test_order_temporal_cuts_correction_and_completeness(self):
        for renewal_first in (True, False):
            with self.subTest(renewal_first=renewal_first):
                same_day = (RENEW, CANCEL) if renewal_first else (CANCEL, RENEW)
                original = (RULE, SIGN, FUTURE, *same_day, COVER, UNDO_CANCEL, UNDO_COVER)
                current = store(original)
                order = tuple(event_.rid for event_ in same_day)
                # Hand-derived: no implementation fold or comparison-to-itself
                # is used to produce expected values or origin order.
                k3 = ("VALUE", "inactive", "", ("rule", "sign", *order, "cover"))
                if not renewal_first:
                    k3 = ("UNKNOWN", None, "cancel without active contract: a-cancel",
                          ("rule", "sign", *order, "cover"))
                cells = (
                    (2, 2, "CONDITIONAL", "active", "", ("rule", "sign")),
                    (3, 2, "CONDITIONAL", "inactive", "", ("rule", "sign")),
                    (2, 3, "VALUE", "active", "", ("rule", "sign", "cover")),
                    (3, 3, *k3),
                    (3, 4, "VALUE", "active", "",
                     ("rule", "undo-cancel", "sign", "z-renew", "cover")),
                    (4, 4, "CONDITIONAL", "active", "",
                     ("rule", "undo-cancel", "sign", "z-renew")),
                    (5, 4, "CONDITIONAL", "inactive", "",
                     ("rule", "undo-cancel", "sign", "z-renew")),
                    (3, 5, "CONDITIONAL", "active", "",
                     ("rule", "undo-cancel", "sign", "z-renew", "undo-cover")),
                )
                for valid, known, status, value, reason, deps in cells:
                    with self.subTest(valid=valid, known=known):
                        q = query(valid, known)
                        prefix = store(tuple(r for r in original if r.known_at <= day(known)))
                        mark = gkr_replay.pin(current)
                        ticket = gkr_replay.bind(current, mark, q, BUDGET)
                        result = gkr_replay.replay(current, mark, q, BUDGET, ticket)
                        self.assertEqual(result, check(prefix, q))
                        self.assertEqual(result.rule, ("rule", 1))
                        self.assertEqual(result.trust, "Unknown" if status == "UNKNOWN" else "Inferred")
                        origins = {r.rid: (r.evidence, r.status) for r in original}
                        self.assertEqual(ticket.inputs, tuple((rid, *origins[rid]) for rid in deps))
                        self.assertEqual((result.status, result.value, result.reason, result.deps),
                                         (status, value, reason, deps))
                        self.assertEqual(bool(result.assumptions), status == "CONDITIONAL")
                        self.assertNotIn("future", result.deps)
                self.assertEqual(tuple(current.log), original)

    def test_term_boundary_and_replay_binding_are_distinct(self):
        late = event("late-renew", 4, 4, "renew", 2)
        lapsed = check(store((RULE, SIGN, late)), query(4, 4))
        self.assertEqual((lapsed.status, lapsed.reason),
                         ("UNKNOWN", "renewal of a lapsed contract: late-renew"))
        raw = (RULE, SIGN, FUTURE, RENEW, CANCEL, COVER)
        s = store(raw)
        q3, q4 = query(3, 3), query(3, 4)
        old = gkr_replay.pin(s)
        receipt = gkr_replay.bind(s, old, q3, BUDGET)
        self.assertIsNotNone(gkr_replay.replay(s, old, q3, BUDGET, receipt))
        self.assertIsNone(gkr_replay.replay(s, old, q4, BUDGET, receipt))
        self.assertIsNone(gkr_replay.replay(s, old, query(2, 3), BUDGET, receipt))
        s.append(UNDO_CANCEL)
        self.assertIsNone(gkr_replay.replay(s, old, q3, BUDGET, receipt))
        self.assertEqual(check(s, q3).value, "inactive")
        self.assertEqual(check(s, q4).value, "active")
        exhausted = check(s, q4, 0)
        self.assertEqual((exhausted.status, exhausted.reason), ("UNKNOWN", "budget exhausted"))
        zoned = check(s, query(3, 4, "UTC+01:00"))
        self.assertEqual(zoned.status, "UNKNOWN")
        self.assertIn("no conversion is defined", zoned.reason)

    def test_equal_result_does_not_reuse_old_origin_or_allow_substitution(self):
        s = store((RULE, SIGN, FUTURE, RENEW, COVER))
        q3, q4 = query(3, 3), query(3, 4)
        old_mark = gkr_replay.pin(s)
        old = gkr_replay.bind(s, old_mark, q3, BUDGET)
        before = gkr_replay.replay(s, old_mark, q3, BUDGET, old)
        self.assertEqual(before, gkr_replay.replay(s, old_mark, q3, BUDGET, old))
        self.assertEqual(old.inputs, (
            ("rule", "spec", "Verified"), ("sign", "src:sign", "Observed"),
            ("z-renew", "src:z-renew", "Observed"), ("cover", "src:cover", "Observed"),
        ))
        s.append(gkr.Retraction("undo-renew", "k", day(4), "UTC", "audit:renew",
                                "Observed", "z-renew"))
        s.append(event("new-renew", 4, 3, "renew", 2))
        mark = gkr_replay.pin(s)
        ticket = gkr_replay.bind(s, mark, q4, BUDGET)
        after = gkr_replay.replay(s, mark, q4, BUDGET, ticket)
        for result in (before, after):
            self.assertEqual((result.status, result.value, result.trust, result.rule),
                             ("VALUE", "active", "Inferred", ("rule", 1)))
        self.assertEqual(before.deps, ("rule", "sign", "z-renew", "cover"))
        self.assertEqual(after.deps, ("rule", "undo-renew", "sign", "new-renew", "cover"))
        self.assertEqual(ticket.inputs, (
            ("rule", "spec", "Verified"), ("undo-renew", "audit:renew", "Observed"),
            ("sign", "src:sign", "Observed"), ("new-renew", "src:new-renew", "Observed"),
            ("cover", "src:cover", "Observed"),
        ))
        self.assertEqual(check(s, q3), before)
        self.assertIsNone(gkr_replay.replay(s, old_mark, q3, BUDGET, old))
        transplanted = replace(old, snapshot=mark, query=q4)
        self.assertIsNone(gkr_replay.replay(s, mark, q4, BUDGET, transplanted))

        rid, evidence, status = ticket.inputs[3]
        for fake in (("z-renew", evidence, status), (rid, "src:z-renew", status),
                     (rid, evidence, "Reported")):
            changed = replace(ticket, inputs=(*ticket.inputs[:3], fake, ticket.inputs[4]))
            self.assertIsNone(gkr_replay.replay(s, mark, q4, BUDGET, changed))
        for changed_result in (replace(after, trust="Verified"), replace(after, rule=("rule", 2))):
            changed = replace(ticket, result=changed_result)
            self.assertIsNone(gkr_replay.replay(s, mark, q4, BUDGET, changed))
        self.assertEqual(gkr_replay.replay(s, mark, q4, BUDGET, ticket), after)
