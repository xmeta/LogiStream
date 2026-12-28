import sys,json,time,subprocess,hashlib
worker,dat,plan,old_selector,new_selector,measure=sys.argv[1:7]
m=json.loads(measure)
def sha(s):return hashlib.sha256(s.encode()).hexdigest()
req=lambda ok,why: None if ok else (_ for _ in ()).throw(ValueError(why))
req(sha(worker)==m["worker_sha256"] and sha(plan)==m["published_plan_sha256"] and sha(dat)==m["source_payload_sha256"] and sha(old_selector)==m["old_selector_sha256"] and sha(new_selector)==m["new_selector_sha256"],"frozen inputs")
start=time.perf_counter_ns();deadline=start+int(m["budget_seconds"]*1e9)
def launch(cfg):
    remain=(deadline-time.perf_counter_ns())/1e9
    if remain<=0:raise TimeoutError("total budget exhausted before child")
    t=time.perf_counter_ns()
    try:
        p=subprocess.run([sys.executable,"-I","-S","-B","-c",worker,dat,plan,old_selector,new_selector,json.dumps(cfg,separators=(",",":"))],capture_output=True,timeout=min(float(m["max_child_seconds"]),remain),check=False)
    except subprocess.TimeoutExpired:
        raise TimeoutError("child exceeded per-child/remaining total deadline") from None
    elapsed=time.perf_counter_ns()-t
    if p.returncode!=0:raise RuntimeError("child failed "+str(p.returncode)+": "+p.stderr.decode("utf-8","replace")[-900:])
    return json.loads(p.stdout),elapsed
raw=[];stop=None;verified=None;env=None
schedule=m["schedule"]
req(len(schedule)==108 and m["triplets_per_cell"]==12 and m["timed_streams"]==32 and m["requests_per_stream"]==8 and m["warmup_streams"]==8 and m["budget_seconds"]==120 and m["max_child_seconds"]==20,"predefined schedule/budget")
req(all(sorted(s["order"])==list("ABC") for s in schedule),"arm order")
try:
    verified,setup_ns=launch({"action":"verify"})
    req(verified["verified"]==72 and verified["decided"]==66 and verified["unknown"]==6 and verified["old_selector_rows_sha256"]==verified["new_selector_rows_sha256"]==m["expected_selector_rows_sha256"] and verified["total_ticks"]=={"A":22371,"B":15806,"C":15806},"independent preflight")
except Exception as exc:
    stop={"stage":"verify","reason":str(exc)}
if stop is None:
    for spec in schedule:
        entry={"round":spec["round"],"cell":spec["cell"],"order":spec["order"],"A":None,"B":None,"C":None,"status":"INCOMPLETE"}
        raw.append(entry)
        try:
            series,mode=spec["cell"].split("/")
            for arm in spec["order"]:
                v,outer=launch({"action":"bench","series":series,"mode":mode,"track":arm,"expected":verified["expected"][spec["cell"]][arm]})
                if env is None:env=v["env"]
                req(env==v["env"] and env["system"]=="Linux" and env["machine"]=="x86_64" and env["rss_unit"]=="KiB (Linux ru_maxrss)" and env["isolated"]==env["no_site"]==1 and env["perf_resolution_ns"]>0 and env["cpu_resolution_ns"]>0,"environment changed/unknown")
                req(len(v["values"])==17 and all(type(n) is int and n>0 for n in v["values"]) and v["values"][14:17]==verified["expected"][spec["cell"]][arm] and v["values"][11]>=v["values"][10],"telemetry and checks")
                entry[arm]=v["values"]+[outer]
            entry["status"]="COMPLETE"
        except Exception as exc:
            entry["status"]="FAILED"
            stop={"stage":"benchmark","spec":spec,"reason":str(exc)}
            break
print(json.dumps({"preflight":verified,"preflight_parent_wall_ns":setup_ns if verified is not None else None,"raw":raw,"stop":stop,"planned_triplets":len(schedule),"elapsed_ns":time.perf_counter_ns()-start,"environment":env},separators=(",",":")))
