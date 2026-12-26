import json,sys,statistics,random,math
d=json.loads(sys.argv[1]);m=json.loads(sys.argv[2]);metrics={"wall":8,"cpu":9,"RSS_warm":10,"RSS_final":11,"cold_wall":6,"cold_cpu":7,"noop_wall":12,"noop_cpu":13,"payload_wall":0,"payload_cpu":1,"module_wall":2,"module_cpu":3,"spec_prep_wall":4,"spec_prep_cpu":5,"parent_wall":17}
def desc(a):
    s=sorted(a);return {"total":sum(a),"median":statistics.median(a),"min":s[0],"max":s[-1],"p95_nearest_rank":s[math.ceil(.95*len(s))-1]}
def percentile(s,p): 
    x=p*(len(s)-1); lo=int(x); hi=min(lo+1,len(s)-1);return s[lo]+(s[hi]-s[lo])*(x-lo)
records=[]
for idx,cell in enumerate(m["cells"]):
    entries=[e for e in d["raw"] if e["cell"]==cell and e["status"]=="COMPLETE"]
    n=len(entries);stats={}
    if n:
        rng=random.Random(20261226+idx)
        draw=[[rng.randrange(n) for _ in range(n)] for _ in range(10000)] if n==12 else None
        for name,i in metrics.items():
            a=[e["A"][i] for e in entries];b=[e["B"][i] for e in entries]
            ratios=[y/x for x,y in zip(a,b)]
            ratio_stats=desc(ratios)
            if draw is not None:
                med=sorted(statistics.median(ratios[k] for k in sample) for sample in draw)
                ratio_stats["paired_bootstrap_median_percentile_95"]=[percentile(med,.025),percentile(med,.975)]
            stats[name]={"A":desc(a),"B":desc(b),"B_over_A_pair_ratio":ratio_stats}
    records.append({"cell":cell,"pairs":n,"planned":12,"AB":sum(e["order"]=="AB" for e in entries),"BA":sum(e["order"]=="BA" for e in entries),"metrics":stats,"expected_crc_ticks_decided":d["preflight"]["expected"][cell]})
print(json.dumps({"metric_units":"ns except RSS KiB; ratios dimensionless; times are per worker block except cold one stream/module/payload/spec and parent wall entire child","resample":"Python random.Random(20261226 + zero-based cell index), 10000 paired index draws of size n=12, shared indices across metrics, sample median B/A; linearly interpolated 2.5%/97.5% percentiles; descriptive only","p95":"nearest rank on 12 independent 256-request blocks; with n=12 equals max, not individual-request p95","scope":"No pooled metrics, no subtraction, all pairs as planned; ignored incomplete pairs only for summaries (raw preserved)","records":records},separators=(",",":")))
