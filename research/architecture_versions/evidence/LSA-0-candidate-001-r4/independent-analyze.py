import sys,json,statistics as st,random,math,itertools,hashlib
d,m,cs=map(json.loads,sys.argv[1:4])
med=st.median
cols=m["raw_columns"]
assert m["cap"]==4096 and m["budget_seconds"]==120 and m["max_child_seconds"]==20
assert m["pairs_per_cell"]==12 and m["warmup_streams"]==8 and m["timed_streams"]==32 and m["requests_per_stream"]==8
assert len(set(m["cells"]))==9
wanted=[(r,c,"AB" if r%2 else "BA") for r in range(1,13) for c in m["cells"]]
assert wanted==[(e["round"],e["cell"],e["order"]) for e in m["schedule"]]
assert wanted==[(e["round"],e["cell"],e["order"]) for e in d["raw"]]
assert d["stop"] is None and len(wanted)==d["planned_pairs"]==108 and d["elapsed_ns"]/1e9<120
assert tuple(d["preflight"][k] for k in ("verified","decided","unknown"))==(72,66,6)
assert d["preflight"]["canonical_rows_sha256"]==m["expected_rows_sha256"]
p=d["preflight"]["expected"]
for e in d["raw"]:
 assert e["status"]=="COMPLETE"
 for a in "AB":
  arr=e[a]
  assert len(arr)==len(cols)==18 and all(type(v)==int and v>0 for v in arr)
  assert arr[14:17]==p[e["cell"]][a] and arr[11]>=arr[10] and arr[17]<20e9 
  assert arr[17]>=sum(arr[i] for i in (0,2,4,6,8,12))
 assert p[e["cell"]]["A"][::2]==p[e["cell"]]["B"][::2]
keys={'wall':8,'cpu':9,'RSS_warm':10,'RSS_final':11,'parent_wall':17,'module_wall':2,'module_cpu':3,'payload_wall':0,'payload_cpu':1,'spec_prep_wall':4,'spec_prep_cpu':5,'cold_wall':6,'cold_cpu':7,'noop_wall':12,'noop_cpu':13}
raw=d["raw"]; reports=[]; nmatch=0; firstdiff=None
for j,name in enumerate(m["cells"]):
 rows=[x for x in raw if x["cell"]==name]
 orders=[e["order"] for e in rows];assert orders.count("AB")==orders.count("BA")==6
 rng=random.Random(20261226+j)
 pos=tuple(range(12))
 draws=[tuple(rng.choice(pos) for _ in pos) for _ in range(10_000)] 
 def describe(v):
  return {'total':sum(v),'median':med(v),'min':min(v),'max':max(v),'p95_nearest_rank':max(v)}
 rec={"cell":name,"order_count":[orders.count("AB"),orders.count("BA")],"metrics":{}}
 for metric,i in keys.items():
  a=[e["A"][i] for e in rows]; b=[e["B"][i] for e in rows]
  q=[y/x for x,y in zip(a,b)]
  boot=[med([q[idx] for idx in sample]) for sample in draws]
  # inclusive quantiles interpolate with position (n-1)*p
  qq=st.quantiles(boot,n=40,method="inclusive")
  per={"A":describe(a),"B":describe(b),"B_over_A_pair_ratio":describe(q)}
  per["B_over_A_pair_ratio"]["paired_bootstrap_median_percentile_95"]=[qq[0],qq[-1]]
  if cs:
   want=next(x for x in cs if x["cell"]==name)["metrics"][metric]
   for arm,vv in per.items():
    for field,x in vv.items():
     y=want[arm][field]
     xx=x if type(x)==list else [x]; yy=y if type(y)==list else [y]
     for new,old in zip(xx,yy):
      if not math.isclose(new,old,rel_tol=1e-13,abs_tol=1e-13): firstdiff=firstdiff or (name,metric,arm,field,new,old)
      else:nmatch+=1
  rec["metrics"][metric]={"median_A":med(a),"median_B":med(b),"B_A":med(q),"CI":[qq[0],qq[-1]],"range":[min(q),max(q)],"below_one":sum(v<1 for v in q),"above_one":sum(v>1 for v in q),"per_order":[med([v for o,v in zip(orders,q) if o==k]) for k in ("AB","BA")],"p95_A":max(a),"p95_B":max(b)}
 reports.append(rec)
assert firstdiff is None,firstdiff
parents=sum(e[k][17] for e in raw for k in "AB")
assert d["elapsed_ns"]>=parents+d["preflight_parent_wall_ns"]
narm=2*len(raw)
requests=narm*32*8
pf=d["preflight"]
cov=[sum(p[e["cell"]][a][2]*32 for e in raw for a in [arm]) for arm in "AB"]
print(json.dumps({"paired_blocks":len(raw),"benchmark_fresh_children":narm,"preflight_fresh_child":1,"timed_requests":requests,"timed_decided_AB":cov,"timed_unknown_AB":[requests//2-v for v in cov],"cold_requests":narm*8,"warmup_requests":narm*8*8,"noop_consumptions":narm*8*32,"elapsed_total_ns":d["elapsed_ns"],"parent_child_sum_ns":parents,"preflight_total_ns":d["preflight_parent_wall_ns"],"parent_residual_ns":d["elapsed_ns"]-parents-d["preflight_parent_wall_ns"],"environment":d["environment"],"summary_scalar_count_matched":nmatch,"per_cell":reports},separators=(",",":")))