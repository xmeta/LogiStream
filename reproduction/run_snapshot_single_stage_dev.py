"""Private #99 exact-pinned single generation seam, default state unchanged."""
import ast
from collections import Counter
from contextlib import closing
from hashlib import file_digest, sha1
import argparse, json, os, pathlib, re, sys, tempfile
from logistream.core import snapshot_txn as st
from reproduction import ancestor_closure_supervised_dev as dev

def compile_stage(src):
    original=ast.parse(src)
    cls=next(x for x in original.body if isinstance(x,ast.ClassDef) and x.name=="SnapshotStore")
    node=next(x for x in cls.body if isinstance(x,ast.FunctionDef) and x.name=="stage")
    nodes=node.body
    lo=next(i for i,x in enumerate(nodes) if ast.unparse(x)=="payload = closure(active, budget)")
    hi=next(i for i,x in enumerate(nodes) if ast.unparse(x)=="self._write_body(body_digest, body)")
    if (ast.unparse(nodes[lo-1])!="events, active, digest = self.ledger._load(tip)"
        or [ast.unparse(n).split(" = ",1)[0] for n in nodes[lo+2:hi-1]]
            !=["body","body_digest","raw_ids","manifest","manifest['checks']"]
        or not ast.unparse(nodes[hi-1]).startswith("if not manifest['checks']['replay']:")):
        raise ValueError("unexpected canonical candidate generation/check seam")
    legacy=ast.unparse(ast.Module(body=nodes[lo:hi],type_ignores=[]))
    build="\n".join(line for line in legacy[legacy.index("body_digest = "):].splitlines() if not line.startswith("raw_ids = "))
    from textwrap import indent
    repl="body = self._proposal.dev_body(active, budget)\nif body is not None:\n    raw_ids = sorted(active)\n"+indent(build[:build.index("\nif not manifest")],"    ")
    repl+="\n    if not manifest['checks']['replay']:\n        self._proposal.events['wrong_body'] += 1\n        body = None\nif body is None:\n"+indent(legacy,"    ")
    new=ast.parse(repl).body
    node.body=nodes[:lo]+new+nodes[hi:]
    isolated=dict(vars(st))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),"<isolated pinned stage>","exec"),isolated)
    return isolated["stage"]

class Provider:
    def __init__(self, executable):
        self.executable=executable
        self.events=Counter()
    def dev_body(self, active, cap):
        self.events["entered"]+=1
        if self.executable is None:
            return None
        if any(type(v) is not tuple or len(v)!=3 or v[0]!="parent" for v in active.values()):
            return None
        projection=tuple((i,x,y) for i,(_,x,y) in sorted(active.items()))
        verdict=dev.allowed(projection,cap)
        self.events["cap_"+str(verdict)]+=1
        if verdict is not True:
            return None
        payload=("|".join([str(cap),*(f"{i}:{x.encode().hex()}:{y.encode().hex()}" for i,x,y in projection)])+"\n").encode("ascii")
        self.events["capture"]+=1
        response=dev.capture(self.executable,b"LS99REQ1"+len(payload).to_bytes(4,"big")+payload)
        if response is None or len(response)<14 or not response.startswith(b"LS99BODY1B"):
            return None
        body=response[14:]
        return body if 0<len(body)<=28000 and int.from_bytes(response[10:14],"big")==len(body) else None


def state(s):
    tables=("events","policy","verifier","staged","snapshots","pointer","pointer_log")
    return ([s.db.execute("SELECT * FROM "+t+" ORDER BY 1").fetchall() for t in tables],
            {p.name:p.read_bytes() for p in s.bodies.iterdir()})

def outcome(fn,*a):
    try:
        return repr(fn(*a))
    except (ValueError,TypeError) as e:
        return type(e).__name__+":"+str(e)

def run(root,tag,exe,cap,mode="fresh",pairs=(("a","b"),("b","c"))):
    counters=Counter()
    actual_popen=dev.subprocess.Popen
    closure_code=st.closure.__code__
    check_code=st.SnapshotStore._check.__code__
    class Popen(actual_popen):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw)
            counters["launched"]+=1
            children.append(self)
    children=[]
    def observer(frame,event,arg):
        if event=="call" and frame.f_code is closure_code:
            counters["replay" if frame.f_back.f_code is check_code else "legacy"]+=1
    with closing(st.SnapshotStore(root/(tag+"-base.db"))) as base, closing(PrivateStage(root/(tag+"-shadow.db"))) as shadow:
        def initialize(s):
            tip=st.GENESIS
            for j,(x,y) in enumerate(pairs):
                t=j*2+1
                tip=s.append(tip,[st.raw((x,y),source="fixture",t=t),st.admit((x,y),t,t=t+1)])
            if mode=="resume":
                assert st.SnapshotStore.stage(s,"fixed",tip).status=="STAGED"
            return tip
        a,b=initialize(base),initialize(shadow)
        assert a==b and state(base)==state(shadow)
        args=("!"*65 if mode=="bad_job" else "fixed", "0"*64 if mode in {"resume","bad_tip","bad_job"} else a,cap)
        baseline=outcome(base.stage,*args)
        shadow._proposal=Provider(exe)
        dev.subprocess.Popen=Popen
        try:
            sys.setprofile(observer)
            trial=outcome(shadow.stage,*args)
        finally:
            sys.setprofile(None)
            dev.subprocess.Popen=actual_popen
        assert trial==baseline and state(base)==state(shadow),(tag,baseline,trial)
        assert all(ch.poll() is not None for ch in children)
        return dict(case=tag,outcome=trial,legacy=counters["legacy"],replay=counters["replay"],actual_launch=counters["launched"],rc=[ch.returncode for ch in children],events=dict(shadow._proposal.events),logical_rows_and_body_files_equal=True)

def lineage(exe,scratch):
    from hashlib import sha256
    checks=Counter()
    original=st.SnapshotStore
    old_profile=sys.getprofile()
    popen=dev.subprocess.Popen
    children=[]
    class Popen(popen):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw)
            children.append(self)
    tracked={original._check.__code__:"check", original._write_body.__code__:"write_body",
             original._body.__code__:"read_body", st.closure.__code__:"closure",
             dev.capture.__code__:"capture"}
    def watch(frame,event,arg):
        if event=="call" and frame.f_code in tracked:
            label=tracked[frame.f_code]
            if label=="closure":
                label={"_check":"proof_replay","rebuild":"rebuild_closure"}.get(frame.f_back.f_code.co_name,"generation")
            checks[label]+=1
    def measure(f,*args):
        checks.clear()
        i=len(children)
        dev.subprocess.Popen=Popen
        try:
            sys.setprofile(watch)
            answer=f(*args)
        finally:
            sys.setprofile(old_profile)
            dev.subprocess.Popen=popen
        assert all(p.poll() is not None for p in children[i:])
        return answer,dict(checks),[p.returncode for p in children[i:]]
    with tempfile.TemporaryDirectory(dir=scratch) as out:
        root=pathlib.Path(out)
        wrong=root/"wrong"
        payload=b'{"facts":[],"operator":"ancestor-closure-v1"}'
        frame=b"LS99BODY1B"+len(payload).to_bytes(4,"big")+payload
        wrong.write_text("#!"+sys.executable+"\nimport sys\nsys.stdin.buffer.read()\nsys.stdout.buffer.write("+repr(frame)+")\n")
        wrong.chmod(0o700)
        with closing(original(root/"baseline.sqlite")) as a, closing(PrivateStage(root/"private.sqlite")) as b:
            b._proposal=Provider(exe)
            trace=[]
            def same(operation, *args):
                x,l,rx=measure(getattr(a,operation),*args)
                y,r,ry=measure(getattr(b,operation),*args)
                assert x==y and state(a)==state(b),(operation,x,y)
                assert not rx
                receipt={"op":operation,"outcome":repr(y),"base_counts":l,"private_counts":r,"child_rc":ry}
                trace.append(receipt)
                return x,receipt
            def add(tip, records):
                new=a.append(tip,records)
                assert new==b.append(tip,records)
                assert state(a)==state(b)
                return a.ledger.read(new)[2]
            ab,bc=("a","b"),("b","c")
            tip=add(st.GENESIS,[st.raw(ab,t=1),st.admit(ab,1,t=2),
                               st.raw(ab,t=3),st.admit(ab,3,t=4),
                               st.raw(bc,t=5),st.admit(bc,5,t=6)])
            pins=[]
            manifests=[]
            def stage_publish(job, tip, expected, order):
                _,active,_=a.ledger._load(tip)
                assert tuple(active)==order
                assert st.closure(active,13) is None and st.closure(active,14) is not None
                stg,rc=same("stage",job,tip,14)
                assert stg.status=="STAGED" and rc["child_rc"]==[0]
                assert rc["base_counts"]=={"generation":1,"check":1,"proof_replay":1,"write_body":1},rc
                assert rc["private_counts"]=={"capture":1,"check":1,"proof_replay":1,"write_body":1},rc
                pub,rc=same("publish",job,tip)
                assert pub.status=="COMMITTED" and pub.snapshot==stg.snapshot and rc["child_rc"]==[]
                assert rc["base_counts"]==rc["private_counts"]=={"read_body":1,"check":1,"proof_replay":1},rc
                m,reason=a._committed_manifest(pub.snapshot)
                assert not reason and m["raw_ids"]==sorted(order)
                data=(a.bodies/m["body"]).read_bytes()
                assert sha256(data).hexdigest()==m["body"]
                body=json.loads(data)
                assert next(s for fact,s in body["facts"] if fact==["ancestor","a","c"])==expected
                match,receipt=same("answer",pub.snapshot,"ancestor(a,c)",tip)
                assert match==st.Outcome("VERIFIED",",".join(map(str,expected)),pub.snapshot)
                assert receipt["base_counts"]==receipt["private_counts"]=={"read_body":1} and not receipt["child_rc"]
                pins.append(pub.snapshot)
                manifests.append((m,data))
                trace.append({"job":job,"active_insertion_order":order,"normalized_sorted_raw_ids":sorted(order),"support":expected,"snapshot":pub.snapshot,"body":m["body"],"watermark":m["watermark"],"raw_tip":m["raw_tip"]})
            stage_publish("init",tip,[1,5],(1,3,5))
            tip=add(tip,[st.retract(ab,1,t=7)])
            stage_publish("withdrew",tip,[3,5],(3,5))
            old,rc=same("answer",pins[0],"ancestor(a,c)",tip)
            assert old.status=="UNKNOWN"
            tip=add(tip,[st.raw(ab,t=8),st.admit(ab,8,t=9),st.retract(ab,3,t=10)])
            z,rc=same("stage","insufficient",tip,13)
            assert z.status=="UNKNOWN" and rc["base_counts"]==rc["private_counts"]=={"generation":1} and rc["child_rc"]==[]
            assert a.db.execute("SELECT 1 FROM staged WHERE job='insufficient'").fetchone() is None
            b._proposal.executable=wrong
            z,rc=same("stage","synthetic-wrong-b",tip,14)
            assert z.status=="STAGED" and rc["child_rc"]==[0]
            assert rc["private_counts"]=={"capture":1,"generation":1,"check":2,"proof_replay":2,"write_body":1},rc
            b._proposal.executable=exe
            stage_publish("readmitted",tip,[5,8],(5,8))
            assert len(set(pins))==3 and a.current()==(pins[2],3)
            before=state(a)[0]
            for sid in pins[:2]:
                x,_=same("answer",sid,"ancestor(a,c)",tip)
                assert x.status=="UNKNOWN"
            for s in a,b:
                (s.bodies/manifests[2][0]["body"]).unlink()
            unavailable,_=same("answer",pins[2],"ancestor(a,c)",tip)
            assert unavailable.status=="UNKNOWN"
            rb,rc=same("rollback",pins[2],pins[0])
            assert rb.status=="COMMITTED" and a.current()==(pins[0],4) and rc["private_counts"]=={} and not rc["child_rc"]
            for index,sid in enumerate(pins):
                rebuilt,rc=same("rebuild",sid,tip)
                assert rebuilt==st.Outcome("COMMITTED","rebuilt",sid)
                assert (a.bodies/manifests[index][0]["body"]).read_bytes()==manifests[index][1]
                assert rc["base_counts"]==rc["private_counts"]=={"rebuild_closure":1,"write_body":1} and rc["child_rc"]==[],rc
                assert a._committed_manifest(sid)==(manifests[index][0],None)
            now=state(a)[0]
            assert before[:-2]==now[:-2] and len(now[-1])==len(before[-1])+1
            assert now[-1][-1]==(4,pins[2],pins[0],"rollback") and a.current()==(pins[0],4)
            good,_=same("answer",pins[2],"ancestor(a,c)",tip)
            historical,_=same("answer",pins[0],"ancestor(a,c)",tip)
            assert good==st.Outcome("VERIFIED","5,8",pins[2]) and historical.status=="UNKNOWN"
            _,records,digest=a.ledger.read(tip)
            assert len(records)==10 and digest==tip and [e.ref for e in records]==[0,1,0,3,0,5,1,0,8,3]
            print(json.dumps({"trace":trace,"raw_order":[(e.status,e.ref) for e in records],"tip":tip,"readiness_and_storage_equal":True},sort_keys=True))
def matrix(exe,scratch):
    with tempfile.TemporaryDirectory(dir=scratch) as scratch:
        root=pathlib.Path(scratch)
        def stub(name,data,tail=""):
            p=root/name
            p.write_text("#!"+sys.executable+"\nimport sys,time\nsys.stdin.buffer.read()\nsys.stdout.buffer.write("+repr(data)+")\nsys.stdout.buffer.flush()\n"+tail)
            p.chmod(0o700)
            return p
        def frame(body): return b"LS99BODY1B"+len(body).to_bytes(4,"big")+body
        cases=[("rust_cap14",exe,14,1,0,1),("cap13",exe,13,0,1,0),("off",None,14,0,1,1),
               ("synthetic_wrong_b",stub("wrong",frame(b'{"facts":[],"operator":"ancestor-closure-v1"}')),14,1,1,2),
               ("synthetic_partial",stub("partial",b"LS99BODY1B"),14,1,1,1),
               ("synthetic_corrupt",stub("corrupt",b"broken"),14,1,1,1),
               ("synthetic_u",stub("u",b"LS99BODY1U"+bytes(4)),14,1,1,1),
               ("synthetic_timeout",stub("timeout",frame(b"{}"),"sys.stdout.close()\ntime.sleep(30)\n"),14,1,1,1)]
        results=[]
        for tag,child,cap,launch,legacy,replay in cases:
            r=run(root,tag,child,cap)
            assert (r["actual_launch"],r["legacy"],r["replay"])==(launch,legacy,replay),r
            if tag=="synthetic_timeout": assert r["rc"]==[-9],r
            results.append(r)
        class Odd:
            def __lt__(self,other): return False
        for tag,cap in [("bool",True),("float",14.0),("none",None),("wide",1<<70),("polymorphic",Odd())]:
            r=run(root,tag,exe,cap)
            assert r["actual_launch"]==0 and r["legacy"]==1,r
            results.append(r)
        for mode in ("bad_job","bad_tip","resume"):
            r=run(root,mode,exe,None,mode=mode)
            assert not r["events"] and not r["legacy"] and not r["replay"] and not r["actual_launch"],r
            results.append(r)
        for tag,pairs in [("rust_empty",()),("rust_one",(("a","b"),)),("rust_duplicate",(("a","b"),("a","b"))),("rust_cycle",(("a","b"),("b","a")))]:
            r=run(root,tag,exe,9999,pairs=pairs)
            assert (r["actual_launch"],r["legacy"],r["replay"])==(1,0,1),r
            results.append(r)
        for r in results: print(json.dumps(r,sort_keys=True))


PINS = {
    "logistream/core/snapshot_txn.py": "1a71446c420f1d9aca6e89fa05bbadb2c111b2b9",
    "logistream/core/ledger.py": "9f14010df3ba46062fc5ba27c49ec015061a099c",
    "logistream/core/semantic_core.py": "48374f835b3554c767af78c69c5a308b1169def4",
    "reproduction/ancestor_closure_supervised_dev.py": "05fdb883f3f08d4f2818ba5bda81f2463f630a41",
    "rust/semantic-kernel/src/ancestor_closure_v1.rs": "77ef7be9bf6e078953eaba967e018e04499900b1",
    "rust/semantic-kernel/examples/ancestor_closure_frame_dev.rs": "4a82800ce765da88b0b11b636bbcaa5aaf75fc2c"
}

def main():
    global PrivateStage
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="store_true", required=True)
    parser.add_argument("--binary", type=pathlib.Path, required=True)
    parser.add_argument("--binary-sha256", required=True)
    parser.add_argument("--scratch", type=pathlib.Path, required=True)
    args=parser.parse_args()
    if not __debug__ or not sys.platform.startswith("linux"):
        parser.error("requires Linux with Python assertions enabled")
    if not args.binary.is_absolute() or not re.fullmatch("[0-9a-f]{64}",args.binary_sha256):
        parser.error("an absolute frame path and SHA-256 from a trusted offline build are required")
    try:
        binary=args.binary.resolve(strict=True)
        if not binary.is_file() or not os.access(binary,os.X_OK):
            parser.error("trusted offline Rust frame is not an executable file")
        with binary.open("rb") as handle:
            if handle.read(4)!=b"\x7fELF":
                parser.error("trusted offline Rust frame must be ELF")
            handle.seek(0)
            if file_digest(handle,"sha256").hexdigest()!=args.binary_sha256:
                parser.error("binary SHA-256 does not match the supplied build evidence")
        scratch=args.scratch.resolve(strict=True)
        if not scratch.is_dir():
            parser.error("scratch must be an existing disposable local directory")
        checkout=pathlib.Path(__file__).resolve().parents[1]
        for path,wanted in PINS.items():
            data=(checkout/path).read_bytes()
            if sha1(f"blob {len(data)}\0".encode()+data).hexdigest()!=wanted:
                parser.error(f"pinned source drift: {path}")
        for module,relative in ((st,"logistream/core/snapshot_txn.py"),(dev,"reproduction/ancestor_closure_supervised_dev.py")):
            if pathlib.Path(module.__file__).resolve()!=checkout/relative:
                parser.error(f"module resolved outside pinned checkout: {relative}")
        stage=compile_stage((checkout/"logistream/core/snapshot_txn.py").read_bytes())
    except (OSError,ValueError,StopIteration,SyntaxError) as err:
        parser.error(f"unavailable pinned development reproduction: {err}")
    PrivateStage=type("PrivateStage",(st.SnapshotStore,),{"stage":stage})
    matrix(binary,scratch)
    lineage(binary,scratch)

if __name__=="__main__":
    main()
