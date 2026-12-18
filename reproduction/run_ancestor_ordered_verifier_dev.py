"""Standalone synthetic controls; Python SnapshotStore remains authority."""
from contextlib import closing
from hashlib import sha1, sha256
import json
from pathlib import Path
import tempfile
from logistream.core import snapshot_txn as st
from reproduction.ancestor_closure_supervised_dev import allowed
from reproduction.ancestor_ordered_verifier_dev import Pin, compare, expected

PINS={
    "logistream/core/snapshot_txn.py":"1a71446c420f1d9aca6e89fa05bbadb2c111b2b9",
    "logistream/core/ledger.py":"9f14010df3ba46062fc5ba27c49ec015061a099c",
    "logistream/core/semantic_core.py":"48374f835b3554c767af78c69c5a308b1169def4",
    "reproduction/ancestor_closure_supervised_dev.py":"05fdb883f3f08d4f2818ba5bda81f2463f630a41",
}
ROWS=((1,"d","a"),(3,"a","b"),(5,"b","e"),(7,"d","c"),(9,"c","e"))

def oracle(rows, cap):
    vec=st.closure({i:("parent",x,y) for i,x,y in rows},cap)
    return None if vec is None else st._canon({"operator":st.OPERATOR,"facts":vec}).encode()

def fixture_report():
    full=expected(ROWS,95)
    assert full.work==95 and full.body==oracle(ROWS,95)
    assert expected(ROWS,94).status=="UNKNOWN" and expected(ROWS,96)==full
    obj=json.loads(full.body)
    slot=next(x for x in obj["facts"] if x[0]==["ancestor","d","e"])
    assert slot[1]==[1,3,5]
    slot[1]=[7,9]  # A real shorter d→c→e path, not this contract's first support.
    alt=st._canon(obj).encode()
    assert alt!=full.body
    assert expected(tuple(reversed(ROWS)),95).status=="OUT_OF_PROFILE"
    assert expected(ROWS+((9,"d","a"),),95).status=="OUT_OF_PROFILE"
    assert expected(ROWS,True).status=="OUT_OF_PROFILE" and expected((),-1).status=="BODY"
    return full.body,alt

def exhaustive_oracle():
    edges=[(i+1,x,y) for i,(x,y) in enumerate((x,y) for x in "abc" for y in "abc")]
    pairs=0
    for mask in range(1<<len(edges)):
        rows=tuple(edge for i,edge in enumerate(edges) if mask&(1<<i))
        result=expected(rows,99_999)
        assert result.status=="BODY" and type(result.work) is int
        for cap in (result.work-1,result.work,result.work+1):
            got=expected(rows,cap)
            old=oracle(rows,cap)
            assert (got.status=="BODY")==(old is not None)==allowed(rows,cap)
            assert got.body==old
            assert old==oracle(tuple(reversed(rows)),cap)
            pairs+=1
    # The raw IDs differ but the two observations denote the same edge:
    # minimum original ID 1 must win over raw ID 2.
    duplicate=((1,"a","b"),(2,"a","b"),(3,"b","a"))
    actual=expected(duplicate,1<<30)
    assert actual.body==oracle(duplicate,1<<30)
    facts=dict((tuple(k),v) for k,v in json.loads(actual.body)["facts"])
    assert facts["ancestor","a","a"]==[1,3] and facts["ancestor","a","b"]==[1]
    return pairs

def actual_pin(scratch, body, alternate):
    def state(s):
        return (tuple(s.db.iterdump()),tuple(sorted((p.name,p.read_bytes()) for p in s.bodies.iterdir())))
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        with closing(st.SnapshotStore(Path(tmp)/"main.sqlite")) as s, closing(st.SnapshotStore(Path(tmp)/"fork.sqlite")) as fork:
            def load(store, source):
                tip=st.GENESIS
                for rid,x,y in ROWS:
                    tip=store.append(tip,[st.raw((x,y),source=source,t=rid),st.admit((x,y),rid,t=rid+1)])
                return tip
            old=load(s,"fixed"); foreign=load(fork,"different synthetic source")
            assert old!=foreign
            stage=s.stage("anchor",old,95)
            assert stage.status=="STAGED"
            manifest,_,_,error=s._staged("anchor")
            assert error is None and manifest["watermark"]==10 and manifest["raw_tip"]==old
            assert s._check(manifest,old,body) and not s._check(manifest,old,alternate)
            assert s.publish("anchor",old).status=="COMMITTED"
            tip=s.append(old,[st.retract(("d","a"),1,t=11)])
            new_rows=tuple(row for row in ROWS if row[0]!=1)
            fresh=expected(new_rows,1<<30)
            assert fresh.body==oracle(new_rows,1<<30)
            for fact,support in json.loads(fresh.body)["facts"]:
                if fact==["ancestor","d","e"]:
                    assert support==[7,9]
                    break
            else:
                raise AssertionError("expected surviving proof")
            before=state(s)
            old_pin=Pin(tip,10,old)
            current_pin=Pin(tip,11,tip)
            controls={
                "fixed_old_pin":compare(s,old_pin,body,95),
                "shorter_old_witness":compare(s,old_pin,alternate,95),
                "below_old_cap":compare(s,old_pin,body,94),
                "new_scope_old_body":compare(s,current_pin,body,1<<30),
                "new_scope_new_body":compare(s,current_pin,fresh.body,1<<30),
                "old_tip_under_new_current":compare(s,Pin(old,10,old),body,95),
                "wrong_prefix":compare(s,Pin(tip,10,tip),body,95),
                "foreign_prefix":compare(s,Pin(tip,10,foreign),body,95),
                "malformed_prefix":compare(s,Pin(tip,10,"!"),body,95),
                "unavailable_watermark":compare(s,Pin(tip,12,tip),body,95),
                "malformed_watermark":compare(s,Pin(tip,True,tip),body,95),
                "non_bytes_candidate":compare(s,old_pin,bytearray(body),95),
            }
            assert tuple(controls.values())==("MATCH","MISMATCH","UNKNOWN","MISMATCH","MATCH",
                                             "UNBOUND","UNBOUND","UNBOUND","UNBOUND","UNBOUND","UNBOUND","MISMATCH"),controls
            assert s._check(manifest,tip,body)  # historical reproducibility
            assert s.answer(stage.snapshot,"ancestor(d,e)",tip).status=="UNKNOWN" # current withdrawal
            assert before==state(s)
            return controls

def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",action="store_true",required=True)
    parser.add_argument("--scratch",type=Path,required=True)
    args=parser.parse_args()
    if not __debug__:
        parser.error("requires assertions")
    root=Path(__file__).resolve().parents[1]
    for file,wanted in PINS.items():
        data=(root/file).read_bytes()
        assert sha1(f"blob {len(data)}\0".encode()+data).hexdigest()==wanted,file
    body,alternate=fixture_report()
    print(json.dumps({"anchor":{"work":95,"caps":[94,95,96],"first":[1,3,5],"shorter":[7,9],
                                "canonical_sha256":sha256(body).hexdigest(),"alternate_sha256":sha256(alternate).hexdigest()},
                      "graph_budget_pairs":exhaustive_oracle(),
                      "ledger_controls":actual_pin(args.scratch.resolve(strict=True),body,alternate)},sort_keys=True))
if __name__=="__main__":
    main()
