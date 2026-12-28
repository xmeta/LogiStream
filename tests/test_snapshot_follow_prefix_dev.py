"""Owned fresh-view prefix facade; pure fake cursor and real SQLite contrasts."""
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
import itertools
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core import ledger
from logistream.core.ledger import GENESIS, Ledger, Record
from logistream.core.snapshot_txn import OPERATOR, Outcome, SnapshotStore, admit, raw, retract
from reproduction import ledger_verified_prefix_dev as raw_prefix
from reproduction import snapshot_follow_batch_dev as batch
from reproduction import snapshot_follow_prefix_dev as facade
from reproduction import snapshot_follow_view_dev as single
from reproduction.snapshot_follow_view_dev import FollowAnswer, ReadView, _LedgerView, _SnapshotView

Q, FIRST, ABSENT = "ancestor(a,c)", "ancestor(a,b)", "ancestor(c,a)"
VALID = (Q, FIRST, ABSENT, Q)
MIXED = VALID + ("parent(a,c)", None)
WHOLE = tuple("ancestor(%s,%s)" % pair for pair in itertools.product("abcdefgh", repeat=2))
SCOPE = "synthetic/store/one-caller"
PRINCIPAL = "public"
RAW_SQL = "SELECT * FROM events ORDER BY n"
FIXED_RECORDS = (raw(("a","b")), admit(("a","b"),1),
                 raw(("b","c")), admit(("b","c"),3))
BASE_FACTS = [[["ancestor","a","b"],[1]],[["ancestor","a","c"],[1,3]],
              [["ancestor","b","c"],[3]]]


def raw_rows(records):
    # Independent canonical bytes and chain SHA, not native.encode/transition.
    last = sha256(b"parents-v1/abcdefgh").hexdigest()
    assert last == GENESIS
    rows = []
    for i, record in enumerate(records,1):
        payload = json.dumps(vars(record),sort_keys=True,separators=(",",":"))
        last = sha256((last+payload).encode()).hexdigest()
        rows.append((i,payload,last))
    return rows


def tip_of(rows):
    return rows[-1][2] if rows else GENESIS


def bytes_of(rows):
    # Logical payload+digest bytes offered, not actual memcmp/page I/O/copies.
    return sum(len(p.encode())+len(d.encode()) for _,p,d in rows
               if type(p) is str and type(d) is str)


def marker_name(label):
    return sha256(label.encode()).hexdigest()


class _Result:
    def __init__(self, rows):
        self.rows = list(rows)
    def fetchone(self):
        return self.rows[0] if self.rows else None
    def fetchall(self):
        return self.rows.copy()


class _State:
    def __init__(self, rows, epoch=1, snapshot=None, facts=BASE_FACTS,
                 policy=(), verifier=((1,"replay-v1"),), body=True):
        self.rows=list(rows)
        self.epoch=epoch
        self.snapshot=marker_name("publication-"+str(epoch)) if snapshot is None else snapshot
        self.facts=facts
        self.policy=list(policy)
        self.verifier=list(verifier)
        self.body=body
        self.manifest={
            "verifier":"replay-v1","operator":OPERATOR,"checks":{"replay":True},
            "watermark":len(self.rows),"raw_tip":tip_of(self.rows),
            "policy_watermark":0,"body":"fixture-body"}
    @property
    def tip(self):
        return self.manifest["raw_tip"]


class _FakeDB:
    """Synthetic read-view cursor; query traces are actual calls on this stub."""
    def __init__(self, state, fault=None):
        self.rows=list(state.rows)
        self.policy=list(state.policy)
        self.verifier=list(state.verifier)
        self.fault=fault
        self.calls=[]
        self.raw_seen=[]
        self.closed=False
        self.in_transaction=False
    def execute(self, sql, *args):
        if self.closed:
            raise sqlite3.ProgrammingError("closed")
        self.calls.append(sql)
        if sql==self.fault:
            raise sqlite3.OperationalError("fixture "+sql)
        if sql=="BEGIN":
            self.in_transaction=True
            return _Result(())
        if sql=="ROLLBACK":
            self.in_transaction=False
            return _Result(())
        if sql==RAW_SQL:
            def scan():
                for i,row in enumerate(self.rows):
                    if self.fault=="raw cursor" and i==2:
                        raise sqlite3.OperationalError("raw cursor")
                    self.raw_seen.append(row)
                    yield row
            return scan()
        if sql=="SELECT seq, version FROM verifier ORDER BY seq":
            return _Result(self.verifier)
        if sql=="SELECT n, digest FROM events ORDER BY n DESC LIMIT 1":
            return _Result([(self.rows[-1][0],self.rows[-1][2])] if self.rows else [])
        if sql=="SELECT digest FROM events WHERE n=?":
            return _Result([(r[2],) for r in self.rows if r[0]==args[0][0]])
        if sql=="SELECT kind, raw, value FROM policy ORDER BY seq":
            return self.policy.copy()
        raise AssertionError("unexpected SQL "+sql)


class _FakeView:
    # Snapshot metadata/body are controlled fixture responses, not a new
    # verifier. The actual unchanged _read_many_in_view consumes these.
    def __init__(self,state,fault=None):
        self.state=state
        self.db=_FakeDB(state,fault)
        self.ledger=_LedgerView(self.db)
    def current(self):
        self.db.calls.append("pointer")
        return self.state.snapshot,self.state.epoch
    def _committed_manifest(self,snapshot):
        self.db.calls.append("manifest")
        assert snapshot==self.state.snapshot
        return self.state.manifest.copy(),None
    def _policy_seq(self):
        self.db.calls.append("policy-seq")
        return len(self.state.policy)
    def _body(self,digest):
        self.db.calls.append("body")
        return json.dumps({"facts":self.state.facts}).encode() if self.state.body else None


class _Factory:
    def __init__(self,state,fault=None):
        self.state=state
        self.fault=fault
        self.views=[]
    @contextmanager
    def __call__(self,path):
        if self.fault=="open":
            raise sqlite3.OperationalError("open")
        view=_FakeView(self.state,self.fault)
        self.views.append(view)
        try:
            yield view
        finally:
            view.db.closed=True
            if self.fault=="close":
                raise sqlite3.OperationalError("close")


@contextmanager
def work():
    counts=Counter()
    enc0,transition0,sha0,parse0=ledger.encode,ledger.transition,ledger.sha256,ledger.parse
    json0,compare0,copy0=ledger.json.loads,raw_prefix._same_row,raw_prefix._copy_records
    def encode(*args):
        counts["encode"]+=1
        return enc0(*args)
    def transition(*args):
        counts["transition"]+=1
        return transition0(*args)
    def hashed(*args):
        counts["sha"]+=1
        return sha0(*args)
    def parsed(*args):
        counts["parse"]+=1
        return parse0(*args)
    def decoded(s,*args,**kwargs):
        # Valid fixture's canonical raw JSON starts with acquired. Avoid
        # attributing JSON body/manifest parse to raw replay.
        if type(s) is str and s.startswith('{"acquired":'):
            counts["raw_json"]+=1
        return json0(s,*args,**kwargs)
    def compared(old,row):
        counts["compare"]+=1
        counts["compare_bytes"]+=bytes_of((row,))
        return compare0(old,row)
    def copied(events):
        counts["copies"]+=len(events)
        return copy0(events)
    with (patch.object(ledger,"encode",side_effect=encode),
          patch.object(ledger,"transition",side_effect=transition),
          patch.object(ledger,"sha256",side_effect=hashed),
          patch.object(ledger,"parse",side_effect=parsed),
          patch.object(ledger.json,"loads",side_effect=decoded),
          patch.object(raw_prefix,"_same_row",side_effect=compared),
          patch.object(raw_prefix,"_copy_records",side_effect=copied)):
        yield counts


def counted_call(op,db):
    with work() as counts:
        result=op()
    return result,counts


def raw_stats(counts,db):
    counts["rows"]=len(db.raw_seen)
    counts["row_bytes"]=bytes_of(db.raw_seen)
    counts["raw_selects"]=db.calls.count(RAW_SQL)
    return dict(counts)


class OwnedPrefixFakeTests(TestCase):
    def setUp(self):
        self.rows=raw_rows(FIXED_RECORDS)
        self.reader=facade.OwnedVerifiedPrefixBatch(Path("fake.sqlite"),scope=SCOPE,
                                                   principal=PRINCIPAL)
    def unknown(self,answers,reason=None):
        for answer in answers:
            self.assertEqual(answer.outcome.status,"UNKNOWN")
            self.assertEqual(answer.outcome.snapshot,"")
            self.assertIsNone(answer.view)
            if reason is not None:self.assertEqual(answer.outcome.detail,reason)
    def pair(self,state,texts=VALID,tip=None,fault=None):
        pin=state.tip if tip is None else tip
        bfactory,ffactory=_Factory(state,fault),_Factory(state,fault)
        with patch.object(batch,"_open_reader",bfactory),work() as d:
            expected=batch.answer_current_many(Path("fake.sqlite"),texts,tip=pin,
                                               principal=PRINCIPAL)
        with patch.object(facade,"_open_reader",ffactory),work() as c:
            got=self.reader.answer_many(texts,tip=pin,scope=SCOPE,principal=PRINCIPAL)
        self.assertEqual(got,expected)
        self.assertEqual(len(bfactory.views),len(ffactory.views))
        for b,f in zip(bfactory.views,ffactory.views):
            self.assertIsNot(b.db,f.db)
            self.assertEqual(b.db.calls,f.db.calls) # no extra SQL, pointer first
            self.assertTrue(b.db.closed and f.db.closed)
            if fault not in ("BEGIN","open"):
                self.assertEqual(f.db.calls[:2],["BEGIN","pointer"])
            d.update({"raw_selects":b.db.calls.count(RAW_SQL),"rows":len(b.db.raw_seen),
                      "row_bytes":bytes_of(b.db.raw_seen)})
            c.update({"raw_selects":f.db.calls.count(RAW_SQL),"rows":len(f.db.raw_seen),
                      "row_bytes":bytes_of(f.db.raw_seen)})
        return got,d,c
    def assert_work(self,d,c,rows,apply,compare):
        self.assertEqual((d["rows"],c["rows"]),(rows,rows))
        self.assertEqual(c["row_bytes"],d["row_bytes"])
        self.assertEqual((d["raw_selects"],c["raw_selects"]),(1,1))
        for k in ("encode","transition","sha","parse","raw_json"):
            self.assertEqual((d[k],c[k]),(rows,apply),k)
        self.assertEqual(c["compare"],compare)
        self.assertEqual(c["copies"],rows)

    def test_raw_native_prefix_and_fault_oracle(self):
        earlier=None
        records=list(FIXED_RECORDS)
        records.extend((raw(("c","d")),admit(("c","d"),5),
                        retract(("b","c"),3),
                        replace(retract(("a","b"),1),status="EXPIRE"),
                        admit(("a","b"),1),admit(("b","c"),3)))
        rows=raw_rows(records)
        expected_active={
            0:{},2:{1:("parent","a","b")},4:{1:("parent","a","b"),3:("parent","b","c")},
            6:{1:("parent","a","b"),3:("parent","b","c"),5:("parent","c","d")},
            7:{1:("parent","a","b"),5:("parent","c","d")},
            8:{5:("parent","c","d")},9:{1:("parent","a","b"),5:("parent","c","d")},
            10:{1:("parent","a","b"),3:("parent","b","c"),5:("parent","c","d")}}
        for n in (0,2,4,4,6,7,8,9,10,3,0,10):
            ddb,cdb=_FakeDB(_State(rows[:n])),_FakeDB(_State(rows[:n]))
            owner=Ledger.__new__(Ledger);owner.db=ddb
            expected=owner._load(tip_of(rows[:n]))
            result,saved=facade._replay_raw(cdb,tip_of(rows[:n]),earlier)
            self.assertEqual(result,expected)
            if n in expected_active:self.assertEqual(result[1],expected_active[n])
            self.assertEqual(cdb.raw_seen,ddb.raw_seen)
            self.assertEqual(cdb.calls,[RAW_SQL])
            if n:
                object.__setattr__(result[0][0],"raw","parent(g,h)")
                result[0].clear();result[1].clear()
                again,_=facade._replay_raw(_FakeDB(_State(rows[:n])),tip_of(rows[:n]),saved)
                self.assertEqual(again,expected)
            earlier=saved
        cases=[
            (rows[:3]+[(4,rows[3][1], "0"*64)]+rows[4:],tip_of(rows)),
            ([(1,rows[0][1].replace("sensor","other"),rows[0][2])]+rows[1:],tip_of(rows)),
            (rows[:2]+rows[3:],tip_of(rows)),(rows[:2]+[rows[1]]+rows[2:],tip_of(rows)),
            ([(1," "*4097,rows[0][2])]+rows[1:],tip_of(rows)),
            ([(1,"{}",rows[0][2])]+rows[1:],tip_of(rows)),
            (rows,"0"*64)]
        max_rows=raw_rows([Record("parent(a,b)","é"*64,i) for i in range(129)])
        cases.append((max_rows,tip_of(max_rows)))
        for bad,pin in cases:
            db=_FakeDB(_State(rows));owner=Ledger.__new__(Ledger);owner.db=db
            db.rows=list(bad)
            with self.assertRaises(Exception) as d:owner._load(pin)
            with self.assertRaises(type(d.exception)) as c:
                facade._replay_raw(db,pin,earlier)
            self.assertIs(type(c.exception),type(d.exception))
            self.assertEqual(str(c.exception),str(d.exception))
        max_good=max_rows[:128]
        out,saved=facade._replay_raw(_FakeDB(_State(max_good)),tip_of(max_good))
        self.assertEqual(len(out[0]),128)
        self.assertLessEqual(bytes_of(saved.rows),128*(4096+64))

    def test_steady_repeat_append_and_same_length_republish(self):
        state=_State(self.rows)
        result,d,c=self.pair(state)
        self.assertEqual(result[0].outcome.detail,"1,3")
        self.assert_work(d,c,4,4,0)
        for k in (1,8,32,64):
            result,d,c=self.pair(state,tuple(VALID[i%4] for i in range(k)))
            self.assertEqual(len(result),k)
            self.assert_work(d,c,4,0,4)
        append=raw_rows(FIXED_RECORDS+(raw(("c","d")),admit(("c","d"),5)))
        newer=_State(append,epoch=2)
        _,d,c=self.pair(newer)
        self.assert_work(d,c,6,2,4)
        # Same raw cut but another publication does full replay.
        republished=_State(append,epoch=3)
        _,d,c=self.pair(republished)
        self.assert_work(d,c,6,6,0)
        _,d,c=self.pair(republished)
        self.assert_work(d,c,6,0,6)
        # Rolled back smaller history with a current trusted tip in the
        # synthetic view: full replay, no stale active support retained.
        shorter=_State(self.rows,epoch=4)
        _,d,c=self.pair(shorter)
        self.assert_work(d,c,4,4,0)
        self.assertIsNone(self.reader._saved)
        _,d,c=self.pair(shorter)
        self.assert_work(d,c,4,4,0)

    def test_scope_envelope_and_mixed_invalid_clear(self):
        state=_State(self.rows);self.pair(state)
        with patch.object(facade,"_open_reader",side_effect=AssertionError("no I/O")):
            for scope,principal in (("else","public"),(SCOPE,"admin"),(None,"public")):
                result=self.reader.answer_many(VALID,tip=state.tip,scope=scope,principal=principal)
                self.unknown(result,"outside owned prefix scope")
                self.assertIsNone(self.reader._saved)
            result=self.reader.answer_many(MIXED,tip="bad",scope=SCOPE,principal=PRINCIPAL)
            self.unknown(result,"invalid caller pin or principal")
            result=self.reader.answer_many((None,"parent(a,b)"),tip=state.tip,scope=SCOPE,principal=PRINCIPAL)
            self.unknown(result,"invalid query")
            self.assertEqual(self.reader.answer_many((),tip=None,scope=None,principal=None),())
            class Sub(tuple):pass
            for value in ([],iter(VALID),Sub(VALID),(Q,)*65):
                with self.assertRaises(ValueError):
                    self.reader.answer_many(value,tip=state.tip,scope=SCOPE,principal=PRINCIPAL)
        self.pair(state)
        got,d,c=self.pair(state,texts=MIXED)
        self.assert_work(d,c,4,4,0)
        self.unknown(got[-2:],"invalid query")
        self.assertIsNone(self.reader._saved)
        _,d,c=self.pair(state);self.assert_work(d,c,4,4,0)
        class ForeignPath:
            def __fspath__(self):raise AssertionError("not a trusted pathname")
        invalid=facade.OwnedVerifiedPrefixBatch(ForeignPath(),scope=SCOPE,principal=PRINCIPAL)
        self.unknown(invalid.answer_many(VALID,tip=state.tip,scope=SCOPE,
                                         principal=PRINCIPAL),"invalid store path")

    def test_policy_unknown_and_marker_regression_clear(self):
        state=_State(self.rows);self.pair(state)
        policy=_State(self.rows,policy=[("ACL",3,"admin")])
        got,d,c=self.pair(policy)
        self.assert_work(d,c,4,4,0)
        self.unknown((got[0],got[3]),"support withdrawn or not visible")
        self.assertIsNone(self.reader._saved)
        allowed=_State(self.rows,policy=[("ACL",3,"public")])
        _,d,c=self.pair(allowed)
        self.assert_work(d,c,4,4,0)
        _,d,c=self.pair(allowed)
        self.assert_work(d,c,4,0,4)
        # Unrelated policy event still invalidates a raw-prefix hit.
        more=_State(self.rows,policy=[("ACL",3,"public"),("ACL",99,"admin")])
        _,d,c=self.pair(more);self.assert_work(d,c,4,4,0)
        # Changed publication at identical epoch cannot reuse or retain.
        anomaly=_State(self.rows,epoch=1,snapshot=marker_name("unexpected"),
                       policy=more.policy)
        _,d,c=self.pair(anomaly);self.assert_work(d,c,4,4,0)
        self.assertIsNone(self.reader._saved)
        self.pair(_State(self.rows,epoch=3))
        _,d,c=self.pair(_State(self.rows,epoch=2));self.assert_work(d,c,4,4,0)
        self.assertIsNone(self.reader._saved)
        self.pair(state)
        # Changed tip within same generation is an abnormal marker.
        rows=raw_rows(FIXED_RECORDS+(raw(("c","d")),))
        _,d,c=self.pair(_State(rows,epoch=1));self.assert_work(d,c,5,5,0)
        self.assertIsNone(self.reader._saved)
        self.pair(state)
        unexpected=_State(self.rows,verifier=[(1,"replay-v1"),(2,"replay-v1")])
        got,_,_=self.pair(unexpected);self.unknown(got,"unsupported verifier state")
        self.assertIsNone(self.reader._saved)

    def test_wrong_tip_tamper_unpublished_and_fault_clear(self):
        base=_State(self.rows);self.pair(base)
        wrongself=_State(self.rows)
        got,_,_=self.pair(wrongself,tip=GENESIS)
        self.unknown(got,"current raw cut not established")
        self.assertIsNone(self.reader._saved)
        self.pair(base)
        changed=_State(self.rows);n,p,d=changed.rows[0]
        changed.rows[0]=(n,p.replace("sensor","other"),d)
        got,_,_=self.pair(changed)
        self.unknown(got,"raw tip or history unavailable; retry on a fresh reader")
        self.assertIsNone(self.reader._saved)
        for st,reason in ((_State(self.rows,body=False),"corrupt derived body; rebuild from raw"),
                          (_State(self.rows,snapshot=""),"no published snapshot")):
            self.pair(base)
            got,_,_=self.pair(st);self.unknown(got,reason)
            self.assertIsNone(self.reader._saved)
        for fault in ("open","BEGIN","ROLLBACK","close","raw cursor"):
            self.pair(base)
            got,_,_=self.pair(base,fault=fault)
            self.unknown(got,"fresh read view unavailable")
            self.assertIsNone(self.reader._saved)
            _,d,c=self.pair(base);self.assert_work(d,c,4,4,0)

    def test_balanced_raw_work_streams(self):
        result=workload_counts()
        for name,rows,ticks,compared in (("append",408,32,376),
                                         ("same_tip",544,32,512),
                                         ("miss",416,416,136)):
            d=result[name]["direct"];c=result[name]["candidate"]
            self.assertEqual((d["rows"],c["rows"]),(rows,rows))
            self.assertEqual(d["row_bytes"],c["row_bytes"])
            for k in ("encode","transition","sha","parse","raw_json"):
                self.assertEqual((d[k],c[k]),(rows,ticks))
            self.assertEqual(c["compare"],compared)
            self.assertEqual(c["copies"],rows)
            self.assertEqual((d["raw_selects"],c["raw_selects"]),(17,17))


    def test_actual_facade_balanced_fresh_reader_work(self):
        result=facade_workload_counts()
        for name,rows,applies,compares in (("append",408,32,376),
                                           ("same_tip",544,32,512),
                                           ("growing_fork",408,408,16)):
            entry=result[name];d,c=entry["direct"],entry["candidate"]
            self.assertEqual((d["rows"],c["rows"]),(rows,rows))
            self.assertEqual(d["row_bytes"],c["row_bytes"])
            for k in ("encode","transition","sha","parse","raw_json"):
                self.assertEqual((d[k],c[k]),(rows,applies))
            self.assertEqual(c.get("compare",0),compares)
            self.assertEqual(c["copies"],rows)
            self.assertEqual((d["raw_selects"],c["raw_selects"]),(17,17))
            self.assertEqual(entry["distinct_readers"],17)
            self.assertLessEqual(entry["retained_raw_bytes_max"],128*(4096+64))


    def test_max_retention_active_and_bad_stamp_never_commit(self):
        records=[]
        for i in range(1,129,2):
            records.append(Record("parent(a,b)","é"*64,i))
            records.append(Record("parent(a,b)","é"*64,i+1,"ADMIT",i))
        rows=raw_rows(records);state=_State(rows,facts=[])
        _,d,c=self.pair(state,texts=(ABSENT,))
        self.assert_work(d,c,128,128,0)
        saved=self.reader._saved.raw
        self.assertEqual(len(saved.rows),128)
        self.assertEqual(len(saved.events),128)
        self.assertEqual(len(saved.active),64)
        self.assertLessEqual(bytes_of(saved.rows),128*(4096+64))
        _,d,c=self.pair(state,texts=(ABSENT,))
        self.assert_work(d,c,128,0,128)
        # A forged helper stamp used only in this fault test may not install
        # state. The actual helper is unmodified and normally supplies stamp.
        original=facade._read_many_in_view
        def bad_stamp(view,queries,tip,principal):
            answers=original(view,queries,tip,principal)
            a=answers[0]
            return (replace(a,view=replace(a.view,epoch=a.view.epoch+1)),)+answers[1:]
        with patch.object(facade,"_open_reader",_Factory(state)),patch.object(
                facade,"_read_many_in_view",side_effect=bad_stamp):
            self.reader.answer_many((ABSENT,),tip=state.tip,scope=SCOPE,principal=PRINCIPAL)
        self.assertIsNone(self.reader._saved)
        # Fake permissive n equality follows native value semantics; such a
        # row is not exact and cannot become retained raw state.
        one=raw_rows((FIXED_RECORDS[0],))
        permissive=[(1.0,*one[0][1:])]
        db1,db2=_FakeDB(_State(permissive)),_FakeDB(_State(permissive))
        owner=Ledger.__new__(Ledger);owner.db=db1
        actual,pending=facade._replay_raw(db2,tip_of(permissive))
        self.assertEqual(actual,owner._load(tip_of(permissive)))
        self.assertIsNone(pending)


def workload_counts():
    rows=raw_rows([Record("parent(a,b)","sensor",i) for i in range(1,33)])
    alt=raw_rows([Record("parent(a,b)","other" if i==1 else "sensor",i)
                  for i in range(1,33)])
    # Balanced 17-call pure replay series. Miss alternates an exact shrink
    # and a first-row valid fork. The separate facade series below exercises
    # a growing valid fork through the actual captured batch gates.
    miss=[rows];current=rows
    for _ in range(8):
        miss.append(current[:16])
        current=alt if current is rows else rows
        miss.append(current)
    streams={"append":[rows[:n] for n in range(16,33)],
             "same_tip":[rows]*17,"miss":miss}
    results={}
    for name,series in streams.items():
        dsum,csum=Counter(),Counter()
        prior=None
        for current in series:
            ddb,cdb=_FakeDB(_State(current)),_FakeDB(_State(current))
            owner=Ledger.__new__(Ledger);owner.db=ddb
            with work() as d:
                expected=owner._load(tip_of(current))
            with work() as c:
                observed,prior=facade._replay_raw(cdb,tip_of(current),prior)
            assert expected==observed
            dsum.update(raw_stats(d,ddb));csum.update(raw_stats(c,cdb))
        results[name]={"direct":dict(dsum),"candidate":dict(csum)}
    return results


def facade_workload_counts():
    rows=raw_rows([Record("parent(a,b)","sensor",i) for i in range(1,33)])
    alt=raw_rows([Record("parent(a,b)","other" if i==1 else "sensor",i)
                  for i in range(1,33)])
    streams={
        "append":[_State(rows[:n],epoch=n-15,facts=[]) for n in range(16,33)],
        "same_tip":[_State(rows,epoch=1,facts=[])]*17,
        "growing_fork":[_State((rows if n%2==0 else alt)[:n],epoch=n-15,facts=[])
                        for n in range(16,33)]}
    result={}
    for name,states in streams.items():
        reader=facade.OwnedVerifiedPrefixBatch(Path("fake.sqlite"),scope=SCOPE,
                                               principal=PRINCIPAL)
        direct,selected=Counter(),Counter()
        readers=[];max_raw=0;max_records=0;max_active=0
        for state in states:
            bf,ff=_Factory(state),_Factory(state)
            with patch.object(batch,"_open_reader",bf),work() as d:
                expected=batch.answer_current_many(Path("fake.sqlite"),(ABSENT,),
                                                    tip=state.tip,principal=PRINCIPAL)
            with patch.object(facade,"_open_reader",ff),work() as c:
                actual=reader.answer_many((ABSENT,),tip=state.tip,scope=SCOPE,
                                          principal=PRINCIPAL)
            assert actual==expected and actual[0].outcome.status=="NOT_IN_SNAPSHOT"
            db0,db1=bf.views[0].db,ff.views[0].db
            assert db0.calls==db1.calls and db1.closed
            readers.append(db1) # instrumentation only, not retained by facade
            direct.update(raw_stats(d,db0));selected.update(raw_stats(c,db1))
            assert reader._saved is not None
            saved=reader._saved.raw
            max_raw=max(max_raw,bytes_of(saved.rows))
            max_records=max(max_records,len(saved.events))
            max_active=max(max_active,len(saved.active))
        distinct=len({id(db) for db in readers})
        assert distinct==17 and all(db.closed for db in readers)
        result[name]={"direct":dict(direct),"candidate":dict(selected),
                      "distinct_readers":distinct,"retained_raw_bytes_max":max_raw,
                      "retained_records_max":max_records,"retained_active_max":max_active}
    return result



class OwnedPrefixSQLiteTests(TestCase):
    """Requires explicitly authorized real SQLite temp DB/file writes; not fake."""
    def setUp(self):
        folder=TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/"owned prefix # synthetic.sqlite"
        self.writer=SnapshotStore(self.path);self.addCleanup(self.writer.close)
        self.external=SnapshotStore(self.path);self.addCleanup(self.external.close)
        self.tip=self.writer.append(GENESIS,FIXED_RECORDS)
        self.facade=facade.OwnedVerifiedPrefixBatch(self.path,scope=SCOPE,principal=PRINCIPAL)

    def publish(self,job):
        staged=self.writer.stage(job,self.tip)
        self.assertEqual(staged.status,"STAGED")
        result=self.writer.publish(job,self.tip)
        self.assertEqual(result.status,"COMMITTED")
        self.assertEqual(result.snapshot,staged.snapshot)
        return result.snapshot

    def expected(self,texts=VALID,tip=None,principal=PRINCIPAL):
        pin=self.tip if tip is None else tip
        expected=batch.answer_current_many(self.path,texts,tip=pin,principal=principal)
        singles=tuple(single.answer_current(self.path,text,tip=pin,principal=principal)
                      for text in texts)
        self.assertEqual(expected,singles)
        return expected

    def follow(self,texts=VALID,tip=None,principal=PRINCIPAL,reader=None,scope=SCOPE):
        return (self.facade if reader is None else reader).answer_many(
            texts,tip=self.tip if tip is None else tip,scope=scope,principal=principal)

    def matches(self,texts=VALID,tip=None,principal=PRINCIPAL,reader=None):
        expected=self.expected(texts,tip,principal)
        actual=self.follow(texts,tip,principal,reader)
        self.assertIs(type(actual),tuple)
        self.assertEqual(actual,expected)
        return actual

    def unknown(self,items,reason=None):
        for item in items:
            self.assertEqual(item.outcome.status,"UNKNOWN")
            self.assertEqual(item.outcome.snapshot,"")
            self.assertIsNone(item.view)
            if reason is not None:self.assertEqual(item.outcome.detail,reason)

    def counted(self,texts=VALID,tip=None):
        expected=self.expected(texts,tip)
        with work() as counts:
            actual=self.follow(texts,tip)
        self.assertEqual(actual,expected)
        return actual,counts

    def test_static_k_and_real_sql_work_distinct_owned_connections(self):
        snapshot=self.publish("a")
        real_open=single._open_reader
        observations=[]
        @contextmanager
        def observed(path):
            with real_open(path) as v:
                trace=[]
                v.db.set_trace_callback(trace.append)
                observations.append((v.db,trace))
                yield v
        with patch.object(facade,"_open_reader",side_effect=observed):
            got,c=self.counted((Q,))
            self.assertEqual(c["transition"],4)
            self.assertEqual(c["sha"],4)
            self.assertEqual(c["raw_json"],4)
            self.assertEqual(got[0].view,ReadView(self.tip,1,snapshot,0,
                                                 ledger.parse(Q,"ancestor"),PRINCIPAL))
            for k in (1,8,32,64):
                texts=WHOLE[:k]
                got,c=self.counted(texts)
                self.assertEqual(len(got),k)
                self.assertEqual(c["transition"],0)
                self.assertEqual(c["sha"],0)
                self.assertEqual(c["raw_json"],0)
                self.assertEqual(c["compare"],4)
                self.assertEqual(c["copies"],4)
                self.assertTrue(all(x.view is not None for x in got))
                self.matches((Q,)*k)
            self.matches(MIXED)
            self.assertIsNone(self.facade._saved)
            _,c=self.counted()
            self.assertEqual(c["transition"],4)
        self.assertEqual(len(observations),11)
        self.assertEqual(len({id(db) for db,trace in observations}),len(observations))
        for db,trace in observations:
            self.assertEqual(trace[0],"BEGIN")
            self.assertEqual(trace[1],"SELECT current, epoch FROM pointer")
            self.assertEqual(trace.count(RAW_SQL),1)
            self.assertEqual(trace[-1],"ROLLBACK")
            with self.assertRaises(sqlite3.ProgrammingError):db.execute("SELECT 1")
        # Retained pure raw tuple/metadata holds no SQLite object or answer/view.
        saved=self.facade._saved
        self.assertIs(type(saved),facade._Saved)
        self.assertIs(type(saved.raw),facade._Raw)
        self.assertEqual(tuple(saved.raw.active),((1,("parent","a","b")),
                                                  (3,("parent","b","c"))))
        self.assertEqual(len(saved.raw.rows),4)
        self.assertFalse(self.external.db.in_transaction)

    def test_publish_append_retract_expire_readmit_and_lag(self):
        self.unknown(self.matches(),"no published snapshot")
        self.publish("a")
        _,c=self.counted();self.assertEqual(c["transition"],4)
        self.tip=self.writer.append(self.tip,(raw(("c","d")),admit(("c","d"),5)))
        # No read occurred during staging; directly publish the newer cut.
        self.publish("b")
        result,c=self.counted(("ancestor(a,d)",))
        self.assertEqual(c["transition"],2);self.assertEqual(c["compare"],4)
        self.assertEqual(result[0].outcome.detail,"1,3,5")
        old=self.tip
        self.tip=self.writer.append(self.tip,(retract(("b","c"),3),))
        self.unknown(self.matches(),"current raw cut not established")
        self.unknown(self.matches(tip=old),"current raw cut not established")
        self.assertIsNone(self.facade._saved)
        self.publish("c")
        result,c=self.counted()
        self.assertEqual(c["transition"],7);self.assertEqual(result[0].outcome.status,"NOT_IN_SNAPSHOT")
        self.tip=self.writer.append(self.tip,(replace(retract(("a","b"),1),status="EXPIRE"),))
        self.publish("expire")
        _,c=self.counted();self.assertEqual(c["transition"],1)
        self.tip=self.writer.append(self.tip,(admit(("a","b"),1),admit(("b","c"),3)))
        self.publish("readmit")
        result,c=self.counted()
        self.assertEqual(c["transition"],2)
        self.assertEqual(result[0].outcome.detail,"1,3")

    def test_acl_delete_and_other_principal(self):
        self.publish("a");self.matches()
        self.writer.policy("ACL",3,"admin")
        public,c=self.counted()
        self.assertEqual(c["transition"],4)
        self.unknown((public[0],public[3]),"support withdrawn or not visible")
        self.assertIsNone(self.facade._saved)
        self.unknown(self.follow(principal="admin"),"outside owned prefix scope")
        admin=facade.OwnedVerifiedPrefixBatch(self.path,scope=SCOPE,principal="admin")
        result=self.matches(principal="admin",reader=admin)
        self.assertEqual(result[0].outcome.detail,"1,3")
        self.assertIsNotNone(admin._saved)
        self.writer.policy("ACL",3,"admin,public")
        _,c=self.counted();self.assertEqual(c["transition"],4)
        _,c=self.counted();self.assertEqual(c["transition"],0)
        self.writer.policy("DELETE",1)
        result,c=self.counted();self.assertEqual(c["transition"],4)
        self.unknown((result[0],result[1],result[3]),"support withdrawn or not visible")
        self.assertIsNone(self.facade._saved)
        self.matches(principal="admin",reader=admin)
        self.assertIsNone(admin._saved)

    def test_rollback_republish_and_verifier_reselection(self):
        old=self.publish("a");first=self.matches()
        new=self.publish("b");result,c=self.counted()
        self.assertEqual(c["transition"],4)
        self.assertEqual(result[0].view.epoch,2)
        self.assertEqual(self.writer.rollback(new,old).status,"COMMITTED")
        back,c=self.counted()
        self.assertEqual(c["transition"],4)
        self.assertEqual(back[0].outcome,first[0].outcome)
        self.assertEqual(back[0].view.epoch,3)
        self.assertNotEqual(back[0].view,first[0].view)
        self.writer.set_verifier("replay-v1")
        self.unknown(self.matches(),"unsupported verifier state")
        self.assertIsNone(self.facade._saved)

    def test_corrupt_history_body_wrong_tip_and_manifest(self):
        snapshot=self.publish("a");self.matches()
        self.unknown(self.matches(tip=GENESIS),"current raw cut not established")
        self.assertIsNone(self.facade._saved)
        self.matches()
        manifest,_=self.writer._committed_manifest(snapshot)
        body=self.writer.bodies/manifest["body"]
        body.write_bytes(b"corrupt")
        self.unknown(self.matches(),"corrupt derived body; rebuild from raw")
        self.assertIsNone(self.facade._saved)
        self.assertEqual(self.writer.rebuild(snapshot,self.tip).status,"COMMITTED")
        _,c=self.counted();self.assertEqual(c["transition"],4)
        with self.writer.db:
            original=self.writer.db.execute("SELECT digest FROM events WHERE n=2").fetchone()[0]
            self.writer.db.execute("UPDATE events SET digest=? WHERE n=2",("0"*64,))
        self.unknown(self.matches(),"raw tip or history unavailable; retry on a fresh reader")
        self.assertIsNone(self.facade._saved)
        with self.writer.db:
            self.writer.db.execute("UPDATE events SET digest=? WHERE n=2",(original,))
        _,c=self.counted();self.assertEqual(c["transition"],4)
        with self.writer.db:
            original=self.writer.db.execute("SELECT manifest FROM snapshots WHERE id=?",(snapshot,)).fetchone()[0]
            self.writer.db.execute("UPDATE snapshots SET manifest=? WHERE id=?",("{}",snapshot))
        self.unknown(self.matches(),"committed manifest does not match snapshot")
        self.assertIsNone(self.facade._saved)
        with self.writer.db:
            self.writer.db.execute("UPDATE snapshots SET manifest=? WHERE id=?",(original,snapshot))
        self.matches()

    def _assert_malformed_raw_view(self, snapshot, texts, compared, transitions):
        reason = "raw tip or history unavailable; retry on a fresh reader"
        for text in texts:
            self.assertEqual(self.writer.answer(snapshot, text, self.tip, PRINCIPAL),
                             Outcome("UNKNOWN", reason, snapshot))
            self.assertFalse(self.writer.db.in_transaction)

        real_open = single._open_reader
        observations = []

        @contextmanager
        def observed(path):
            with real_open(path) as view:
                trace = []
                view.db.set_trace_callback(trace.append)
                observations.append((view.db, trace))
                try:
                    yield view
                finally:
                    self.assertFalse(view.db.in_transaction)

        # Capture the three factories independently, including the single
        # calls inside expected(). Observe ROLLBACK and actual connection close.
        with (patch.object(single, "_open_reader", side_effect=observed),
              patch.object(batch, "_open_reader", side_effect=observed),
              patch.object(facade, "_open_reader", side_effect=observed)):
            got, counts = self.counted(texts)
            self.unknown(got, reason)
            self.assertEqual(counts["compare"], compared)
            for key in ("encode", "transition", "sha"):
                self.assertEqual(counts[key], transitions, key)
            self.assertIsNone(self.facade._saved)

            # Interleave invalid requests and repeat a valid query; a common
            # raw failure cannot turn the per-query errors into raw errors.
            mixed = (None, texts[0], "parent(a,c)") + texts[1:]
            bad_query = FollowAnswer(Outcome("UNKNOWN", "invalid query"))
            bad_raw = FollowAnswer(Outcome("UNKNOWN", reason))
            wanted = (bad_query, bad_raw, bad_query) + (bad_raw,) * (len(texts) - 1)
            self.assertEqual(self.matches(mixed), wanted)
            self.assertIsNone(self.facade._saved)

            reads = len(observations)
            self.unknown(self.matches(mixed, tip="bad"), "invalid caller pin or principal")
            self.assertEqual(len(observations), reads)
            self.assertIsNone(self.facade._saved)

        self.assertEqual(len(observations), 2 * (len(texts) + 2))
        self.assertEqual(len({id(db) for db, _ in observations}), len(observations))
        for db, trace in observations:
            self.assertEqual(trace[:2], ["BEGIN", "SELECT current, epoch FROM pointer"])
            self.assertEqual(trace.count(RAW_SQL), 1)
            self.assertEqual(trace[-1], "ROLLBACK")
            with self.assertRaises(sqlite3.ProgrammingError):
                db.execute("SELECT 1")
        self.assertFalse(self.writer.db.in_transaction)
        self.assertFalse(self.external.db.in_transaction)

    def test_malformed_middle_record_shape_clears_warm_prefix(self):
        snapshot = self.publish("a")
        baseline = self.matches()
        self.assertEqual(tuple(item.outcome for item in baseline), (
            Outcome("VERIFIED", "1,3", snapshot),
            Outcome("VERIFIED", "1", snapshot),
            Outcome("NOT_IN_SNAPSHOT", "absent at watermark 4", snapshot),
            Outcome("VERIFIED", "1,3", snapshot)))
        for text, answer in zip(VALID, baseline):
            self.assertEqual(self.writer.answer(snapshot, text, self.tip, PRINCIPAL),
                             answer.outcome)

        clean = tuple(self.writer.db.execute(RAW_SQL))
        n, payload, digest = clean[1]
        self.assertEqual(n, 2)
        record = json.loads(payload)
        missing = dict(record)
        del missing["source"]
        extra = dict(record, unexpected_field=0)
        same_size = "{}" + " " * (len(payload) - 2)
        self.assertEqual(len(same_size.encode()), len(payload.encode()))
        cases = (
            ("empty object", "{}"), ("list", "[]"), ("null", "null"),
            ("integer", "17"), ("bool", "true"), ("string", '"text"'),
            ("missing required", json.dumps(missing, sort_keys=True, separators=(",", ":"))),
            ("unknown field", json.dumps(extra, sort_keys=True, separators=(",", ":"))),
            ("same byte size", same_size))
        for name, bad in cases:
            with self.subTest(shape=name):
                self.assertIsNotNone(self.facade._saved)
                self.assertEqual(self.facade._saved.raw.rows, clean)
                try:
                    with self.writer.db:
                        self.writer.db.execute("UPDATE events SET payload=? WHERE n=2", (bad,))
                    # Keep n, digest, tail, published body and external pin
                    # unchanged. This is an intentionally malformed temp DB.
                    self.assertEqual(tuple(self.writer.db.execute(RAW_SQL)),
                                     clean[:1] + ((n, bad, digest),) + clean[2:])
                    self._assert_malformed_raw_view(snapshot, VALID, 2, 1)
                finally:
                    with self.writer.db:
                        self.writer.db.execute("UPDATE events SET payload=? WHERE n=2", (payload,))
                self.assertEqual(tuple(self.writer.db.execute(RAW_SQL)), clean)
                restored, counts = self.counted()
                self.assertEqual(restored, baseline)
                self.assertEqual(counts["transition"], len(clean))
                self.assertEqual(counts["compare"], 0)
                self.assertIsNotNone(self.facade._saved)

    def test_malformed_first_suffix_record_clears_warm_prefix(self):
        old = self.publish("a")
        self.matches()
        self.assertEqual((self.facade._saved.marker.snapshot,
                          len(self.facade._saved.raw.rows)), (old, 4))
        self.tip = self.writer.append(self.tip, (raw(("c", "d")), admit(("c", "d"), 5)))
        snapshot = self.publish("b")
        # Independent single/batch baseline only; do not advance the owned
        # facade to this publication before corrupting its first suffix.
        texts = ("ancestor(a,d)", Q, ABSENT, "ancestor(a,d)")
        baseline = self.expected(texts)
        self.assertEqual(tuple(item.outcome for item in baseline), (
            Outcome("VERIFIED", "1,3,5", snapshot),
            Outcome("VERIFIED", "1,3", snapshot),
            Outcome("NOT_IN_SNAPSHOT", "absent at watermark 6", snapshot),
            Outcome("VERIFIED", "1,3,5", snapshot)))
        self.assertEqual(self.facade._saved.marker.snapshot, old)
        clean = tuple(self.writer.db.execute(RAW_SQL))
        n, payload, digest = clean[4]
        self.assertEqual(n, 5)
        try:
            with self.writer.db:
                self.writer.db.execute("UPDATE events SET payload='[]' WHERE n=5")
            self.assertEqual(tuple(self.writer.db.execute(RAW_SQL)),
                             clean[:4] + ((n, "[]", digest),) + clean[5:])
            # Four exact cached rows, then a failed constructor before any
            # suffix encode/transition; even the old cache must be discarded.
            self._assert_malformed_raw_view(snapshot, texts, 4, 0)
        finally:
            with self.writer.db:
                self.writer.db.execute("UPDATE events SET payload=? WHERE n=5", (payload,))
        self.assertEqual(tuple(self.writer.db.execute(RAW_SQL)), clean)
        restored, counts = self.counted(texts)
        self.assertEqual(restored, baseline)
        self.assertEqual(counts["transition"], 6)
        self.assertEqual(counts["compare"], 0)
        restored, counts = self.counted(texts)
        self.assertEqual(restored, baseline)
        self.assertEqual(counts["transition"], 0)
        self.assertEqual(counts["compare"], 6)

    def test_malformed_record_blocks_raw_append_stage_rebuild_publish(self):
        old = self.publish("a")
        self.tip = self.writer.append(self.tip, (raw(("c", "d")), admit(("c", "d"), 5)))
        staged = self.writer.stage("pending", self.tip)
        self.assertEqual(staged.status, "STAGED")
        baseline_read = self.writer.ledger.read(self.tip)

        def image(store):
            # Fixed synthetic schema, ordered rows, exact TEXT bytes as BLOB.
            # No database journal byte-layout assertion: compare logical
            # persisted rows and actual immutable body file contents.
            sql = {
                "events": "SELECT n, CAST(payload AS BLOB), CAST(digest AS BLOB) FROM events ORDER BY n",
                "policy": "SELECT seq, CAST(kind AS BLOB), raw, CAST(value AS BLOB) FROM policy ORDER BY seq",
                "verifier": "SELECT seq, CAST(version AS BLOB) FROM verifier ORDER BY seq",
                "staged": "SELECT CAST(job AS BLOB), CAST(manifest AS BLOB), CAST(snapshot AS BLOB) FROM staged ORDER BY job",
                "snapshots": "SELECT CAST(id AS BLOB), CAST(manifest AS BLOB), epoch FROM snapshots ORDER BY id",
                "pointer": "SELECT k, CAST(current AS BLOB), epoch FROM pointer ORDER BY k",
                "pointer_log": "SELECT epoch, CAST(previous AS BLOB), CAST(current AS BLOB), CAST(cause AS BLOB) FROM pointer_log ORDER BY epoch",
            }
            result = {table: tuple(store.db.execute(query)) for table, query in sql.items()}
            result["bodies"] = tuple((p.name, p.read_bytes()) for p in sorted(store.bodies.iterdir()))
            self.assertFalse(store.db.in_transaction)
            return result

        clean = image(self.writer)
        self.assertEqual(image(self.external), clean)
        self.assertEqual(tuple(len(clean[k]) for k in (
            "events", "policy", "verifier", "staged", "snapshots", "pointer",
            "pointer_log", "bodies")), (6, 0, 1, 2, 1, 1, 1, 2))
        self.assertEqual(self.writer.current(), (old, 1))
        n, payload, digest = clean["events"][1]
        self.assertEqual(n, 2)
        damaged_rows = clean["events"][:1] + ((n, b"{}", digest),) + clean["events"][2:]
        damaged = dict(clean, events=damaged_rows)

        def unchanged():
            self.assertFalse(self.writer.db.in_transaction)
            self.assertFalse(self.external.db.in_transaction)
            self.assertEqual(image(self.writer), damaged)
            self.assertEqual(image(self.external), damaged)

        try:
            with self.writer.db:
                self.writer.db.execute("UPDATE events SET payload='{}' WHERE n=2")
            unchanged()
            for name, operation in (
                    ("read tip", lambda: self.writer.ledger.read(self.tip)),
                    ("read zero", lambda: self.writer.ledger.read(self.tip, 0)),
                    ("read old", lambda: self.writer.ledger.read(self.tip, 4)),
                    ("append ledger", lambda: self.writer.ledger.append(self.tip, (raw(("e", "f")),))),
                    ("append store", lambda: self.writer.append(self.tip, (raw(("e", "f")),))),
                    ("stage fresh", lambda: self.writer.stage("fresh", self.tip)),
                    ("rebuild pinned", lambda: self.writer.rebuild(old, self.tip))):
                with self.subTest(operation=name):
                    with self.assertRaisesRegex(ValueError, "^invalid record fields$"):
                        operation()
                    unchanged()
            self.assertEqual(self.writer.publish("pending", self.tip),
                             Outcome("REBASE_REQUIRED", "raw tip moved; re-pin and recheck"))
            unchanged()
            # Idempotent metadata responses are not current raw verification;
            # the correction must not alter their existing prior-job contract.
            self.assertEqual(self.writer.stage("pending", self.tip),
                             Outcome("STAGED", "resumed", staged.snapshot))
            unchanged()
            self.assertEqual(self.writer.publish("a", self.tip),
                             Outcome("COMMITTED", "already published", old))
            unchanged()
        finally:
            with self.writer.db:
                self.writer.db.execute("UPDATE events SET payload=? WHERE n=2", (payload.decode(),))
        self.assertEqual(image(self.writer), clean)
        self.assertEqual(image(self.external), clean)
        self.assertEqual(self.writer.ledger.read(self.tip), baseline_read)
        self.assertEqual(self.writer.publish("pending", self.tip),
                         Outcome("COMMITTED", "", staged.snapshot))
        self.assertEqual(self.writer.current(), (staged.snapshot, 2))
        pending_id = staged.snapshot.encode()
        pending_manifest = next(row[1] for row in clean["staged"] if row[0] == b"pending")
        committed = dict(clean,
                         snapshots=tuple(sorted(clean["snapshots"] + (
                             (pending_id, pending_manifest, 2),))),
                         pointer=((1, pending_id, 2),),
                         pointer_log=clean["pointer_log"] + (
                             (2, old.encode(), pending_id, b"publish pending"),))
        self.assertEqual(image(self.writer), committed)
        self.assertEqual(image(self.external), committed)
        answers = self.matches(("ancestor(a,d)", ABSENT))
        self.assertEqual(tuple(answer.outcome for answer in answers), (
            Outcome("VERIFIED", "1,3,5", staged.snapshot),
            Outcome("NOT_IN_SNAPSHOT", "absent at watermark 6", staged.snapshot)))

    def test_valid_record_program_type_errors_are_not_shape_errors(self):
        # These deliberate program faults use a valid canonical persisted row.
        # Only the constructor's invalid JSON argument shape is normalized.
        for owner, name in ((ledger, "Record"), (ledger.json, "loads"),
                            (ledger, "encode"), (ledger, "transition")):
            with self.subTest(fault=name), patch.object(
                    owner, name, side_effect=TypeError("injected program fault")):
                with self.assertRaisesRegex(TypeError, "^injected program fault$"):
                    self.writer.ledger._load(self.tip)
                with self.assertRaisesRegex(TypeError, "^injected program fault$"):
                    facade._replay_raw(self.writer.db, self.tip)
            self.assertFalse(self.writer.db.in_transaction)
        # Do not add a shape-classifier call to the healthy per-row path.
        with patch.object(ledger, "_invalid_record_fields",
                          side_effect=AssertionError("unexpected shape classifier")):
            expected = self.writer.ledger._load(self.tip)
            actual, _ = facade._replay_raw(self.writer.db, self.tip)
            self.assertEqual(actual, expected)
        self.assertFalse(self.writer.db.in_transaction)

    def test_writer_after_pointer_read_uses_old_view_then_new_suffix(self):
        self.publish("a")
        earlier=self.matches();old_tip=self.tip
        original=_SnapshotView.current
        moved=[]
        def current(reader):
            result=original(reader)  # first SELECT pins this reader's view
            if not moved:
                moved.append(result)
                self.tip=self.writer.append(self.tip,(raw(("c","d")),admit(("c","d"),5)))
                self.publish("writer-next")
            return result
        with patch.object(_SnapshotView,"current",side_effect=current,autospec=True):
            observed=self.follow(VALID,tip=old_tip)
        self.assertEqual(len(moved),1)
        self.assertEqual(observed,earlier)
        self.assertNotEqual(self.tip,old_tip)
        next_result,c=self.counted(("ancestor(a,d)",))
        self.assertEqual(next_result[0].outcome.detail,"1,3,5")
        self.assertEqual(c["transition"],2);self.assertEqual(c["compare"],4)

    def test_external_active_transaction_and_held_cursor_is_not_adopted(self):
        self.publish("a")
        self.external.db.execute("BEGIN")
        try:
            cursor=self.external.db.execute(RAW_SQL)
            first=cursor.fetchone()
            self.assertIsNotNone(first)
            self.matches()
            self.matches()
            self.assertTrue(self.external.db.in_transaction)
            remaining=cursor.fetchall()
            self.assertEqual([first[0]]+[r[0] for r in remaining],[1,2,3,4])
        finally:
            self.external.db.rollback()

    def test_owned_begin_rollback_close_faults_clear_and_close(self):
        self.publish("a");self.matches()
        real_open=single._open_reader
        class Fault:
            def __init__(self,db,mode):self.db,self.mode=db,mode
            def execute(self,sql,*args):
                if sql==self.mode:
                    raise sqlite3.OperationalError("fixture "+sql)
                return self.db.execute(sql,*args)
        for mode in ("BEGIN","ROLLBACK","close"):
            connections=[]
            @contextmanager
            def broken(path):
                with real_open(path) as view:
                    connections.append(view.db)
                    if mode!="close":view.db=Fault(view.db,mode)
                    yield view
                if mode=="close":raise sqlite3.OperationalError("fixture close")
            with patch.object(facade,"_open_reader",side_effect=broken):
                self.unknown(self.follow(),"fresh read view unavailable")
            self.assertIsNone(self.facade._saved)
            self.assertEqual(len(connections),1)
            with self.assertRaises(sqlite3.ProgrammingError):
                connections[0].execute("SELECT 1")
            _,c=self.counted();self.assertEqual(c["transition"],4)
        with patch.object(single.sqlite3,"connect",side_effect=sqlite3.OperationalError("no reader")):
            self.unknown(self.follow(),"fresh read view unavailable")
        self.assertIsNone(self.facade._saved)
