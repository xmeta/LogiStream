import sys,json,math,random,statistics,collections
raw,ref=json.loads(sys.argv[1]),json.loads(sys.argv[2]);seed=int(sys.argv[3])
assert len(raw)==12 and collections.Counter(x["order"] for x in raw)=={k:2 for k in ("ABC","ACB","BAC","BCA","CAB","CBA")}
assert ref["completed_triplets"]==12 and ref["planned_triplets"]==12
metrics={"wall":8,"cpu":9,"RSS_warm":10,"RSS_final":11,"cold_wall":6,"cold_cpu":7,"noop_wall":12,"noop_cpu":13,"payload_wall":0,"payload_cpu":1,"module_wall":2,"module_cpu":3,"spec_prep_wall":4,"spec_prep_cpu":5,"parent_wall":17}
rng=random.Random(seed);idx=range(12);draws=[[rng.choice(idx) for _ in idx] for j in range(10000)]
def median(v):
 s=sorted(v);return (s[(len(s)-1)//2]+s[len(s)//2])/2
def shape(v):
 q=sorted(v);return dict(total=sum(v),median=median(v),min=q[0],max=q[-1],p95_block_nearest_rank=q[-1])
def pct(q,x):
 pos=x*(len(q)-1);a=math.floor(pos);f=pos-a
 return q[a]*(1-f)+q[min(a+1,len(q)-1)]*f
def same(v,w):
 if isinstance(v,list):return all(same(a,b) for a,b in zip(v,w))
 return math.isclose(v,w,rel_tol=1e-13,abs_tol=1e-13)
matches=0;own={};fail=[]
for name,j in metrics.items():
 v={a:[x[a][j] for x in raw] for a in "ABC"}
 z={a:shape(v[a]) for a in "ABC"}
 for n,d in ("BA","CA","CB"):
  q=[n1/d1 for n1,d1 in zip(v[n],v[d])]
  rr=shape(q);distribution=sorted(median([q[i] for i in pick]) for pick in draws)
  rr.update(count_lt_one=sum(k<1 for k in q),count_gt_one=sum(k>1 for k in q),CI95_desc_bootstrap_median=[pct(distribution,.025),pct(distribution,.975)])
  z[n+"_over_"+d]=rr
 for k,r in z.items():
  for f,vv in r.items():
   want=ref["metrics"][name][k][f]
   assert same(vv,want),(name,k,f,vv,want)
   matches+=len(vv) if isinstance(vv,list) else 1
 own[name]=z
gates={k: own[k]["C_over_A"]["CI95_desc_bootstrap_median"][1]<=1 for k in ("wall","cpu","RSS_warm","RSS_final")}
rss_pair={k: own[k]["C_over_A"]["max"]<=1 for k in ("RSS_warm","RSS_final")}
screen=all(gates.values()) and all(rss_pair.values())
assert ref["finite_C_over_A_nonregression_screen"]==screen
print(json.dumps({"cell":ref["cell"],"matched_scalars":matches,"metric_gates":gates,"all_pair_rss_gate":rss_pair,"finite_screen":screen,"metrics":own},separators=(",",":")))