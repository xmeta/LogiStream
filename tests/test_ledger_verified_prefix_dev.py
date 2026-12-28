"""Finite signature/raw replay contrast; no production integration."""
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from logistream.core import ledger as native
from reproduction import ledger_verified_prefix_dev as prefix


SCOPE = "fixture/trusted/one-ledger"
GENESIS = sha256(b"parents-v1/abcdefgh").hexdigest()
SQL = "SELECT * FROM events ORDER BY n"
A = ("parent", "a", "b")
B = ("parent", "b", "c")
C = ("parent", "c", "d")


def row_record(raw, source, index, status="REPORTED", ref=0):
    return {"raw": raw, "source": source, "acquired": index,
            "status": status, "ref": ref}


# Hand-labelled raw ledger and independent expected live original row IDs.
# These expectations are not computed by native.transition or the candidate.
RECORDS = (
    row_record("parent(a,b)", "sensor", 1),
    row_record("parent(a,b)", "operator", 2, "ADMIT", 1),
    row_record("parent(b,c)", "sensor", 3, "OBSERVED"),
    row_record("parent(b,c)", "operator", 4, "ADMIT", 3),
    row_record("parent(a,b)", "operator", 5, "RETRACT", 1),
    row_record("parent(b,c)", "operator", 6, "EXPIRE", 3),
    row_record("parent(a,b)", "operator", 7, "ADMIT", 1),
    row_record("parent(b,c)", "operator", 8, "ADMIT", 3),
    row_record("parent(c,d)", "analyst", 9, "HYPOTHESIS"),
    row_record("parent(c,d)", "sensor", 10),
    row_record("parent(c,d)", "operator", 11, "ADMIT", 10),
    row_record("parent(c,d)", "analyst", 12, "REFUTED"),
)
ACTIVE = ({}, {}, {1: A}, {1: A}, {1: A, 3: B}, {3: B}, {},
          {1: A}, {1: A, 3: B}, {1: A, 3: B}, {1: A, 3: B},
          {1: A, 3: B, 10: C}, {1: A, 3: B, 10: C})


def raw_rows(records):
    # Independent byte construction from literal fixture dicts (not native.encode).
    rows, previous = [], GENESIS
    for i, record in enumerate(records, 1):
        body = json.dumps(record, sort_keys=True, separators=(",", ":"))
        previous = sha256((previous + body).encode()).hexdigest()
        rows.append((i, body, previous))
    return rows


def tip(rows):
    return rows[-1][2] if rows else GENESIS


def raw_bytes(rows):
    # Offered logical raw payload + digest bytes (not actual bytes compared
    # by a Python memcmp, SQLite page I/O or live allocation).
    return sum(len(payload.encode()) + len(digest.encode())
               for _, payload, digest in rows)


class FakeDB:
    """Read-only fixture cursor. Any extra SQL or txn operation is a failure."""
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.in_transaction = False
        self.executions = 0
        self.seen = []
        self.fail_at = None
        self.fail_execute = False

    def execute(self, statement):
        if statement != SQL:
            raise AssertionError("unexpected SQL")
        self.executions += 1
        if self.fail_execute:
            raise sqlite3.OperationalError("fixture execute failure")
        def scan():
            for i, row in enumerate(self.rows):
                if i == self.fail_at:
                    raise sqlite3.OperationalError("fixture cursor failure")
                self.seen.append(row)
                yield row
        return scan()

    def reset(self):
        self.executions = 0
        self.seen.clear()


def fake_ledger(rows=()):
    # Use actual native method, not a duplicate of its algorithm.
    owner = native.Ledger.__new__(native.Ledger)
    owner.db = FakeDB(rows)
    return owner


def count_call(call, owner):
    """Spies execute the actual functions. No timing, no monkeypatched result."""
    db = owner.db
    db.reset()
    compared, copies = [], []
    original_compare, original_copy = prefix._same_row, prefix._copy_records
    def compare(a, b):
        compared.append(b)
        return original_compare(a, b)
    def copy(events):
        copies.append(len(events))
        return original_copy(events)
    with (patch.object(native, "encode", wraps=native.encode) as enc,
          patch.object(native, "transition", wraps=native.transition) as trans,
          patch.object(native, "parse", wraps=native.parse) as parsed,
          patch.object(native, "sha256", wraps=native.sha256) as hashed,
          patch.object(native.json, "loads", wraps=native.json.loads) as decoded,
          patch.object(prefix, "_same_row", side_effect=compare),
          patch.object(prefix, "_copy_records", side_effect=copy)):
        result = call()
    return result, dict(selects=db.executions, rows=len(db.seen),
                        row_bytes=raw_bytes(db.seen),
                        comparisons=len(compared),
                        comparison_bytes=raw_bytes(compared),
                        encodes=enc.call_count, transitions=trans.call_count,
                        parses=parsed.call_count, hashes=hashed.call_count,
                        json_decodes=decoded.call_count, output_record_copies=sum(copies),
                        output_active_entries=len(result[1]))


def counted_pair(owner, reader, pin, version=None, scope=SCOPE):
    direct, d = count_call(lambda: owner._load(pin, version), owner)
    selected, s = count_call(lambda: reader.load(owner, pin, version, scope=scope), owner)
    if direct != selected:
        raise AssertionError("native difference")
    return selected, d, s


def workload_counts():
    # Three equally weighted 17-invocation series; baseline and trial have
    # the same rows, pin, output demand and error semantics in every call.
    records=[row_record("parent(a,b)","sensor",i) for i in range(1,33)]
    base=raw_rows(records)
    revised=[dict(r) for r in records];revised[0]["source"]="revised"
    alternate=raw_rows(revised)
    misses=[base];current=base
    for _ in range(8):
        misses.append(current[:16])
        current=alternate if current is base else base
        misses.append(current)
    streams={"append":[base[:n] for n in range(16,33)],
             "same_tip":[base]*17,"miss_rebuild":misses}
    summary={}
    for name,stream in streams.items():
        owner=fake_ledger()
        reader=prefix.VerifiedPrefixReplay(scope=SCOPE)
        direct,selected=Counter(),Counter()
        max_retained_raw=max_records=max_active=0
        for rows in stream:
            owner.db.rows=list(rows)
            result,d,s=counted_pair(owner,reader,tip(rows))
            direct.update(d);selected.update(s)
            saved=reader._prefix
            assert saved.rows==tuple(rows)
            max_retained_raw=max(max_retained_raw,raw_bytes(saved.rows))
            max_records=max(max_records,len(saved.events))
            max_active=max(max_active,len(saved.active))
            assert len(result[0])==len(rows)
        assert len(stream)==direct["selects"]==selected["selects"]==17
        assert direct["rows"]==selected["rows"]
        assert direct["row_bytes"]==selected["row_bytes"]
        summary[name]={"direct":dict(direct),"candidate":dict(selected),
                       "retained_raw_payload_digest_bytes_max":max_retained_raw,
                       "retained_records_max":max_records,"retained_active_max":max_active}
    return summary


class VerifiedPrefixReplayFakeTests(TestCase):
    def setUp(self):
        self.rows = raw_rows(RECORDS)
        self.owner = fake_ledger()
        self.reader = prefix.VerifiedPrefixReplay(scope=SCOPE)
        self.assertEqual(native.GENESIS, GENESIS)

    def load(self, rows, version=None, pin=None, scope=SCOPE):
        self.owner.db.rows = list(rows)
        return counted_pair(self.owner, self.reader, tip(rows) if pin is None else pin,
                            version, scope)

    def assert_oracle(self, result, version):
        events, active, digest = result
        self.assertEqual([vars(e) for e in events], list(RECORDS[:version]))
        self.assertEqual(active, ACTIVE[version])
        self.assertEqual(digest, tip(self.rows[:version]))
        self.assertTrue(all(type(e) is native.Record for e in events))

    def assert_work(self, stats, n, work, compared, output):
        self.assertEqual(stats["selects"], 1)
        self.assertEqual(stats["rows"], n)
        self.assertEqual(stats["comparisons"], compared)
        self.assertEqual(stats["output_record_copies"], output)
        for field in ("encodes", "transitions", "parses", "hashes", "json_decodes"):
            self.assertEqual(stats[field], work, field)

    def test_independent_oracle_every_prefix_and_repeat(self):
        for k in range(len(self.rows)+1):
            for turn in range(2):
                with self.subTest(length=k, turn=turn):
                    result, direct, selected = self.load(self.rows[:k])
                    self.assert_oracle(result,k)
                    self.assert_work(direct,k,k,0,0)
                    # Empty cache is full replay of zero or first raw row.
                    expected = 0 if turn or k == 0 else 1
                    reused = k if turn else max(k-1,0)
                    self.assert_work(selected,k,expected,reused,k)
                    self.assertEqual(selected["row_bytes"],direct["row_bytes"])
                    self.assertEqual(selected["comparison_bytes"],raw_bytes(self.rows[:reused]))
                    internal=self.reader._prefix
                    self.assertEqual(internal.rows,tuple(self.rows[:k]))
                    self.assertEqual(len(internal.events),k)
                    self.assertEqual(dict(internal.active),ACTIVE[k])
                    self.assertIs(internal.owner,self.owner)
                    self.assertIs(internal.db,self.owner.db)

    def test_historical_requires_current_tip_and_captures_suffix(self):
        self.load(self.rows[:4])
        result,d,s=self.load(self.rows[:8],version=6)
        self.assert_oracle(result,6)
        self.assert_work(d,8,8,0,0)
        self.assert_work(s,8,4,4,6)
        self.assertEqual(self.reader._prefix.tip,tip(self.rows[:8]))
        # At/below saved cut (including zero) must replay everything.
        for k in (0,1,4,8):
            result,_,s=self.load(self.rows[:8],version=k)
            self.assert_oracle(result,k)
            self.assert_work(s,8,8,0,k)
        result,_,s=self.load(self.rows,version=10)
        self.assert_oracle(result,10);self.assert_work(s,12,4,8,10)
        # No historical choice is allowed to hide a corrupt tail or wrong pin.
        self.assert_bad(self.rows, tip(self.rows[:8]), version=0)
        self.load(self.rows)
        damaged=list(self.rows);n,p,d=damaged[-1];damaged[-1]=(n,p,"0"*64)
        self.assert_bad(damaged,tip(self.rows),version=1)
        self.load(self.rows)
        self.assert_bad(self.rows,tip(self.rows),version=13)

    def assert_bad(self, rows, pin, *, version=None, error=None):
        self.owner.db.rows=list(rows)
        self.owner.db.reset()
        with self.assertRaises(Exception) as direct:
            self.owner._load(pin,version)
        direct_selects=self.owner.db.executions
        self.owner.db.reset()
        with self.assertRaises(type(direct.exception)) as selected:
            self.reader.load(self.owner,pin,version,scope=SCOPE)
        self.assertIs(type(selected.exception),type(direct.exception))
        self.assertEqual(str(selected.exception),str(direct.exception))
        if error is not None:
            self.assertIn(error,str(selected.exception))
        self.assertEqual(self.owner.db.executions,direct_selects)
        self.assertEqual(direct_selects,0 if type(version) not in (int,type(None))
                         or (type(version) is int and version<0) else 1)
        self.assertIsNone(self.reader._prefix)

    def test_tampering_gap_duplicate_noncanonical_and_failure_discard(self):
        base=self.rows[:8]
        for label, changed, error in (
            ("old payload unchanged tail", [(1,base[0][1].replace("sensor","other"),base[0][2])]+base[1:], "corrupt event"),
            ("old digest unchanged tail", [(1,base[0][1],"a"*64)]+base[1:], "corrupt event"),
            ("prefix mid payload", base[:3]+[(4,base[3][1].replace("operator","other"),base[3][2])]+base[4:], "corrupt event"),
            ("wrong suffix digest", base[:-1]+[(8,base[-1][1],"0"*64)], "corrupt event"),
            ("gap", base[:3]+base[4:], "invalid history"),
            ("duplicate n", base[:4]+[base[3]]+base[4:], "invalid history"),
            ("payload bytes", [(1,base[0][1].encode(),base[0][2])]+base[1:], "invalid history"),
            ("digest bytes", [(1,base[0][1],base[0][2].encode())]+base[1:], "corrupt event"),
            ("too long", [(1," "*4097,base[0][2])]+base[1:], "invalid history"),
            ("noncanonical valid JSON", [(1,base[0][1]+" ",sha256((GENESIS+base[0][1]+" ").encode()).hexdigest())]+base[1:], "corrupt event"),
            ("duplicate JSON member", [(1,base[0][1].replace('"ref":0','"ref":0,"ref":0'),base[0][2])]+base[1:], "corrupt event"),
        ):
            with self.subTest(label=label):
                self.load(base)
                self.assert_bad(changed,tip(base),error=error)
                _,_,work=self.load(base)
                self.assert_work(work,len(base),len(base),0,len(base))
        for p in ("{", "{}", " "*4095+"0"):
            self.load(base)
            self.assert_bad([(1,p,"a"*64)],"a"*64)
        self.load(base)
        self.assert_bad(base,"0"*64,error="unexpected tip")

    def test_valid_rewrites_shrink_rollback_and_current_tip_mismatch(self):
        old=self.rows[:8]
        self.load(old)
        changed=[dict(r) for r in RECORDS[:8]]
        changed[5]["source"]="another operator"
        alternate=raw_rows(changed)
        result,d,s=self.load(alternate)
        self.assertEqual([vars(e) for e in result[0]],changed)
        self.assertEqual(result[1],ACTIVE[8])
        self.assertNotEqual(tip(alternate),tip(old))
        self.assert_work(s,8,8,6,8) # five exact, sixth changed.
        self.assertEqual(s["row_bytes"],d["row_bytes"])
        # Valid short log must rebuild; even matching remaining rows cannot
        # inherit old active state or the old longer tip.
        result,_,s=self.load(alternate[:5])
        self.assertEqual(result[1],ACTIVE[5]);self.assert_work(s,5,5,5,5)
        self.assert_bad(alternate[:4],tip(alternate),error="unexpected tip")
        _,_,s=self.load(old)
        self.assert_work(s,8,8,0,8)
        # Same logical raw row number but a different admitted proposition.
        replacement=[row_record("parent(d,e)","sensor",1),
                     row_record("parent(d,e)","operator",2,"ADMIT",1)]
        result,_,s=self.load(raw_rows(replacement))
        self.assertEqual(result[1],{1:("parent","d","e")})
        self.assert_work(s,2,2,1,2)
        result,_,s=self.load([])
        self.assertEqual(result,([],{},GENESIS));self.assert_work(s,0,0,0,0)

    def test_invalid_transition_and_capacity_and_exact_rows(self):
        base=self.rows[:4]
        for record in (
            row_record("parent(a,b)","operator",5,"ADMIT",1),
            row_record("parent(a,b)","operator",5,"RETRACT",3),
            row_record("parent(a,b)","operator",5,"EXPIRE",99),
            row_record("parent(a,b)","operator",5,"OBSERVED",1),
            row_record("parent(a,b)","",5),
            row_record("parent(a,b)","sensor",True),
            row_record("parent(z,b)","sensor",5),
            row_record("parent(a,b)","sensor",5,"OTHER"),
        ):
            self.load(base)
            bad=raw_rows(RECORDS[:4]+(record,))
            self.assert_bad(bad,tip(bad))
        max_rows=raw_rows([row_record("parent(a,b)","sensor",i) for i in range(128)])
        result,_,s=self.load(max_rows)
        self.assert_work(s,128,128,0,128)
        self.assertEqual(len(result[0]),native.MAX_EVENTS)
        _,_,s=self.load(max_rows)
        self.assert_work(s,128,0,128,128)
        over=raw_rows([row_record("parent(a,b)","sensor",i) for i in range(129)])
        self.assert_bad(over,tip(over),error="record limit")
        self.assertEqual(len(self.owner.db.seen),129)
        # Native intentionally uses n equality, not exact type. A fake
        # permissively-equal float is not cached, yet native output is matched.
        permissive=[(1.0,*base[0][1:])]
        _,_,s=self.load(permissive)
        self.assert_work(s,1,1,0,1);self.assertIsNone(self.reader._prefix)

    def test_scope_owner_connection_transaction_and_invalid_versions(self):
        base=self.rows[:4]
        self.load(base)
        for scope in ("different",None,42):
            _,_,s=self.load(base,scope=scope)
            self.assert_work(s,4,4,0,4);self.assertIsNone(self.reader._prefix)
            self.load(base)
        # Another ledger / another connection never shares an earlier prefix.
        other=fake_ledger(base)
        _,_,s=counted_pair(other,self.reader,tip(base))
        self.assert_work(s,4,4,0,4)
        self.assertIs(self.reader._prefix.owner,other)
        self.owner.db=other.db
        _,_,s=counted_pair(self.owner,self.reader,tip(base))
        self.assert_work(s,4,4,0,4)
        self.owner.db=FakeDB(base)
        _,_,s=counted_pair(self.owner,self.reader,tip(base))
        self.assert_work(s,4,4,0,4)
        self.owner.db.in_transaction=True
        _,_,s=self.load(base)
        self.assert_work(s,4,4,0,4);self.assertIsNone(self.reader._prefix)
        self.assertTrue(self.owner.db.in_transaction)
        self.owner.db.in_transaction=False
        self.load(base)
        for version in (True,-1,1.0,"1"):
            self.assert_bad(base,tip(base),version=version,error="bad version")
            _,_,s=self.load(base);self.assert_work(s,4,4,0,4)

    def test_cursor_failures_and_previous_result_not_authority(self):
        base=self.rows[:8]
        self.load(base)
        for mode in ("execute","cursor"):
            self.owner.db.fail_execute=mode=="execute"
            self.owner.db.fail_at=3 if mode=="cursor" else None
            self.assert_bad(base,tip(base),error="fixture")
            self.owner.db.fail_execute=False;self.owner.db.fail_at=None
            _,_,s=self.load(base);self.assert_work(s,8,8,0,8)
        result,_,_=self.load(base)
        # Mutating the returned list/dict or even its frozen Record by
        # bypassing dataclass guards cannot change retained content.
        object.__setattr__(result[0][0],"raw","parent(g,h)")
        result[0].clear();result[1].clear()
        fresh,_,s=self.load(base)
        self.assert_oracle(fresh,8);self.assert_work(s,8,0,8,8)

    def test_append_stream_and_retention_counts(self):
        records=[row_record("parent(a,b)","sensor",i) for i in range(1,33)]
        rows=raw_rows(records)
        direct=Counter();selected=Counter();max_raw=0
        for length in range(16,33):
            result,d,s=self.load(rows[:length])
            self.assertEqual([vars(e) for e in result[0]],records[:length])
            self.assertEqual(result[1],{})
            self.assert_work(d,length,length,0,0)
            self.assert_work(s,length,16 if length==16 else 1,
                             0 if length==16 else length-1,length)
            self.assertEqual(d["row_bytes"],s["row_bytes"])
            self.assertEqual(s["comparison_bytes"],raw_bytes(rows[:length-1]) if length>16 else 0)
            direct.update(d);selected.update(s)
            saved=self.reader._prefix
            max_raw=max(max_raw,raw_bytes(saved.rows))
            self.assertLessEqual(len(saved.rows),128)
            self.assertLessEqual(raw_bytes(saved.rows),128*(4096+64))
            self.assertEqual(len(saved.events),length)
        self.assertEqual((direct["rows"],selected["rows"]),(408,408))
        self.assertEqual((direct["transitions"],selected["transitions"]),(408,32))
        self.assertEqual(selected["comparisons"],376)
        self.assertEqual(selected["output_record_copies"],408)
        self.assertEqual(max_raw,raw_bytes(rows))
        # Same count repeated vs rollback and valid fork forced miss.
        for _ in range(4):
            _,_,s=self.load(rows)
            self.assert_work(s,32,0,32,32)
        for length in (16,8,4,2):
            _,_,s=self.load(rows[:length])
            self.assert_work(s,length,length,length,length)
            rewritten=[dict(r) for r in records[:length]]
            rewritten[0]["source"]="revised"
            _,_,s=self.load(raw_rows(rewritten))
            self.assert_work(s,length,length,1,length)
            _,_,s=self.load(rows[:length])
            self.assert_work(s,length,length,1,length)


    def test_independent_historical_grid_all_cuts(self):
        for length in range(len(self.rows)+1):
            for cut in range(length+1):
                with self.subTest(length=length,cut=cut):
                    self.reader=prefix.VerifiedPrefixReplay(scope=SCOPE)
                    # Retain half before the later request to exercise both
                    # historical full and in-suffix cut paths.
                    self.load(self.rows[:length//2])
                    result,_,_=self.load(self.rows[:length],version=cut)
                    self.assert_oracle(result,cut)
                    self.assertEqual(self.reader._prefix.tip,tip(self.rows[:length]))

    def test_balanced_workload_counts(self):
        summary=workload_counts()
        for name,rows,work,compared in (("append",408,32,376),
                                        ("same_tip",544,32,512),
                                        ("miss_rebuild",416,416,136)):
            s=summary[name];d,c=s["direct"],s["candidate"]
            self.assertEqual((d["rows"],c["rows"]),(rows,rows))
            for key in ("encodes","transitions","hashes","parses","json_decodes"):
                self.assertEqual(d[key],rows)
                self.assertEqual(c[key],work)
            self.assertEqual(c["comparisons"],compared)
            self.assertEqual(c["output_record_copies"],rows)
            self.assertEqual(d["output_record_copies"],0)


    def test_capacity_max_live_and_unicode_bound(self):
        # 64 reported+admit pairs = 128 rows and 64 distinct active refs.
        # All sources are exactly 128 UTF-8 bytes (JSON ASCII escaping).
        records=[]
        for i in range(1,129,2):
            records.append(row_record("parent(a,b)","é"*64,i))
            records.append(row_record("parent(a,b)","é"*64,i+1,"ADMIT",i))
        rows=raw_rows(records)
        self.assertTrue(all(len(r[1])==len(r[1].encode())<=4096 for r in rows))
        result,_,s=self.load(rows)
        self.assert_work(s,128,128,0,128)
        expected={i:A for i in range(1,129,2)}
        self.assertEqual(result[1],expected)
        saved=self.reader._prefix
        self.assertEqual(len(saved.rows),128)
        self.assertEqual(len(saved.active),64)
        self.assertEqual(raw_bytes(saved.rows),raw_bytes(rows))
        self.assertLessEqual(raw_bytes(saved.rows),128*(4096+64))
        result,_,s=self.load(rows)
        self.assert_work(s,128,0,128,128)
        result[1][1]=B
        again,_,_=self.load(rows)
        self.assertEqual(again[1],expected)
        too_long=raw_rows([row_record("parent(a,b)","é"*65,1)])
        self.assert_bad(too_long,tip(too_long),error="record limit")

class VerifiedPrefixReplaySQLiteTests(TestCase):
    # Actual SQLite tests require a separate explicitly authorized test
    # environment; a synthetic fake cursor test does not count as this run.
    def test_native_sqlite_replay_tamper_and_transactions(self):
        owner=native.Ledger(":memory:");self.addCleanup(owner.close)
        reader=prefix.VerifiedPrefixReplay(scope=SCOPE)
        pin=owner.append(GENESIS,[native.Record(**r) for r in RECORDS[:4]])
        statements=[]
        owner.db.set_trace_callback(statements.append)
        self.assertEqual(reader.load(owner,pin,scope=SCOPE),owner._load(pin))
        statements.clear()
        pin=owner.append(pin,[native.Record(**r) for r in RECORDS[4:8]])
        statements.clear()
        with patch.object(native,"transition",wraps=native.transition) as tr:
            result=reader.load(owner,pin,6,scope=SCOPE)
        self.assertEqual(tr.call_count,4)
        self.assertEqual(statements,[SQL])
        self.assertEqual(result,owner._load(pin,6))
        owner.db.execute("BEGIN")
        self.assertTrue(owner.db.in_transaction)
        with patch.object(native,"transition",wraps=native.transition) as tr:
            self.assertEqual(reader.load(owner,pin,scope=SCOPE)[1],ACTIVE[8])
        self.assertEqual(tr.call_count,8)
        self.assertTrue(owner.db.in_transaction);self.assertIsNone(reader._prefix)
        owner.db.rollback()
        reader.load(owner,pin,scope=SCOPE)
        owner.db.execute("UPDATE events SET payload='{}' WHERE n=1")
        owner.db.commit()
        with self.assertRaisesRegex(ValueError, "invalid record fields"):
            reader.load(owner,pin,scope=SCOPE)
        self.assertIsNone(reader._prefix)

    def test_two_connections_active_read_view_and_new_tip(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/"history.sqlite"
            writer=native.Ledger(path)
            try:
                writer.db.execute("PRAGMA journal_mode=WAL").fetchone()
                pin=writer.append(GENESIS,[native.Record(**r) for r in RECORDS[:4]])
                ro=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,isolation_level=None)
                try:
                    owner=native.Ledger.__new__(native.Ledger);owner.db=ro
                    reader=prefix.VerifiedPrefixReplay(scope=SCOPE)
                    reader.load(owner,pin,scope=SCOPE)
                    ro.execute("BEGIN")
                    ro.execute("SELECT count(*) FROM events").fetchone()
                    newer=writer.append(pin,[native.Record(**r) for r in RECORDS[4:8]])
                    self.assertEqual(reader.load(owner,pin,scope=SCOPE)[1],ACTIVE[4])
                    self.assertTrue(ro.in_transaction);self.assertIsNone(reader._prefix)
                    with self.assertRaisesRegex(ValueError,"unexpected tip"):
                        reader.load(owner,newer,scope=SCOPE)
                    self.assertTrue(ro.in_transaction)
                    ro.rollback()
                    self.assertEqual(reader.load(owner,newer,scope=SCOPE)[1],ACTIVE[8])
                finally:
                    ro.close()
            finally:
                writer.close()
