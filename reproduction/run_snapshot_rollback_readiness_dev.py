"""Opt-in synthetic diagnostic: pointer selection is not body readability."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from logistream.core import ledger as ld
from logistream.core import snapshot_txn as st

f = json.loads("{\"id\":\"n99-rollback-target-readiness-fixed-v1\",\"inputs\":[{\"source\":\"fixture_a\",\"atom\":[\"a\",\"b\"],\"admit_raw_id\":1,\"raw_time\":1,\"admit_time\":2},{\"source\":\"fixture_b\",\"atom\":[\"b\",\"c\"],\"admit_raw_id\":3,\"raw_time\":3,\"admit_time\":4}],\"common\":\"ancestor(a,b)\",\"new_only\":\"ancestor(a,c)\",\"cases\":[\"intact\",\"absent\",\"same_json_wrong_digest\"],\"expected\":{\"intact\":[\"VERIFIED\",\"COMMITTED\",\"VERIFIED\"],\"absent\":[\"UNKNOWN\",\"COMMITTED\",\"VERIFIED\"],\"same_json_wrong_digest\":[\"UNKNOWN\",\"COMMITTED\",\"VERIFIED\"]},\"boundary\":\"exact production reference module logic, disposable SQLite in RAM and deterministic fake filesystem, not disk/durability/current authorization\"}")


def body_files(store):
    return {p.name: p.read_bytes() for p in store.bodies.iterdir() if p.is_file()}


def commit(store,job,tip):
    staged=store.stage(job,tip)
    assert staged.status=="STAGED" and staged.detail=="",staged
    done=store.publish(job,tip)
    assert done==st.Outcome("COMMITTED","",staged.snapshot),done
    return done.snapshot

def rows(store,table):
    assert table in ("events","snapshot", "snapshots","pointer_log","policy","staged")
    return store.db.execute("SELECT * FROM "+table+" ORDER BY 1").fetchall()

def rec(o):
    return {"status":o.status,"detail":o.detail,"snapshot":o.snapshot}

def run(root, case):
    with closing(st.SnapshotStore(root / "synthetic.sqlite")) as s:
        tip=ld.GENESIS
        pins=[]
        for name,row in zip(("old","new"),f["inputs"]):
            a=tuple(row["atom"])
            tip=s.append(tip,[st.raw(a,source=row["source"],t=row["raw_time"]),
                              st.admit(a,row["admit_raw_id"],t=row["admit_time"])])
            pins.append(commit(s,name,tip))
        old,new=pins
        assert old!=new and s.current()==(new,2)
        oldm,err1=s._committed_manifest(old); newm,err2=s._committed_manifest(new)
        assert not err1 and not err2 and oldm["watermark"]==2 and newm["watermark"]==4
        assert oldm["body"]!=newm["body"]
        assert oldm["raw_ids"]==[1] and newm["raw_ids"]==[1,3]
        _,raw_records,ldtip=s.ledger.read(tip)
        assert ldtip==tip and len(raw_records)==4
        state0={k:rows(s,k) for k in ("events","snapshots","policy","staged")}
        pointer_history0=rows(s,"pointer_log")
        files0=body_files(s)
        common,new_only=f["common"],f["new_only"]
        same=st.Outcome("VERIFIED","1",new)
        assert s.answer(new,common,tip)==same
        assert s.answer(new,new_only,tip)==st.Outcome("VERIFIED","1,3",new)
        assert s.answer(old,common,tip)==st.Outcome("VERIFIED","1",old)
        path=s.bodies/oldm["body"]
        if case=="absent":
            path.unlink()
        if case=="same_json_wrong_digest":
            path.write_bytes(files0[path.name]+b"\n")
            assert json.loads(path.read_bytes())==json.loads(files0[path.name])
            assert sha256(path.read_bytes()).hexdigest()!=oldm["body"]
        assert s._committed_manifest(old)==(oldm,None)
        assert s.answer(new,common,tip)==same
        before_probe = body_files(s)
        pretarget=s.answer(old,common,tip)
        assert s.current()==(new,2) and rows(s,"pointer_log")==pointer_history0
        assert body_files(s)==before_probe and all(rows(s,k)==v for k,v in state0.items())
        assert pretarget.status==f["expected"][case][0]
        result=s.rollback(new,old)
        assert s.current()==(old,3)
        assert result==st.Outcome("COMMITTED","rollback",old)
        assert result.status==f["expected"][case][1]
        assert rows(s,"pointer_log")==pointer_history0+[(3,new,old,"rollback")]
        for k,expected in state0.items(): assert rows(s,k)==expected
        unavailable=st.Outcome("UNKNOWN","corrupt derived body; rebuild from raw",old)
        current=s.answer(s.current()[0],common,tip)
        assert current==pretarget
        read_after=s.answer(old,new_only,tip)
        if case=="intact":
            assert current==st.Outcome("VERIFIED","1",old)
            assert read_after==st.Outcome("NOT_IN_SNAPSHOT","absent at watermark 2",old)
        else:
            assert current==unavailable and read_after==unavailable
        assert s.answer(new,common,tip)==same
        assert s.answer(new,new_only,tip)==st.Outcome("VERIFIED","1,3",new)
        assert body_files(s)==before_probe
        rebuild=s.rebuild(old,tip)
        assert rebuild==st.Outcome("COMMITTED","rebuilt",old)
        assert s.current()==(old,3) and body_files(s)==files0
        recovered=s.answer(s.current()[0],common,tip)
        assert recovered.status==f["expected"][case][2]
        assert recovered==st.Outcome("VERIFIED","1",old)
        assert s.answer(old,new_only,tip)==st.Outcome("NOT_IN_SNAPSHOT","absent at watermark 2",old)
        assert s.answer(new,new_only,tip)==st.Outcome("VERIFIED","1,3",new)
        for k,expected in state0.items(): assert rows(s,k)==expected
        assert rows(s,"pointer_log")==pointer_history0+[(3,new,old,"rollback")]
        return {"case":case,"input_tip":tip,"pre_current":[new,2],"target_before":rec(pretarget),
                "rollback":rec(result),"post_current":[old,3],"post_current_common":rec(current),
                "post_current_new_only":rec(read_after),"explicit_new_preserved":True,
                "rebuild":rec(rebuild),"post_rebuild":rec(recovered),
                "raw_and_manifests_unchanged":True,"post_rebuild_additional_pointer_changes":0,
                "body_ids":{"old":oldm["body"],"new":newm["body"]}}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("this diagnostic requires assertions")
    with TemporaryDirectory(dir=args.scratch.resolve(strict=True)) as scratch:
        reports = []
        for case in f["cases"]:
            root = Path(scratch) / case
            root.mkdir()
            reports.append(run(root, case))
    assert len({(r["input_tip"], r["post_current"][0], r["pre_current"][0]) for r in reports}) == 1
    print(json.dumps({"cases": reports, "backend": "disposable file SQLite and real derived files"},
                     sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
