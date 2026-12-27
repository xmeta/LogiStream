"""C flow finite host fixtures; all callbacks are in-memory, no SQLite/model/I/O."""
from dataclasses import replace
from hashlib import sha256
from itertools import product
import json
from unittest import TestCase
from unittest.mock import patch

from logistream.core.snapshot_txn import Outcome
from reproduction.snapshot_follow_view_dev import FollowAnswer, ReadView
from reproduction.controlled_ancestor_query_gate_dev import ExpectedView
from reproduction.follow_answer_packet_dev import (
    Abstention, AsOfPacket, FollowAnswerPacket, Offer, SelectedRow,
)
from reproduction.controlled_answer_flow_dev import HostBinding, answer_flow


TIP, SNAP = "1"*64, "2"*64
NEXT_TIP, NEXT_SNAP = "3"*64, "4"*64
STORE, SCOPE, PRINCIPAL = "synthetic-store", "synthetic-scope", "public"
FIXED = ExpectedView(TIP, 1, SNAP, 0, PRINCIPAL)
Q = "ancestor(a,c)"
POSITIVE = {("a","b"):(1,), ("b","c"):(3,), ("a","c"):(1,3)}
FULL_TRACE=("A","T1","B1","M","T2","B2")
CASE_RECORDS=[]  # Author harness reads all actual/prespecified denominators.


def raw_for(language,x,y):
    return {"ir":f"ancestor({x},{y})",
            "english":f"Is {x} an ancestor of {y}?",
            "japanese":f"{x}は{y}の祖先ですか？"}[language]


def proposal(text):
    return json.dumps({"query":text})


def oracle(text):
    # This is a fixture truth table, not delegated to the untrusted proposer
    # or dependent on the gate's parser. Only canonical queries reach readers.
    assert type(text) is str and len(text)==13 and text.startswith("ancestor(")
    assert text[10]=="," and text[12]==")"
    x,y=text[9],text[11]
    assert x in "abcdefgh" and y in "abcdefgh"
    return ("ancestor",x,y)


def native_answer(stamp, text, *, detail=None, status=None, query=None):
    q=oracle(text);support=POSITIVE.get((q[1],q[2]),())
    if status is None:
        status="VERIFIED" if support else "NOT_IN_SNAPSHOT"
    if status=="UNKNOWN":
        return FollowAnswer(Outcome("UNKNOWN","fixture abstained",""),None)
    if detail is None:
        detail=",".join(map(str,support)) if status=="VERIFIED" else "absent at watermark 4"
    tip,epoch,snapshot,seq,principal=stamp
    return FollowAnswer(Outcome(status,detail,snapshot),
                        ReadView(tip,epoch,snapshot,seq,q if query is None else query,principal))


class Fixture:
    def __init__(self, *, stamp=None):
        self.stamp=list(stamp or (TIP,1,SNAP,0,PRINCIPAL))
        self.host=HostBinding(STORE,SCOPE,PRINCIPAL,FIXED)
        self.events=[];self.inputs=[];self.results=[];self.tip_count=0;self.batch_count=0
        self.before_tip={};self.overrides={};self.selector=None
        self.model_inputs=[];self.captured_ids=None

    def _bound(self, store, scope, principal):
        if (store,scope,principal)!=(STORE,SCOPE,self.host_principal):
            raise AssertionError("wrong fixed host arguments")

    @property
    def host_principal(self):
        # The fixture's independent fixed subject must not follow a mutation
        # of the caller-owned host object during execution.
        return PRINCIPAL

    def _event(self, name, store, scope, principal, tip=None, requested=None):
        self.events.append(name)
        self.inputs.append((name,store,scope,principal,tip,requested))
        self._bound(store,scope,principal)

    def _answer(self,text,tip,principal):
        if tip!=self.stamp[0]:
            return native_answer(self.stamp,text,status="UNKNOWN")
        # Actual view principal comes from the independent fixture state,
        # not blindly from caller configuration.
        return native_answer(self.stamp,text)

    def _override(self, stage, obj):
        f=self.overrides.get(stage)
        return f(obj) if f else obj

    def single(self,store,scope,text,*,tip,principal):
        self._event("A",store,scope,principal,tip,text)
        ans=self._override("A",self._answer(text,tip,principal))
        self.results.append(ans)
        return ans

    def authority(self,store,scope,*,principal):
        self.tip_count+=1;stage=f"T{self.tip_count}"
        self._event(stage,store,scope,principal)
        f=self.before_tip.get(self.tip_count)
        if f:f()
        return self._override(stage,self.stamp[0])

    def many(self,store,scope,texts,*,tip,principal):
        self.batch_count+=1;name=f"B{self.batch_count}"
        self._event(name,store,scope,principal,tip,texts)
        assert type(texts) is tuple and len(texts)==1
        answers=tuple(self._answer(text,tip,principal) for text in texts)
        actual=self._override(name,answers)
        self.results.append(actual)
        return actual

    def select(self,ids):
        self.events.append("M")
        assert type(ids) is tuple and len(ids)==1 and type(ids[0]) is str
        assert ids[0].startswith("c") and ids[0].endswith(".0")
        self.model_inputs.append(ids)
        self.captured_ids=ids
        return self.selector(ids) if self.selector else ids

    def run(self,raw=None,language="ir",proposed=None,host=None,**kwargs):
        # None intentional invalid raw/proposal is supplied through explicit
        # run_case below; normal call defaults are fixture canonical inputs.
        return answer_flow(Q if raw is None else raw,language=language,
            proposal_json=proposal(Q) if proposed is None else proposed,
            host=self.host if host is None else host,
            read_query=kwargs.get("read_query",self.single),
            trusted_tip=kwargs.get("trusted_tip",self.authority),
            read_many=kwargs.get("read_many",self.many),select_ids=kwargs.get("select_ids",self.select))

    def run_case(self,raw,language,proposed,host=None):
        return answer_flow(raw,language=language,proposal_json=proposed,
            host=self.host if host is None else host,read_query=self.single,
            trusted_tip=self.authority,read_many=self.many,select_ids=self.select)


def raised(_=None):
    raise RuntimeError("untrusted exception payload must not cross boundary")


def updated_answer(answer, field, value):
    if field=="snapshot":
        return FollowAnswer(replace(answer.outcome,snapshot=value),replace(answer.view,snapshot=value))
    if field in ("tip","epoch","policy_seq","principal","query"):
        return FollowAnswer(answer.outcome,replace(answer.view,**{field:value}))
    if field=="detail":return FollowAnswer(replace(answer.outcome,detail=value),answer.view)
    if field=="status":return FollowAnswer(replace(answer.outcome,status=value),answer.view)
    if field=="outcome_snapshot":return FollowAnswer(replace(answer.outcome,snapshot=value),answer.view)
    raise AssertionError("test field")


class ControlledAnswerFlowTests(TestCase):
    def check(self, tag, fixture, result, expected, events, *, raw=Q, text=Q,
              stamp=(TIP,1,SNAP,0,PRINCIPAL), status=None, support=None):
        self.assertEqual(tuple(fixture.events),events,tag)
        if expected=="UNKNOWN":
            self.assertIs(type(result),Abstention)
            self.assertEqual(result.status,"UNKNOWN")
            self.assertFalse(hasattr(result,"rows"))
            self.assertFalse(hasattr(result,"tip"))
        else:
            self.assertIs(type(result),AsOfPacket)
            self.assertEqual(result.status,"AS_OF")
            self.assertEqual(result.question_sha,sha256(raw.encode()).hexdigest())
            self.assertEqual((result.tip,result.epoch,result.snapshot,result.policy_seq),tuple(stamp[:4]))
            self.assertEqual(len(result.rows),1)
            self.assertIs(type(result.rows[0]),SelectedRow)
            q=oracle(text)
            support=POSITIVE.get((q[1],q[2]),()) if support is None else support
            status=("VERIFIED" if support else "NOT_IN_SNAPSHOT") if status is None else status
            row=result.rows[0]
            self.assertEqual((row.query,row.result,row.support_ids),(q,status,support))
            self.assertEqual(row.template, "Supported in the rechecked read view." if status=="VERIFIED"
                             else "Not in the rechecked snapshot; not a claim of falsity.")
        for event,store,scope,principal,tip,requested in fixture.inputs:
            self.assertEqual((store,scope,principal),(STORE,SCOPE,PRINCIPAL))
            if event=="A":self.assertEqual((tip,requested),(stamp[0],text))
            if event.startswith("B"):self.assertEqual(requested,(text,))
        CASE_RECORDS.append({"tag":tag,"expected":expected,"actual":result.status,
                              "expected_events":list(events),"actual_events":list(fixture.events),
                              "A_reads":fixture.events.count("A"),
                              "B_begin_reads":fixture.events.count("B1"),
                              "B_accept_reads":fixture.events.count("B2"),
                              "tip_begin":fixture.events.count("T1"),
                              "tip_accept":fixture.events.count("T2"),
                              "mock_calls":fixture.events.count("M"),
                              "row_result":result.rows[0].result if expected=="AS_OF" else None,
                              "row_support":list(result.rows[0].support_ids) if expected=="AS_OF" else None,
                              "row_query":list(result.rows[0].query) if expected=="AS_OF" else None,
                              "question_sha":result.question_sha if expected=="AS_OF" else None})

    def test_exact_grid_and_independent_fixture_truth(self):
        # All 64 ordered pairs x 3 controlled languages. 9 supported,
        # 183 absent-at-cut; absence is not a negative proof.
        for language,x,y in product(("ir","english","japanese"),"abcdefgh","abcdefgh"):
            text=f"ancestor({x},{y})";raw=raw_for(language,x,y)
            f=Fixture();r=f.run_case(raw,language,proposal(text))
            self.check("exact-grid",f,r,"AS_OF",FULL_TRACE,raw=raw,text=text)
            self.assertEqual(len(f.results),3)
            # Each reader actually created a distinct native object. B did
            # not recycle either A or its first read.
            self.assertIsNot(f.results[0],f.results[1][0])
            self.assertIsNot(f.results[1][0],f.results[2][0])

    def test_wrong_target_and_invalid_raw_proposal_before_any_read(self):
        for language,x,y in product(("ir","english","japanese"),"abcdefgh","abcdefgh"):
            other="abcdefgh"[("abcdefgh".index(y)+1)%8]
            text=f"ancestor({x},{other})";f=Fixture()
            r=f.run_case(raw_for(language,x,y),language,proposal(text))
            self.check("valid-other-IR",f,r,"UNKNOWN",())
        for raw,language,prop in (
            (None,"ir",proposal(Q)),(" "+Q,"ir",proposal(Q)),(Q+"; delete","ir",proposal(Q)),
            ("ancestor(a,z)","ir",proposal(Q)),(Q,"english",proposal(Q)),(Q,"IR",proposal(Q)),
            ("aはcの祖先ですか?","japanese",proposal(Q)),("Is a an ancestor of c?\n","english",proposal(Q)),
            ("\ud800","ir",proposal(Q)),("a"*65,"ir",proposal(Q)),
            (Q,"ir",None),(Q,"ir",b'{"query":"ancestor(a,c)"}'),
            (Q,"ir",'{"query":"ancestor(a,c)","query":"ancestor(a,c)"}'),
            (Q,"ir",'{"query":"ancestor(a,c)","principal":"public"}'),
            (Q,"ir",'{"query":"ancestor(a,c)","scope":"other"}'),
            (Q,"ir",'{"query":"ancestor(a,c)","tip":"x"}'),
            (Q,"ir",'{"query":"ancestor(a,c)","raw_sha":"x"}'),
            (Q,"ir",'{"query":["ancestor(a,c)"]}'),
            (Q,"ir",'{"query":"ancestor(a,c)"}junk'),
        ):
            f=Fixture();r=f.run_case(raw,language,prop)
            self.check("invalid-raw-or-proposal",f,r,"UNKNOWN",())

    def test_host_shape_and_untrusted_type_no_dispatch(self):
        hits=[]
        class Bomb:
            def forbidden(self,*a,**kw):hits.append("foreign");raise AssertionError("foreign method")
            __eq__=__hash__=__str__=__repr__=__len__=__bool__=forbidden
        class BadStr(str):
            __eq__=__hash__=__str__=__repr__=Bomb.forbidden
        hosts=(
            Bomb(),object.__new__(HostBinding),
            HostBinding(Bomb(),SCOPE,PRINCIPAL,FIXED),
            HostBinding(BadStr(STORE),SCOPE,PRINCIPAL,FIXED),
            HostBinding(STORE,"",PRINCIPAL,FIXED),
            HostBinding(STORE,SCOPE,"other",FIXED),
            HostBinding(STORE,SCOPE,PRINCIPAL,object.__new__(ExpectedView)),
            HostBinding(STORE,SCOPE,PRINCIPAL,replace(FIXED,epoch=True)),
            HostBinding(STORE,SCOPE,PRINCIPAL,replace(FIXED,policy_seq=-1)),
            HostBinding(STORE,SCOPE,PRINCIPAL,replace(FIXED,tip="bad")),
            HostBinding(STORE,SCOPE,PRINCIPAL,replace(FIXED,snapshot=Bomb())),
        )
        for h in hosts:
            f=Fixture();r=f.run(host=h);self.check("invalid-host",f,r,"UNKNOWN",())
        f=Fixture();same=f.single;r=f.run(read_query=same,read_many=same)
        self.check("same-authority-callback",f,r,"UNKNOWN",())
        f=Fixture();r=f.run(select_ids=None);self.check("missing-selector",f,r,"UNKNOWN",())
        self.assertEqual(hits,[])

    def test_A_wrong_stamp_target_and_detail_stop_before_B(self):
        # Coherent but incorrectly pinned native view, and one wrong field
        # at a time, including A's otherwise unenforced support syntax.
        cases=(("tip",NEXT_TIP),("epoch",2),("snapshot",NEXT_SNAP),
               ("policy_seq",1),("principal","admin"),("query",("ancestor","a","b")),
               ("outcome_snapshot",NEXT_SNAP),("detail",""),
               ("detail","01"),("detail","3,1"),("detail","1,1"),("detail","129"),
               ("status","WRONG"))
        for field,value in cases:
            f=Fixture();f.overrides["A"]=lambda a,field=field,value=value:updated_answer(a,field,value)
            self.check("A-"+field,f,f.run(),"UNKNOWN",("A",))
        for transform in (lambda a:object(),lambda a:object.__new__(FollowAnswer),
                          lambda a:FollowAnswer(object.__new__(Outcome),a.view),
                          lambda a:FollowAnswer(a.outcome,object.__new__(ReadView)),
                          lambda a:native_answer((TIP,1,SNAP,0,PRINCIPAL),Q,status="UNKNOWN"),raised):
            f=Fixture();f.overrides["A"]=transform
            self.check("A-malformed-or-abstain",f,f.run(),"UNKNOWN",("A",))

    def test_two_fresh_boundaries_change_tip_or_stamp_same_answer(self):
        for stage in (1,2):
            events=("A","T1","B1") if stage==1 else FULL_TRACE
            for i,value in enumerate((NEXT_TIP,2,NEXT_SNAP,7,"admin")):
                f=Fixture();f.before_tip[stage]=lambda f=f,i=i,value=value:f.stamp.__setitem__(i,value)
                self.check(f"transition-{stage}-stamp-{i}",f,f.run(),"UNKNOWN",events)
            # Even if the reader supplies the old A stamp after a changed
            # authority tip, it cannot satisfy B's actual trusted-tip check.
            f=Fixture();f.before_tip[stage]=lambda:f.stamp.__setitem__(0,NEXT_TIP)
            f.overrides[f"B{stage}"]=lambda actual:(native_answer((TIP,1,SNAP,0,PRINCIPAL),Q),)
            self.check(f"transition-{stage}-stale-substitute",f,f.run(),"UNKNOWN",events)

    def test_two_fresh_boundaries_correction_and_visibility(self):
        for stage in (1,2):
            events=("A","T1","B1") if stage==1 else FULL_TRACE
            # State/response changes at a fixed-looking stamp are also rejected.
            for field,value in (("detail","1"),("detail","1,3,5"),("status","NOT_IN_SNAPSHOT"),
                                ("query",("ancestor","a","b")),("principal","other"),
                                ("outcome_snapshot",NEXT_SNAP)):
                f=Fixture();f.overrides[f"B{stage}"]=lambda v,field=field,value=value:(updated_answer(v[0],field,value),)
                self.check(f"transition-{stage}-changed-{field}",f,f.run(),"UNKNOWN",events)
            for reason in ("retracted","lagging publication","ACL withdraw","DELETE support","expired"):
                f=Fixture()
                f.overrides[f"B{stage}"]=lambda v,reason=reason:(FollowAnswer(Outcome("UNKNOWN",reason,""),None),)
                self.check(f"transition-{stage}-{reason}",f,f.run(),"UNKNOWN",events)
            # A coherent absence can replace a positive answer or vice versa
            # only as a distinct transaction, never the same packet.
            f=Fixture();f.overrides[f"B{stage}"]=lambda v:(native_answer((TIP,1,SNAP,0,PRINCIPAL),Q,
                                                                         status="NOT_IN_SNAPSHOT",detail="absent at watermark 4"),)
            self.check(f"transition-{stage}-coherent-absence",f,f.run(),"UNKNOWN",events)

    def test_mock_ids_only_forgery_and_exception_stop_before_accept(self):
        hits=[]
        class Bomb:
            def forbidden(self,*args,**kwargs):hits.append("foreign");raise AssertionError("foreign method")
            __eq__=__repr__=__hash__=__str__=__len__=forbidden
        for transform in (
            lambda ids:(),lambda ids:(ids[0],ids[0]),lambda ids:("c999999999.0",),
            lambda ids:list(ids),lambda ids:ids[0],lambda ids:{"selected":ids,"raw_sha":"fake"},
            lambda ids:(Bomb(),),lambda ids:Offer(object(),ids),raised,
        ):
            f=Fixture();f.selector=transform
            self.check("mock-invalid-selection",f,f.run(),"UNKNOWN",("A","T1","B1","M"))
            self.assertEqual(len(f.model_inputs),1)
        # A previously issued ID is not reusable as a later offer's selection.
        f=Fixture();first=f.run();self.check("first-local-selection",f,first,"AS_OF",FULL_TRACE)
        prior=f.captured_ids
        g=Fixture();g.selector=lambda ids:prior
        self.check("stale-local-id",g,g.run(),"UNKNOWN",("A","T1","B1","M"))
        self.assertEqual(hits,[])

    def test_fault_denominators_no_retries_or_partial_rows(self):
        for stage,events in (("T1",("A","T1")),("T2",("A","T1","B1","M","T2"))):
            for transform in (raised,lambda _:None,lambda _:"not a digest"):
                f=Fixture();f.overrides[stage]=transform
                self.check(stage+"-invalid-or-exception",f,f.run(),"UNKNOWN",events)
        for stage,events in (("B1",("A","T1","B1")),("B2",FULL_TRACE)):
            for transform in (raised,lambda _:(),lambda v:v[0],lambda v:list(v),
                              lambda v:(v[0],v[0]),lambda v:(object(),)):
                f=Fixture();f.overrides[stage]=transform
                self.check(stage+"-invalid-or-exception",f,f.run(),"UNKNOWN",events)

    def test_fixed_copy_and_raw_digest_native_begin_accept(self):
        # The mock never receives the host token or any stamp; spy wrappers
        # call actual B2 methods, not a fake B2 implementation.
        calls=[];real_begin=FollowAnswerPacket.begin;real_accept=FollowAnswerPacket.accept
        def begin(session,raw_sha,texts,*,subject,scope):
            calls.append(("begin",raw_sha,texts,subject,scope))
            return real_begin(session,raw_sha,texts,subject=subject,scope=scope)
        def accept(session,token,ids,raw_sha,texts,*,subject,scope):
            calls.append(("accept",raw_sha,texts,subject,scope))
            return real_accept(session,token,ids,raw_sha,texts,subject=subject,scope=scope)
        digests=[]
        with patch.object(FollowAnswerPacket,"begin",begin),patch.object(FollowAnswerPacket,"accept",accept):
            for language in ("ir","english","japanese"):
                f=Fixture();f.host=HostBinding(STORE,SCOPE,PRINCIPAL,replace(FIXED))
                def mutate(ids):
                    # Simulated trusted-memory mutation after offer. The local
                    # scalar binding cannot follow later caller object changes.
                    object.__setattr__(f.host,"store","other")
                    object.__setattr__(f.host,"scope","other")
                    object.__setattr__(f.host,"principal","admin")
                    object.__setattr__(f.host.expected_view,"tip",NEXT_TIP)
                    return ids
                f.selector=mutate;raw=raw_for(language,"a","c")
                r=f.run_case(raw,language,proposal(Q))
                self.check("scalar-copy-digest",f,r,"AS_OF",FULL_TRACE,raw=raw)
                digests.append(sha256(raw.encode()).hexdigest())
        self.assertEqual(len(set(digests)),3)
        self.assertEqual(calls,[(kind,d,(Q,),PRINCIPAL,SCOPE) for d in digests for kind in ("begin","accept")])
        # The original A answer is never reused to validate fresh reads; even
        # mutation of the earlier object cannot overwrite the captured scalars.
        f=Fixture()
        def mutate_old(v):
            object.__setattr__(f.results[0].outcome,"detail","99")
            return v
        f.overrides["B1"]=mutate_old
        self.check("old-A-object-not-reused",f,f.run(),"AS_OF",FULL_TRACE)
        f=Fixture();f.host=HostBinding(STORE,SCOPE,PRINCIPAL,replace(FIXED))
        def mutate_at_A(v):
            object.__setattr__(f.host,"scope","other")
            object.__setattr__(f.host,"store","other")
            object.__setattr__(f.host.expected_view,"epoch",99)
            return v
        f.overrides["A"]=mutate_at_A
        self.check("host-copy-before-A-callback",f,f.run(),"AS_OF",FULL_TRACE)

    def test_absence_and_alternate_legitimate_host_stamp(self):
        # Alternate fixed trusted data is accepted only with a corresponding
        # expectation, rather than a hardcoded default. Still K=1.
        stamp=(NEXT_TIP,9,NEXT_SNAP,7,PRINCIPAL);f=Fixture(stamp=stamp)
        f.host=HostBinding(STORE,SCOPE,PRINCIPAL,ExpectedView(*stamp))
        text="ancestor(c,a)";raw="cはaの祖先ですか？"
        r=f.run_case(raw,"japanese",proposal(text))
        self.check("alternate-legitimate-absence",f,r,"AS_OF",FULL_TRACE,raw=raw,text=text,stamp=stamp)

    def test_integration_binding_fault_injection_stays_fail_closed(self):
        # The public mock cannot supply these arguments. Deliberately
        # inject wiring faults at the native method boundary instead, and
        # delegate to the actual A2/B2 code to test fail-closed behavior.
        from reproduction import controlled_ancestor_query_gate_dev as gate
        real_gate=gate.answer_controlled
        for field,value in (("raw_sha256","5"*64),("query_text","ancestor(a,b)"),
                            ("query",("ancestor","a","b")),("language","english")):
            def wrong_gate(*args,field=field,value=value,**kw):
                result=real_gate(*args,**kw)
                return replace(result,binding=replace(result.binding,**{field:value}))
            f=Fixture()
            with patch.object(gate,"answer_controlled",wrong_gate):r=f.run()
            self.check("injected-A-binding-"+field,f,r,"UNKNOWN",("A",))
        rb=FollowAnswerPacket.begin;ra=FollowAnswerPacket.accept
        mutations=(("question_sha","5"*64),("texts",("ancestor(a,b)",)),
                   ("subject","other"),("scope","other"))
        for field,value in mutations:
            def wrong_accept(session,token,chosen,question_sha,texts,*,subject,scope,field=field,value=value):
                args=dict(question_sha=question_sha,texts=texts,subject=subject,scope=scope)
                args[field]=value
                return ra(session,token,chosen,**args)
            f=Fixture()
            with patch.object(FollowAnswerPacket,"accept",wrong_accept):r=f.run()
            self.check("injected-accept-"+field,f,r,"UNKNOWN",("A","T1","B1","M"))
            def wrong_begin(session,question_sha,texts,*,subject,scope,field=field,value=value):
                args=dict(question_sha=question_sha,texts=texts,subject=subject,scope=scope)
                args[field]=value
                return rb(session,**args)
            f=Fixture()
            with patch.object(FollowAnswerPacket,"begin",wrong_begin):r=f.run()
            events=("A","T1") if field in ("texts","subject") else ("A","T1","B1","M")
            self.check("injected-begin-"+field,f,r,"UNKNOWN",events)
        for mutate in (
            lambda p:replace(p,question_sha="6"*64),
            lambda p:replace(p,tip=NEXT_TIP),
            lambda p:replace(p,rows=(replace(p.rows[0],support_ids=(1,)),)),
            lambda p:replace(p,rows=(replace(p.rows[0],query=("ancestor","a","b")),)),
            lambda p:replace(p,rows=()),
        ):
            def wrong_result(*args,mutate=mutate,**kw):
                return mutate(ra(*args,**kw))
            f=Fixture()
            with patch.object(FollowAnswerPacket,"accept",wrong_result):r=f.run()
            self.check("injected-final-packet",f,r,"UNKNOWN",FULL_TRACE)

    def test_fault_combinations_stop_at_earliest_failing_stage(self):
        f=Fixture();f.before_tip[1]=lambda:f.stamp.__setitem__(1,2)
        f.selector=raised;f.overrides["B2"]=raised
        self.check("begin-change-plus-later-faults",f,f.run(),"UNKNOWN",("A","T1","B1"))
        f=Fixture();f.selector=lambda ids:("invalid-id",);f.before_tip[2]=raised;f.overrides["B2"]=raised
        self.check("forgery-plus-later-faults",f,f.run(),"UNKNOWN",("A","T1","B1","M"))
