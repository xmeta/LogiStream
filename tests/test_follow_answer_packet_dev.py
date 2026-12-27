"""Pure mock authority/reader tests; no SQLite/files/network/model invocation."""
from dataclasses import replace
from hashlib import sha256
from itertools import product
from unittest import TestCase

from logistream.core.ledger import parse
from logistream.core.snapshot_txn import Outcome
from reproduction.snapshot_follow_view_dev import FollowAnswer, ReadView
from reproduction.follow_answer_packet_dev import (
    FollowAnswerPacket, AsOfPacket, Abstention, Offer,
    VERIFIED_TEMPLATE, ABSENT_TEMPLATE,
)

T0, T1 = "0" * 64, "1" * 64
S0, S1 = "2" * 64, "3" * 64
QSHA = sha256(b"synthetic raw question").hexdigest()
TEXTS = ("ancestor(a,b)", "ancestor(a,c)", "ancestor(c,a)")
SUBJECT, SCOPE = "public", "fixture/store"


class Authority:
    def __init__(self):
        self.tip = T0
        self.calls = 0
        self.fail = False

    def __call__(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("private authority diagnostic")
        return self.tip


class Reader:
    """Uses actual native value classes, not a claim of native DB execution."""
    def __init__(self):
        self.calls = []
        self.last = ()
        self.transform = lambda rows: rows
        self.fail = False
        self.epoch, self.snapshot, self.policy_seq = 1, S0, 0

    def __call__(self, texts, *, tip, principal):
        self.calls.append((texts, tip, principal))
        if self.fail:
            raise RuntimeError("private reader diagnostic")
        rows = []
        for i, text in enumerate(texts):
            q = parse(text, "ancestor")
            v = ReadView(tip, self.epoch, self.snapshot, self.policy_seq, q, principal)
            # Keep the normal synthetic cut large enough for every support.
            cut = max(4, len(texts))
            status, detail = (("NOT_IN_SNAPSHOT", "absent at watermark %d" % cut)
                              if i == 1 else ("VERIFIED", str(i + 1)))
            rows.append(FollowAnswer(Outcome(status, detail, self.snapshot), v))
        self.last = self.transform(tuple(rows))
        return self.last


def changed_at(rows, index, value):
    return rows[:index] + (value,) + rows[index+1:]


def setup():
    authority, reader = Authority(), Reader()
    return authority, reader, FollowAnswerPacket(authority, reader)


def offer(g, texts=TEXTS, **kw):
    return g.begin(kw.get("sha", QSHA), texts, subject=kw.get("subject", SUBJECT),
                   scope=kw.get("scope", SCOPE))


def accept(g, ticket, selected=None, texts=TEXTS, **kw):
    if selected is None:
        selected = ticket.candidate_ids[:1]
    return g.accept(kw.get("token", ticket.token), selected, kw.get("sha", QSHA),
                    texts, subject=kw.get("subject", SUBJECT), scope=kw.get("scope", SCOPE))


class AnswerPacketTests(TestCase):
    def test_as_of_selected_projection(self):
        a, r, g = setup()
        t = offer(g)
        self.assertIs(type(t), Offer)
        self.assertTrue(all(type(x) is str for x in t.candidate_ids))
        self.assertEqual(len(t.candidate_ids), 3)
        p = accept(g, t, t.candidate_ids[:2])
        self.assertIs(type(p), AsOfPacket)
        self.assertEqual((p.status, p.question_sha, p.tip, p.snapshot, p.epoch, p.policy_seq),
                         ("AS_OF", QSHA, T0, S0, 1, 0))
        self.assertEqual(tuple((x.query, x.result, x.template, x.support_ids) for x in p.rows),
                         ((("ancestor","a","b"), "VERIFIED", VERIFIED_TEMPLATE, (1,)),
                          (("ancestor","a","c"), "NOT_IN_SNAPSHOT", ABSENT_TEMPLATE, ())))
        self.assertEqual(a.calls, 2)
        self.assertEqual(r.calls, [(TEXTS, T0, SUBJECT)] * 2)
        # No candidate ID, native proof, raw text, unselected row or detail exported.
        self.assertEqual(set(vars(p)), {"question_sha","tip","epoch","snapshot","policy_seq","rows","status"})
        self.assertTrue(all(set(vars(x)) == {"query","result","template","support_ids"} for x in p.rows))
        a.tip = T1  # A later change cannot make this a current-at-delivery promise.
        self.assertEqual(p.tip, T0)
        self.assertIs(type(accept(g, t)), Abstention)
        self.assertEqual(len(r.calls), 2)

    def test_same_result_changed_authority_stamp_or_support(self):
        mutations = (
            lambda a,r: setattr(a, "tip", T1),           # corrected/re-admitted raw tip
            lambda a,r: setattr(r, "snapshot", S1),      # new publication
            lambda a,r: setattr(r, "epoch", 2),          # rollback/publication ABA
            lambda a,r: setattr(r, "policy_seq", 2),     # ACL remove/re-add ABA
            lambda a,r: setattr(r,"transform", lambda rows:
                changed_at(rows, 2, replace(rows[2], outcome=replace(rows[2].outcome, detail="2")))),
            lambda a,r: setattr(r,"transform", lambda rows:
                changed_at(rows, 1, replace(rows[1], outcome=replace(rows[1].outcome,
                                                                    detail="absent at watermark 5")))),
        )
        for change in mutations:
            with self.subTest(change=change):
                a,r,g = setup()
                t = offer(g)
                change(a,r)
                self.assertEqual(accept(g,t), Abstention())
                self.assertEqual(a.calls, 2)
                self.assertEqual(len(r.calls), 2)
                self.assertEqual(r.calls[1][0], TEXTS)  # unselected rows checked
                self.assertEqual(accept(g,t), Abstention())
                self.assertEqual(len(r.calls), 2)

    def test_unknown_reorder_mixed_or_forged_callback(self):
        transforms = (
            lambda rows: changed_at(rows, 2, FollowAnswer(Outcome("UNKNOWN","ACL/withdrawn"))),
            lambda rows: changed_at(rows, 2, FollowAnswer(Outcome("UNKNOWN","lag/corrupt"))),
            lambda rows: (rows[1], rows[0], rows[2]),
            lambda rows: (rows[0], rows[0], rows[2]),
            lambda rows: rows[:-1],
            lambda rows: list(rows),
            lambda rows: changed_at(rows, 2, replace(rows[2], view=replace(rows[2].view, principal="other"))),
            lambda rows: changed_at(rows, 2, replace(rows[2], view=replace(rows[2].view, epoch=2))),
            lambda rows: changed_at(rows, 2, replace(rows[2], outcome=replace(rows[2].outcome, snapshot=S1))),
            lambda rows: changed_at(rows, 2, replace(rows[2], outcome=replace(rows[2].outcome, detail="3,3"))),
            lambda rows: changed_at(rows, 2, replace(rows[2], outcome=replace(rows[2].outcome, detail="129"))),
            lambda rows: changed_at(rows, 2, replace(rows[2], outcome=replace(rows[2].outcome, detail="03"))),
            lambda rows: changed_at(rows, 2, replace(rows[2], outcome=replace(rows[2].outcome, detail="3,2"))),
            lambda rows: changed_at(rows, 2, replace(rows[2], view=replace(rows[2].view, policy_seq=True))),
            lambda rows: changed_at(rows, 2, object()),
        )
        for transform in transforms:
            with self.subTest(transform=transform):
                a,r,g=setup()
                t=offer(g)
                r.transform=transform
                self.assertEqual(accept(g,t), Abstention())
                self.assertEqual((a.calls,len(r.calls)),(2,2))
                self.assertEqual(accept(g,t),Abstention())
                self.assertEqual(len(r.calls),2)

    def test_independent_tip_rejects_old_view_even_if_other_fields_equal(self):
        a,r,g=setup()
        t=offer(g)
        old=r.last
        a.tip=T1
        r.transform=lambda rows: old
        self.assertEqual(accept(g,t),Abstention())
        self.assertEqual(r.calls[-1],(TEXTS,T1,SUBJECT))

    def test_binding_and_invalid_ticket_consume_without_read(self):
        variants = (
            {"subject":"other"}, {"scope":"other/store"}, {"sha":"f"*64},
            {"texts":TEXTS[::-1]}, {"texts":(TEXTS[0],)*3}, {"token":object()},
        )
        for kw in variants:
            with self.subTest(kw=kw):
                a,r,g=setup()
                t=offer(g)
                args=dict(kw)
                texts=args.pop("texts",TEXTS)
                self.assertEqual(accept(g,t,texts=texts,**args),Abstention())
                self.assertEqual(accept(g,t),Abstention())
                self.assertEqual((a.calls,len(r.calls)),(1,1))

    def test_model_only_exact_ordered_unique_candidate_ids(self):
        class Evil(str):
            def __eq__(self, other):
                raise AssertionError("untrusted comparison")
        variants = (
            lambda ids: (), lambda ids: [ids[0]], lambda ids: ids[0],
            lambda ids: (ids[0],ids[0]), lambda ids: (ids[2],ids[1]),
            lambda ids: ("invented",), lambda ids: (True,),
            lambda ids: ({"text":"arbitrary proof or instruction"},),
            lambda ids: (Evil(ids[0]),),
        )
        for proposal in variants:
            with self.subTest(proposal=proposal):
                a,r,g=setup()
                t=offer(g)
                self.assertEqual(accept(g,t,proposal(t.candidate_ids)),Abstention())
                self.assertEqual(accept(g,t),Abstention())
                self.assertEqual((a.calls,len(r.calls)),(1,1))

    def test_superseded_binding_old_candidate_and_cross_gate_ticket(self):
        a,r,g=setup()
        old=offer(g)
        new=offer(g)
        self.assertTrue(set(old.candidate_ids).isdisjoint(new.candidate_ids))
        self.assertEqual(accept(g,new,old.candidate_ids),Abstention())
        self.assertEqual(accept(g,new),Abstention())
        self.assertEqual((a.calls,len(r.calls)),(2,2))
        new=offer(g)
        a2,r2,g2=setup()
        other=offer(g2)
        self.assertEqual(accept(g,new,token=other.token),Abstention())
        self.assertEqual(accept(g,new),Abstention())
        self.assertEqual((a.calls,len(r.calls)),(3,3))
        self.assertEqual(accept(g2,other).status,"AS_OF")
        self.assertEqual((a2.calls,len(r2.calls)),(2,2))

    def test_full_64_all_rows_and_unselected_failure(self):
        texts=tuple("ancestor(%s,%s)" % pair for pair in product("abcdefgh",repeat=2))
        a,r,g=setup()
        t=offer(g,texts)
        self.assertEqual(len(t.candidate_ids),64)
        p=accept(g,t,(t.candidate_ids[0],t.candidate_ids[63]),texts)
        self.assertEqual(tuple(x.support_ids for x in p.rows),((1,),(64,)))
        self.assertEqual(r.calls,[(texts,T0,SUBJECT)]*2)
        t=offer(g,texts)
        r.transform=lambda rows: changed_at(rows,31,FollowAnswer(Outcome("UNKNOWN","withdrawn")))
        self.assertEqual(accept(g,t,(t.candidate_ids[0],),texts),Abstention())
        self.assertEqual(r.calls,[(texts,T0,SUBJECT)]*4)

    def test_invalid_begin_is_no_read_and_invalidates_prior(self):
        invalid = ((), (TEXTS[0],)*65, (TEXTS[0],TEXTS[0]),
                   (TEXTS[0],"parent(a,b)"), ("ancestor(a,z)",),
                   ("ancestor(a, b)",), [TEXTS[0]], (object(),))
        for texts in invalid:
            with self.subTest(texts=texts):
                a,r,g=setup()
                self.assertIsNone(offer(g,texts))
                self.assertEqual((a.calls,len(r.calls)),(0,0))
        a,r,g=setup()
        t=offer(g)
        self.assertIsNone(offer(g,sha="bad"))
        self.assertEqual(accept(g,t),Abstention())
        self.assertEqual((a.calls,len(r.calls)),(1,1))

    def test_faults_do_not_export_or_keep_receipt(self):
        a,r,g=setup()
        a.fail=True
        self.assertIsNone(offer(g))
        self.assertEqual((a.calls,len(r.calls)),(1,0))
        a.fail=False
        t=offer(g)
        a.fail=True
        self.assertEqual(accept(g,t),Abstention())
        self.assertEqual(accept(g,t),Abstention())
        self.assertEqual((a.calls,len(r.calls)),(3,1))
        a.fail=False
        t=offer(g)
        r.fail=True
        self.assertEqual(accept(g,t),Abstention())
        self.assertEqual(accept(g,t),Abstention())
        self.assertEqual((a.calls,len(r.calls)),(5,3))

    def test_failed_first_batch_and_mutable_native_objects(self):
        a,r,g=setup()
        r.transform=lambda rows: changed_at(rows,2,FollowAnswer(Outcome("UNKNOWN","corrupt")))
        self.assertIsNone(offer(g))
        self.assertEqual((a.calls,len(r.calls)),(1,1))
        r.transform=lambda rows: rows
        t=offer(g)
        for old in r.last:
            object.__setattr__(old.view,"epoch",2)
        r.epoch=2
        # The saved scalar stamp, unlike caller-mutable dataclass objects, is still epoch1.
        self.assertEqual(accept(g,t),Abstention())
        self.assertEqual((a.calls,len(r.calls)),(3,3))

    def test_cross_row_cut_conflict_rejects_begin_and_accept(self):
        # Same native class and common stamp; only cut/support is inconsistent.
        # The two offending rows can be unselected by the proposed output.
        def absent(row, cut):
            return replace(row, outcome=Outcome("NOT_IN_SNAPSHOT",
                                                "absent at watermark %d" % cut,
                                                row.view.snapshot))

        def verified(row, support):
            return replace(row, outcome=Outcome("VERIFIED", str(support), row.view.snapshot))

        variants = (
            lambda rows: changed_at(rows, 2, absent(rows[2], 5)),       # cut 4 and 5
            lambda rows: changed_at(rows, 2, verified(rows[2], 5)),    # support 5, cut 4
            lambda rows: changed_at(rows, 1, absent(rows[1], 0)),       # cut 0, support 1
        )
        for transform in variants:
            with self.subTest(transform=transform, stage="begin"):
                a,r,g=setup()
                r.transform=transform
                self.assertIsNone(offer(g))
                self.assertEqual((a.calls,len(r.calls)),(1,1))
                self.assertEqual(r.calls[0][0],TEXTS)
            with self.subTest(transform=transform, stage="accept"):
                a,r,g=setup()
                t=offer(g)
                r.transform=transform
                # The valid offer picked row 0; all requested rows must be read.
                self.assertEqual(accept(g,t,t.candidate_ids[:1]),Abstention())
                self.assertEqual(accept(g,t),Abstention())
                self.assertEqual((a.calls,len(r.calls)),(2,2))
                self.assertEqual(r.calls,[(TEXTS,T0,SUBJECT)]*2)
            with self.subTest(transform=transform, stage="supersede"):
                a,r,g=setup()
                t=offer(g)
                r.transform=transform
                self.assertIsNone(offer(g))
                self.assertEqual(accept(g,t),Abstention())
                self.assertEqual((a.calls,len(r.calls)),(2,2))

    def test_cross_row_cut_consistent_controls(self):
        def absent(row, cut):
            return replace(row, outcome=Outcome("NOT_IN_SNAPSHOT",
                                                "absent at watermark %d" % cut,
                                                row.view.snapshot))

        def verified(row, support):
            return replace(row, outcome=Outcome("VERIFIED", str(support), row.view.snapshot))

        controls = (
            # Explicit known cut 4, boundary support 4 and lower support 1.
            (lambda rows: changed_at(rows,2,verified(rows[2],4)),
             ((1,),(),(4,))),
            # Multiple absence rows can share the same positive cut.
            (lambda rows: changed_at(rows,2,absent(rows[2],4)),
             ((1,),(),())),
            # No absence rows: unknown watermark, do not synthesize a bound.
            (lambda rows: tuple(verified(row,128) for row in rows),
             ((128,),(128,),(128,))),
            # Empty cut with no positive support is consistent.
            (lambda rows: tuple(absent(row,0) for row in rows),
             ((),(),())),
        )
        for transform, expected in controls:
            with self.subTest(expected=expected):
                a,r,g=setup()
                r.transform=transform
                t=offer(g)
                self.assertIs(type(t),Offer)
                p=accept(g,t,t.candidate_ids)
                self.assertIs(type(p),AsOfPacket)
                self.assertEqual(tuple(row.support_ids for row in p.rows),expected)
                self.assertEqual((a.calls,len(r.calls)),(2,2))
                self.assertEqual(r.calls,[(TEXTS,T0,SUBJECT)]*2)
                self.assertEqual(accept(g,t),Abstention())
                self.assertEqual((a.calls,len(r.calls)),(2,2))
