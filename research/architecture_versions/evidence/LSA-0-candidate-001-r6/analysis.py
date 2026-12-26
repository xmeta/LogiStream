import sys,json,statistics as st,random,math
d=json.loads(sys.argv[1]);m=json.loads(sys.argv[2])
metrics={"wall":8,"cpu":9,"RSS_warm":10,"RSS_final":11,"cold_wall":6,"cold_cpu":7,"noop_wall":12,"noop_cpu":13,"payload_wall":0,"payload_cpu":1,"module_wall":2,"module_cpu":3,"spec_prep_wall":4,"spec_prep_cpu":5,"parent_wall":17}
def desc(v):
    s=sorted(v)
    return {"total":sum(v),"median":st.median(v),"min":s[0],"max":s[-1],"p95_block_nearest_rank":s[math.ceil(.95*len(s))-1]}
def interval(v,draws):
    b=[st.median([v[i] for i in ix]) for ix in draws]
    q=st.quantiles(b,n=40,method="inclusive")
    return [q[0],q[-1]]
results=[]
all_complete=len(d["raw"])==d["planned_triplets"]==108 and d["stop"] is None and all(x["status"]=="COMPLETE" for x in d["raw"])
overall={x:{"child_count":0,"timed_requests":0,"decided":0,"unknown":0} for x in "ABC"}
for x in d["raw"]:
    for arm in "ABC":
        v=x.get(arm)
        if v is not None:
            o=overall[arm];o["child_count"]+=1;o["timed_requests"]+=256;o["decided"]+=v[16]*32;o["unknown"]+=(8-v[16])*32
for ci,cell in enumerate(m["cells"]):
    entries=[x for x in d["raw"] if x["cell"]==cell and x["status"]=="COMPLETE"]
    n=len(entries); r={"cell":cell,"completed_triplets":n,"planned_triplets":12,"orders":{o:sum(x["order"]==o for x in entries) for o in m["order_permutations"]},"metrics":{}}
    if n:
        rng=random.Random(m["bootstrap_seed"]+ci)
        draws=[tuple(rng.randrange(n) for k in range(n)) for _ in range(10000)] if n==12 else None
        for name,i in metrics.items():
            values={k:[x[k][i] for x in entries] for k in "ABC"}
            stats={k:desc(v) for k,v in values.items()}
            for num,den in (("B","A"),("C","A"),("C","B")):
                v=[x/y for x,y in zip(values[num],values[den])]
                out=desc(v);out["count_lt_one"]=sum(x<1 for x in v);out["count_gt_one"]=sum(x>1 for x in v)
                out["CI95_desc_bootstrap_median"]=interval(v,draws) if draws else None
                stats[num+"_over_"+den]=out
            r["metrics"][name]=stats
    for ratio in ("C_over_A","C_over_B"):
        gate=n==12 and all(r["metrics"][name][ratio]["CI95_desc_bootstrap_median"][1]<=1.0 for name in ("wall","cpu","RSS_warm","RSS_final"))
        gate=gate and all(r["metrics"][name][ratio]["max"]<=1.0 for name in ("RSS_warm","RSS_final"))
        r["finite_"+ratio+"_nonregression_screen"]=gate
    results.append(r)
anchor=next(x for x in results if x["cell"]==m["improvement_anchor_cell"])
improved=anchor["completed_triplets"]==12 and anchor["metrics"]["wall"]["C_over_A"]["CI95_desc_bootstrap_median"][1] < 0.95
early_anchor=next(x for x in results if x["cell"]==m["early_exit_anchor_cell"])
early_improved=early_anchor["completed_triplets"]==12 and early_anchor["metrics"]["wall"]["C_over_B"]["CI95_desc_bootstrap_median"][1] < 1.0
gate=all_complete and all(x["finite_C_over_A_nonregression_screen"] and x["finite_C_over_B_nonregression_screen"] for x in results) and improved and early_improved
print(json.dumps({"completed_triplets":sum(x["status"]=="COMPLETE" for x in d["raw"]),"planned_triplets":108,"arm_denominators":overall,"elapsed_ns":d["elapsed_ns"],"stop":d["stop"],"screen":("FINITE_SCREEN_PASS_NOT_ADOPTION" if gate else "NO_GO_HOLD"),"A_whole_anchor_improved":improved,"B_alternation_suspended_new_vs_old_improved":early_improved,"retest_policy":"NO_GO_HOLD terminates this micro-refinement route; no same-condition repeat or favorable subset selection","raw_metrics_unit":"ns except RSS KiB; p95 block nearest-rank (max of 12), not individual request","bootstrap":"fixed seed per cell, 10000 paired triplet index draws of size12; same draws for each ratio/metric, descriptive intervals only","cells":results},separators=(",",":")))
