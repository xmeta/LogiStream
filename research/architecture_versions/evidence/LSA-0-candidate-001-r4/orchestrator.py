import sys,json,time,subprocess,hashlib
worker,dat,plan,measure=sys.argv[1:5]
m=json.loads(measure)
def sha(s):return hashlib.sha256(s.encode()).hexdigest()
req=lambda ok,why: None if ok else (_ for _ in ()).throw(ValueError(why))
req(sha(worker)==m["worker_sha256"] and sha(plan)==m["published_plan_sha256"] and sha(dat)==m["source_payload_sha256"],"frozen inputs")
start=time.perf_counter_ns();deadline=start+int(m["budget_seconds"]*1e9)
def launch(cfg):
    remain=(deadline-time.perf_counter_ns())/1e9
    if remain<=0:raise TimeoutError("total budget exhausted before child")
    t=time.perf_counter_ns()
    try:
        p=subprocess.run([sys.executable,"-I","-S","-B","-c",worker,dat,plan,json.dumps(cfg,separators=(",",":"))],capture_output=True,timeout=min(float(m["max_child_seconds"]),remain),check=False)
    except subprocess.TimeoutExpired:
        raise TimeoutError("child exceeded per-child/remaining total deadline") from None
    elapsed=time.perf_counter_ns()-t
    if p.returncode!=0:raise RuntimeError("child failed "+str(p.returncode)+": "+p.stderr.decode("utf-8","replace")[-900:])
    return json.loads(p.stdout),elapsed
raw=[];stop=None;verified=None;env=None
schedule=m["schedule"]
try:
    verified,setup_ns=launch({"action":"verify"})
    req(verified["verified"]==72 and verified["decided"]==66 and verified["unknown"]==6 and verified["canonical_rows_sha256"]==m["expected_rows_sha256"],"independent preflight")
except Exception as exc:
    stop={"stage":"verify","reason":str(exc)}
if stop is None:
    for spec in schedule:
        entry={"round":spec["round"],"cell":spec["cell"],"order":spec["order"],"A":None,"B":None,"status":"INCOMPLETE"}
        raw.append(entry)
        try:
            series,mode=spec["cell"].split("/")
            for arm in spec["order"]:
                v,outer=launch({"action":"bench","series":series,"mode":mode,"track":arm,"expected":verified["expected"][spec["cell"]][arm]})
                if env is None:env=v["env"]
                req(env==v["env"],"environment changed")
                entry[arm]=v["values"]+[outer]
            entry["status"]="COMPLETE"
        except Exception as exc:
            entry["status"]="FAILED"
            stop={"stage":"benchmark","spec":spec,"reason":str(exc)}
            break
print(json.dumps({"preflight":verified,"preflight_parent_wall_ns":setup_ns if verified is not None else None,"raw":raw,"stop":stop,"planned_pairs":len(schedule),"elapsed_ns":time.perf_counter_ns()-start,"environment":env},separators=(",",":")))
