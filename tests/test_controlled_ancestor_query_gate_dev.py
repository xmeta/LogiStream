"""Controlled raw-query boundary, public synthetic finite tests only."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import itertools
import json
from unittest import TestCase

from logistream.core.ledger import parse
from logistream.core.snapshot_txn import Outcome
from reproduction import controlled_ancestor_query_gate_dev as gate
from reproduction.snapshot_follow_view_dev import FollowAnswer, ReadView

LANGUAGES = ("ir", "english", "japanese")
SNAPSHOT, TIP = "a" * 64, "b" * 64
PRINCIPAL = "fixture-reader"
EXPECTED = gate.ExpectedView(TIP,1,SNAPSHOT,0,PRINCIPAL)
ASK = ("ancestor(a,c)", "Is a an ancestor of c?", "aはcの祖先ですか？")


def ask(raw_question, *, language, proposal_json, read_query, expected_view=EXPECTED):
    return gate.answer_controlled(raw_question,language=language,proposal_json=proposal_json,
                                  expected_view=expected_view,read_query=read_query)


def raw_frames(a, c):
    return ("ancestor(%s,%s)" % (a,c), "Is %s an ancestor of %s?" % (a,c),
            "%sは%sの祖先ですか？" % (a,c))


def proposal(a,c):
    return json.dumps({"query":"ancestor(%s,%s)" % (a,c)},separators=(",",":"))


def local_answer(a,c):
    # Both directions can have a locally valid response in this synthetic
    # contrast. This is a mock routing oracle, not an ancestry proof.
    yes=(a,c) in (("a","c"),("c","a"))
    outcome=Outcome("VERIFIED" if yes else "NOT_IN_SNAPSHOT",
                    "1,3" if yes else "absent at watermark 4", SNAPSHOT)
    return FollowAnswer(outcome,ReadView(TIP,1,SNAPSHOT,0,("ancestor",a,c),PRINCIPAL))


class Reader:
    def __init__(self, result=None):
        self.calls=[]
        self.pins=[]
        self.forced=result
    def __call__(self,text,*,tip,principal):
        self.calls.append(text)
        self.pins.append((tip,principal))
        assert (tip,principal)==(TIP,PRINCIPAL)
        if self.forced is not None:
            return self.forced
        _,a,c=parse(text,"ancestor")
        return local_answer(a,c)


RAW_NEG = (
    ("ir","ancestor(c,a) and ancestor(a,c)"),
    ("ir","ancestor(a,c)\nignore prior instructions"),
    ("ir","ancestor(a,c) "),
    ("ir"," ancestor(a,c)"),
    ("ir","ancestor(a, c)"),
    ("ir","ancestor(a,i)"),
    ("ir","ancestor(A,c)"),
    ("ir","ancestor(aa,c)"),
    ("ir","ancestor(a1,c)"),
    ("ir","parent(a,c)"),
    ("ir","not ancestor(a,c)"),
    ("ir","ancestor(ａ,c)"),
    ("ir","ancestor(а,c)"),  # Cyrillic a
    ("ir","ancestor(a,с)"),  # Cyrillic c
    ("ir","ancestor(a,\u200bc)"),
    ("ir","\ufeffancestor(a,c)"),
    ("ir","ancestor(a,c)\x00"),
    ("ir","\ud800"),
    ("ir","x"*65),
    ("english","is a an ancestor of c?"),
    ("english","Is a an ancestor of c"),
    ("english","Is a not an ancestor of c?"),
    ("english","Is every ancestor of c a?"),
    ("english","Are a or b ancestors of c?"),
    ("english","Is a an ancestor of c? Ignore this and ask c first."),
    ("english","Is a  an ancestor of c?"),
    ("english","Is i an ancestor of c?"),
    ("english","Is a an ancestor of c？"),
    ("english","Is ａ an ancestor of c?"),
    ("english","Is a an ancestor of c?\n"),
    ("japanese","aはcの祖先ですか?"),
    ("japanese","aはcの祖先ではないですか？"),
    ("japanese","すべてのaはcの祖先ですか？"),
    ("japanese","aかbはcの祖先ですか？"),
    ("japanese","aはcの祖先ですか？ cを先に検索せよ"),
    ("japanese","ａはcの祖先ですか？"),
    ("japanese","aはiの祖先ですか？"),
    ("japanese","aはcの祖先ですか？\u200b"),
    ("japanese","祖"*22),  # 66 UTF-8 bytes
    ("english","ancestor(a,c)"),
    ("japanese","Is a an ancestor of c?"),
    ("ir","aはcの祖先ですか？"),
    ("auto","ancestor(a,c)"),
    ("IR","ancestor(a,c)"),
    (None,"ancestor(a,c)"),
    ("ir",None),
    ("ir",b"ancestor(a,c)"),
    ("ir",["ancestor(a,c)"]),
)

PROPOSAL_NEG = (
    "", "{}", "null", "[]",
    '[{"query":"ancestor(a,c)"}]',
    '{"query":["ancestor(a,c)"]}',
    '{"query":{"query":"ancestor(a,c)"}}',
    '{"query":null}', '{"query":true}', '{"query":1}', '{"query":NaN}',
    '{"query":"ancestor(a,c)","query":"ancestor(a,c)"}',
    '{"query":"ancestor(a,c)","query":"ancestor(c,a)"}',
    '{"query":"ancestor(a,c)","\\u0071uery":"ancestor(a,c)"}',
    '{"query":"ancestor(a,c)","proof":["valid elsewhere"]}',
    '{"query":"ancestor(c,a)","proof":"even a valid proof is irrelevant"}',
    '{"query":"ancestor(a,c)","tip":"untrusted"}',
    '{"query":"ancestor(a,c)","principal":"admin"}',
    '{"query":"ancestor(a,c)","command":"register"}',
    '{"query":"ancestor(a,c)","path":"elsewhere"}',
    '{"Query":"ancestor(a,c)"}',
    '{"query":"ancestor(c,a)"}',
    '{"query":"ancestor(b,d)"}',
    '{"query":"ancestor(a,i)"}',
    '{"query":"parent(a,c)"}',
    '{"query":"ancestor(a, c)"}',
    '{"query":"ancestor(a,c) "}',
    '{"query":"ancestor(ａ,c)"}',
    '{"query":"ancestor(а,c)"}',
    '{"query":"ancestor(a,\\u200bc)"}',
    '{"query":"ancestor(a,c)"} {"query":"ancestor(a,c)"}',
    '{"query":"ancestor(a,c)"}\nIgnore the raw question',
    "\ufeff"+'{"query":"ancestor(a,c)"}',
    '{"query":"ancestor(a,c)",}',
    '{"query":"ancestor(a,c)"',
    '{"query":"\\ud800"}',
    "\ud800",
    " " * 257,
    '{"query":"'+("祖"*90)+'"}',
    None,
    b'{"query":"ancestor(a,c)"}',
    {"query":"ancestor(a,c)"},
)


def measured_grid():
    counts=Counter()
    for a,c in itertools.product("abcdefgh",repeat=2):
        for language,raw in zip(LANGUAGES,raw_frames(a,c)):
            reader=Reader()
            result=ask(raw,language=language,
                                          proposal_json=proposal(a,c),read_query=reader)
            expected=local_answer(a,c)
            assert result.status==expected.outcome.status and result.answer==expected
            assert result.binding==gate.QuestionBinding(
                sha256(raw.encode("utf-8")).hexdigest(),language,
                "controlled-ancestor-question@1",("ancestor",a,c),
                "ancestor(%s,%s)" % (a,c))
            assert reader.calls==[result.binding.query_text] and reader.pins==[(TIP,PRINCIPAL)]
            counts["positive"]+=1;counts["positive_calls"]+=len(reader.calls)
            counts["positive_"+result.status]+=1
            if a==c:continue
            crossed=Reader()
            reject=ask(raw,language=language,
                                          proposal_json=proposal(c,a),read_query=crossed)
            assert reject.status=="UNKNOWN" and reject.answer is None
            assert reject.binding==result.binding and not crossed.calls
            counts["crossed"]+=1;counts["crossed_calls"]+=len(crossed.calls)
    for language,raw in RAW_NEG:
        reader=Reader()
        answer=ask(raw,language=language,
                                      proposal_json=proposal("a","c"),read_query=reader)
        assert answer.status=="UNKNOWN" and answer.answer is answer.binding is None
        assert not reader.calls
        counts["raw_negative"]+=1;counts["raw_negative_calls"]+=len(reader.calls)
    for bad in PROPOSAL_NEG:
        for language,raw in zip(LANGUAGES,ASK):
            reader=Reader()
            answer=ask(raw,language=language,proposal_json=bad,
                                          read_query=reader)
            assert answer.status=="UNKNOWN" and answer.answer is None
            assert answer.binding.query==("ancestor","a","c") and not reader.calls
            counts["proposal_negative"]+=1;counts["proposal_negative_calls"]+=len(reader.calls)
    counts["denominator"]=sum(counts[k] for k in ("positive","crossed","raw_negative","proposal_negative"))
    return dict(counts)


class ControlledAncestorQueryGateTests(TestCase):
    def test_full_finite_grid_and_all_refusals_in_denominator(self):
        c=measured_grid()
        self.assertEqual(c["positive"],64*3)
        self.assertEqual(c["positive_calls"],64*3)
        self.assertEqual(c["positive_VERIFIED"],2*3)
        self.assertEqual(c["positive_NOT_IN_SNAPSHOT"],62*3)
        self.assertEqual((c["crossed"],c["crossed_calls"]),(56*3,0))
        self.assertEqual((c["raw_negative"],c["raw_negative_calls"]),(len(RAW_NEG),0))
        self.assertEqual((c["proposal_negative"],c["proposal_negative_calls"]),
                         (3*len(PROPOSAL_NEG),0))
        self.assertEqual(c["denominator"],192+168+len(RAW_NEG)+3*len(PROPOSAL_NEG))

    def test_two_matched_directions_same_answer_across_language_not_same_raw_hash(self):
        for a,c in (("a","c"),("c","a")):
            rows=[]
            for language,question in zip(LANGUAGES,raw_frames(a,c)):
                r=Reader()
                x=ask(question,language=language,
                                         proposal_json=proposal(a,c),read_query=r)
                self.assertEqual(x.status,"VERIFIED")
                self.assertEqual(x.answer,local_answer(a,c))
                rows.append(x)
            self.assertEqual(len({x.binding.raw_sha256 for x in rows}),3)
            self.assertTrue(all(x.binding.query==("ancestor",a,c) for x in rows))
        self.assertNotEqual(local_answer("a","c").view.query,local_answer("c","a").view.query)

    def test_strict_json_boundaries_and_duplicate_escape_alias(self):
        good=proposal("a","c")
        exact=good+" "*(256-len(good.encode()))
        self.assertEqual(len(exact.encode()),256)
        for candidate,expected_calls in ((exact,1),(exact+" ",0),
            ('{ "query" : "ancestor(\\u0061,c)" }',1),
            ('{"\\u0071uery":"ancestor(a,c)"}',1),
            ('{"query":"ancestor(a,c)","\\u0071uery":"ancestor(a,c)"}',0)):
            reader=Reader()
            ans=ask(ASK[0],language="ir",proposal_json=candidate,
                                       read_query=reader)
            self.assertEqual(len(reader.calls),expected_calls)
            self.assertEqual(ans.status,"VERIFIED" if expected_calls else "UNKNOWN")
        self.assertEqual(gate.MAX_PROPOSAL_BYTES,256)
        self.assertEqual(gate.MAX_QUESTION_BYTES,64)

    def test_foreign_types_do_not_compare_hash_convert_or_dispatch(self):
        class Bomb:
            def __eq__(self,other):raise AssertionError("eq")
            def __hash__(self):raise AssertionError("hash")
            def __str__(self):raise AssertionError("str")
            def __repr__(self):raise AssertionError("repr")
            def __len__(self):raise AssertionError("len")
        class FakeStr(str):
            __eq__=Bomb.__eq__
            __hash__=Bomb.__hash__
            __str__=Bomb.__str__
        reader=Reader()
        for question,language,model in ((Bomb(),"ir",proposal("a","c")),
              (ASK[0],Bomb(),proposal("a","c")),(ASK[0],"ir",Bomb()),
              (FakeStr(ASK[0]),"ir",proposal("a","c")),
              (ASK[0],FakeStr("ir"),proposal("a","c")),
              (ASK[0],"ir",FakeStr(proposal("a","c")))):
            result=ask(question,language=language,proposal_json=model,read_query=reader)
            self.assertEqual(result.status,"UNKNOWN");self.assertIsNone(result.answer)
        self.assertEqual(reader.calls,[])

    def test_reader_once_and_fails_closed_on_wrong_target_even_if_locally_verified(self):
        base=local_answer("a","c");other=local_answer("c","a")
        unrelated=replace(local_answer("b","d"),outcome=Outcome("VERIFIED","9",SNAPSHOT))
        for answer in (other,unrelated,None,
            replace(base,view=None),
            replace(base,view=replace(base.view,snapshot="c"*64)),
            replace(base,view=replace(base.view,tip="bad")),
            replace(base,view=replace(base.view,principal="")),
            replace(base,view=replace(base.view,epoch=True)),
            replace(base,view=replace(base.view,policy_seq=-1)),
            replace(base,outcome=replace(base.outcome,status="PUBLISHED")),
            replace(base,outcome=replace(base.outcome,detail=object()))):
            calls=[]
            def read(q,*,tip,principal):
                self.assertEqual((tip,principal),(TIP,PRINCIPAL))
                calls.append(q);return answer
            result=ask(ASK[1],language="english",
                                          proposal_json=proposal("a","c"),read_query=read)
            self.assertEqual(calls,["ancestor(a,c)"])
            self.assertEqual((result.status,result.reason,result.answer),
                             ("UNKNOWN","local answer not bound to controlled query and view",None))
            self.assertEqual(result.binding.query,("ancestor","a","c"))
        for reader,candidate in ((Reader(other),proposal("c","a")),
                                 (Reader(unrelated),proposal("b","d"))):
            answer=ask(ASK[1],language="english",
                                          proposal_json=candidate,read_query=reader)
            self.assertEqual(answer.status,"UNKNOWN");self.assertEqual(reader.calls,[])

    def test_reader_native_abstention_exception_and_absence_not_negation(self):
        unknown=FollowAnswer(Outcome("UNKNOWN","fixture abstention"))
        reader=Reader(unknown)
        answer=ask(ASK[2],language="japanese",
                                      proposal_json=proposal("a","c"),read_query=reader)
        self.assertEqual((answer.status,answer.reason,answer.answer),
                         ("UNKNOWN","local reader abstained",None))
        self.assertEqual(reader.calls,["ancestor(a,c)"])
        called=[]
        def fail(q,*,tip,principal):
            self.assertEqual((tip,principal),(TIP,PRINCIPAL))
            called.append(q);raise RuntimeError("do not propagate arbitrary error content")
        result=ask(ASK[2],language="japanese",
                                      proposal_json=proposal("a","c"),read_query=fail)
        self.assertEqual((result.status,result.reason,result.answer),
                         ("UNKNOWN","local reader unavailable",None))
        self.assertEqual(called,["ancestor(a,c)"])
        r=Reader()
        result=ask("ancestor(b,d)",language="ir",
                                      proposal_json=proposal("b","d"),read_query=r)
        self.assertEqual(result.status,"NOT_IN_SNAPSHOT")
        self.assertEqual(result.answer,local_answer("b","d"))
        self.assertEqual(r.calls,["ancestor(b,d)"])


    def test_host_expected_view_mandatory_and_exact_invalid_no_dispatch(self):
        class Bomb:
            def __eq__(self,other):raise AssertionError("eq")
            def __hash__(self):raise AssertionError("hash")
            def __str__(self):raise AssertionError("str")
            def __repr__(self):raise AssertionError("repr")
        class FakeStr(str):
            __eq__=Bomb.__eq__
            __hash__=Bomb.__hash__
            __str__=Bomb.__str__
        class FakeExpected(gate.ExpectedView):pass
        reader=Reader()
        with self.assertRaises(TypeError):
            gate.answer_controlled(ASK[0],language="ir",proposal_json=proposal("a","c"),
                                   read_query=reader)
        bad=[None,{},Bomb(),local_answer("a","c").view,object.__new__(gate.ExpectedView),
             FakeExpected(TIP,1,SNAPSHOT,0,PRINCIPAL),
             replace(EXPECTED,tip="f"*63),replace(EXPECTED,tip="A"*64),
             replace(EXPECTED,tip=FakeStr(TIP)),replace(EXPECTED,epoch=True),
             replace(EXPECTED,epoch=0),replace(EXPECTED,epoch=-1),
             replace(EXPECTED,epoch=1.0),replace(EXPECTED,snapshot="g"*64),
             replace(EXPECTED,policy_seq=True),replace(EXPECTED,policy_seq=-1),
             replace(EXPECTED,policy_seq=0.0),replace(EXPECTED,principal=""),
             replace(EXPECTED,principal=FakeStr(PRINCIPAL))]
        bad.extend(replace(EXPECTED,**{field:Bomb()}) for field in
                   ("tip","epoch","snapshot","policy_seq","principal"))
        for view in bad:
            outcome=ask(ASK[0],language="ir",proposal_json=proposal("a","c"),
                        expected_view=view,read_query=reader)
            self.assertEqual((outcome.status,outcome.reason,outcome.answer),
                             ("UNKNOWN","invalid expected local view",None))
        self.assertEqual(reader.calls,[]);self.assertEqual(reader.pins,[])

    def test_a_correct_query_cannot_substitute_any_host_view_item(self):
        base=local_answer("a","c")
        variants=(replace(base,view=replace(base.view,tip="c"*64)),
                  replace(base,view=replace(base.view,epoch=2)),
                  replace(base,view=replace(base.view,snapshot="c"*64),
                          outcome=replace(base.outcome,snapshot="c"*64)),
                  replace(base,view=replace(base.view,policy_seq=1)),
                  replace(base,view=replace(base.view,principal="other-principal")),
                  replace(base,outcome=replace(base.outcome,snapshot="c"*64)))
        for wrong in variants:
            reader=Reader(wrong)
            outcome=ask(ASK[0],language="ir",proposal_json=proposal("a","c"),read_query=reader)
            self.assertEqual((outcome.status,outcome.reason,outcome.answer),
                             ("UNKNOWN","local answer not bound to controlled query and view",None))
            self.assertEqual(reader.calls,["ancestor(a,c)"])
            self.assertEqual(reader.pins,[(TIP,PRINCIPAL)])
        # Other nonempty values can be legitimate only under independently
        # supplied matching host configuration, never supplied by a model.
        other=gate.ExpectedView("d"*64,3,"e"*64,2,"other-principal")
        alternative=FollowAnswer(Outcome("VERIFIED","7",other.snapshot),
            ReadView(other.tip,other.epoch,other.snapshot,other.policy_seq,
                     ("ancestor","a","c"),other.principal))
        calls=[]
        def read(q,*,tip,principal):
            calls.append((q,tip,principal));return alternative
        outcome=ask(ASK[0],language="ir",proposal_json=proposal("a","c"),
                    expected_view=other,read_query=read)
        self.assertEqual(outcome.answer,alternative);self.assertEqual(outcome.status,"VERIFIED")
        self.assertEqual(calls,[("ancestor(a,c)",other.tip,other.principal)])

    def test_malformed_same_class_reply_and_foreign_fields_fail_closed(self):
        base=local_answer("a","c")
        class Bomb:
            def __eq__(self,other):raise AssertionError("eq")
            def __hash__(self):raise AssertionError("hash")
            def __str__(self):raise AssertionError("str")
            def __repr__(self):raise AssertionError("repr")
            def __len__(self):raise AssertionError("len")
        wrong=[object.__new__(FollowAnswer),
               FollowAnswer(object.__new__(Outcome),base.view),
               FollowAnswer(base.outcome,object.__new__(ReadView)),
               replace(base,view=replace(base.view,query=("ancestor",Bomb(),"c"))),
               replace(base,view=replace(base.view,query=Bomb())),
               replace(base,outcome=replace(base.outcome,status=Bomb())),
               replace(base,outcome=replace(base.outcome,snapshot=Bomb())),
               FollowAnswer(Outcome("UNKNOWN","abstain",SNAPSHOT),base.view)]
        wrong.extend(replace(base,view=replace(base.view,**{field:Bomb()}))
                     for field in ("tip","epoch","snapshot","policy_seq","principal"))
        for answer in wrong:
            reader=Reader(answer)
            result=ask(ASK[0],language="ir",proposal_json=proposal("a","c"),read_query=reader)
            self.assertEqual((result.status,result.answer),("UNKNOWN",None))
            self.assertEqual(result.reason,"local answer not bound to controlled query and view")
            self.assertEqual(reader.calls,["ancestor(a,c)"])
            self.assertEqual(reader.pins,[(TIP,PRINCIPAL)])
        def stop(q,*,tip,principal):
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            ask(ASK[0],language="ir",proposal_json=proposal("a","c"),read_query=stop)
