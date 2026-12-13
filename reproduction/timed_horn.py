"""Linux exploration: per-route processes and per-query real-time alarms."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import resource
import signal
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
P = json.loads((HERE / "timed_horn_protocol.json").read_text())
CLOCK = time.perf_counter_ns


class Deadline(BaseException):
    pass


def alarm(signum, frame):
    raise Deadline()


def timed(fn, us):
    # Worker only. All constructors and checks in fn() are inside the deadline.
    start = CLOCK()
    try:
        if us:
            signal.setitimer(signal.ITIMER_REAL, us / 1_000_000)
        try:
            result = fn()
        finally:
            if us:
                signal.setitimer(signal.ITIMER_REAL, 0)
    except Deadline:
        signal.setitimer(signal.ITIMER_REAL, 0)
        return None, CLOCK() - start, "alarm"
    elapsed = CLOCK() - start
    if us and elapsed > us * 1000:
        return None, elapsed, "late"
    return result, elapsed, ""


def verify_files(repo):
    for f, sha in P["blobs"].items():
        data = (repo/f).read_bytes()
        blob = b"blob " + str(len(data)).encode() + b"\x00" + data
        if hashlib.sha1(blob).hexdigest() != sha:
            raise ValueError(f"source mismatch: {f}")


def worker(repo, route, us, rep):
    budget = P["as_mib"]*1024**2
    resource.setrlimit(resource.RLIMIT_AS, (budget, budget))
    if resource.getrlimit(resource.RLIMIT_AS) != (budget, budget):
        raise RuntimeError("memory limit not applied")
    verify_files(repo)
    sys.path.insert(0, str(repo))
    from logistream.core.proof_tasks import Config, generate, oracle
    from reproduction.horn_budget_followup import Index, adapt, run
    for f in P["blobs"]:
        if f.endswith("__init__.py"):
            continue
        module = f[:-3].replace("/", ".")
        if Path(sys.modules[module].__file__).resolve() != (repo / f).resolve():
            raise ValueError(f"unexpected module: {module}")

    signal.signal(signal.SIGALRM, alarm)
    cfg = Config(**P["config"])
    order = list(range(P["start"], P["start"]+P["n"]))
    random.Random(700+rep).shuffle(order)
    rows = []

    def solve(t):
        # Bind the same cold immutable snapshot once for every route.
        _ = t.snapshot.identity
        if route == "demand":
            status = Index(t.snapshot).checked(t.query, mode="demand")[0]
            if status not in ("PROVED", "NONDERIVED", "UNKNOWN"):
                raise ValueError(status)
            return ("VERIFIED" if status == "PROVED" else status), "", None
        result = run(adapt(t), route, P["research_work_fuse"])
        if result["used"] != sum(result[k] for k in ("index","slice","search","check")):
            raise ValueError("work mismatch")
        return result["status"], result["stop"], result["used"]

    for i in order:
        t = generate("test", i, cfg)
        if "identity" in t.snapshot.__dict__:
            raise RuntimeError("warm identity")
        result, ns, flag = timed(lambda: solve(t), us)
        status, stop, work = ("UNKNOWN", flag, None) if flag else result
        expected = "VERIFIED" if oracle(t.snapshot,t.query) else "NONDERIVED"
        if status not in (expected, "UNKNOWN"):
            raise ValueError((route, i, expected, status))
        rows.append(dict(i=i, sha=t.fingerprint, gold=expected, status=status,
                         stop=stop, ns=ns, work=work))
    return dict(route=route, deadline_us=us, repeat=rep, rows=rows,
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                as_bytes=budget)


def nearest95(xs):
    return sorted(xs)[math.ceil(.95*len(xs))-1]


def aggregate(runs):
    expected_i = set(range(P["start"],P["start"]+P["n"]))
    identities = {}
    keys = set()
    table=[]
    for x in runs:
        route, us, rep = x["route"], x["deadline_us"], x["repeat"]
        key = route, us, rep
        if key in keys: raise ValueError("repeated worker")
        keys.add(key)
        rows=x["rows"]
        if len(rows)!=P["n"] or {v["i"] for v in rows}!=expected_i:
            raise ValueError("incomplete cohort")
        if x["as_bytes"] != P["as_mib"]*1024**2: raise ValueError("cap mismatch")
        for v in rows:
            pair=(v["sha"],v["gold"])
            if identities.setdefault(v["i"],pair)!=pair:
                raise ValueError("different inputs")
            if v["status"] not in (v["gold"],"UNKNOWN"):
                raise ValueError("incorrect decisive answer")
            if v["status"]!="UNKNOWN" and us and v["ns"]>us*1000:
                raise ValueError("late acceptance")
        times=[v["ns"] for v in rows]
        status=Counter(v["status"] for v in rows)
        reasons=Counter(v["stop"] for v in rows if v["status"]=="UNKNOWN")
        table.append(dict(route=route,deadline_us=us,repeat=rep,
                          positive=status["VERIFIED"],negative=status["NONDERIVED"],
                          unknown=status["UNKNOWN"],reasons=dict(reasons),
                          p50_us=statistics.median(times)/1000,p95_us=nearest95(times)/1000,
                          max_us=max(times)/1000,peak_rss_kib=x["peak_rss_kib"]))
    if keys!={(r,u,j) for r in P["routes"] for u in P["deadlines_us"] for j in range(P["repeats"])}:
        raise ValueError("missing worker")
    if len({v[0] for v in identities.values()})!=P["n"]: raise ValueError("duplicates")
    return dict(protocol_sha256=hashlib.sha256((HERE/"timed_horn_protocol.json").read_bytes()).hexdigest(),
                sha256=hashlib.sha256("".join(identities[i][0] for i in sorted(identities)).encode()).hexdigest(),
                gold=dict(Counter(v[1] for v in identities.values())), table=table)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--repo",type=Path,required=True)
    ap.add_argument("--out",type=Path,default=Path("new-run"))
    ap.add_argument("--worker",nargs=3)
    args=ap.parse_args()
    if sys.platform!="linux": raise SystemExit("Linux required")
    repo=args.repo.resolve()
    if args.worker:
        r,u,j=args.worker
        print(json.dumps(worker(repo,r,int(u),int(j))))
        return
    verify_files(repo)
    args.out.mkdir(parents=True,exist_ok=False)
    runs=[]
    for rep in range(P["repeats"]):
        for us in P["deadlines_us"][::1 if rep%2==0 else -1]:
            routes=P["routes"]
            for route in routes[rep:]+routes[:rep]:
                cmd=[sys.executable,"-B","-s",str(Path(__file__).resolve()),
                     "--repo",str(repo),"--worker",route,str(us),str(rep)]
                env=dict(os.environ,PYTHONHASHSEED="0",PYTHONPATH="")
                obj=json.loads(subprocess.check_output(cmd,env=env,timeout=45))
                runs.append(obj)
    result=aggregate(runs)
    result["environment"]=dict(machine=platform.machine(),python=platform.python_version(),system=platform.system())
    (args.out/"raw.json").write_text(json.dumps(runs,separators=(",",":"))+"\n")
    (args.out/"summary.json").write_text(json.dumps(result,indent=2)+"\n")
    for row in result["table"]: print(row,flush=True)

if __name__=="__main__": main()
