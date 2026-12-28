import sys,json,hashlib,types,ast,collections,itertools,os
from itertools import product
def sha(s): return hashlib.sha256(s.encode("utf8")).hexdigest()
def packed(x):return json.dumps(x,ensure_ascii=True,separators=(",",":"))
def encode(x):return json.dumps(x,ensure_ascii=True,separators=(",",":"),sort_keys=True).encode()
def file_blob(raw):
 b=raw.encode("utf8");return hashlib.sha1(b"blob "+str(len(b)).encode()+bytes([0])+b).hexdigest()
s,p,m,reg=sys.argv[1:];src,plan,measure=map(json.loads,(s,p,m))
assert sys.flags.isolated==1 and sys.flags.no_site==1 and sys.dont_write_bytecode
assert sha(reg)=="e13d0b61d8053b6bca4453410fa454fccb45eef40574281e9443ced5efbba163"
assert sha(m)== "5134577132920de531948313ea07367b874a7edd456062ab83208a82ce6d67c8"
assert sha(s)==measure["source_payload_sha256"] and sha(p)==measure["published_plan_sha256"]
assert hashlib.sha256(encode(plan)).hexdigest()==measure["published_plan_canonical_sha256"]
assert file_blob(p)=="2ab8b93c39d3be4e40e6ca119ae7c510cf0cef9f"
assert plan["fixed_main"]==measure["fixed_main"]== "f06caa62b418f3c6d280a46b4362709b1b485c9c"
assert plan["cap"]==measure["cap"]==4096 and len(src)==6
def modname(path):return path.removesuffix(".py").replace("/",".")
names={modname(path) for path in src}
stdlib={"dataclasses","collections","math","itertools","typing","functools","types","hashlib","json","re","enum"}
parents=sorted({pfx for n in names for i in range(1,len(n.split("."))) for pfx in [".".join(n.split(".")[:i])]},key=lambda n:n.count("."))
def module(name,package):
 md=types.ModuleType(name);md.__package__=name if package else name.rsplit(".",1)[0]
 if package:md.__path__=[]
 sys.modules[name]=md
 if "." in name: par,child=name.rsplit(".",1);setattr(sys.modules[par],child,md)
 return md
for name in parents: module(name,True)
pending={}
for path,data in src.items():
 assert {"blob":file_blob(data["source"]),"sha256":sha(data["source"])}==plan["source_sha"][path]==measure["source_pins"][path]=={k:data[k] for k in ("blob","sha256")}
 tree=ast.parse(data["source"]);deps=set()
 for node in ast.walk(tree):
  if isinstance(node,ast.Import):deps.update(x.name for x in node.names)
  if isinstance(node,ast.ImportFrom):deps.add(node.module)
  if isinstance(node,ast.Call) and isinstance(node.func, ast.Name): assert node.func.id not in {"open","__import__","exec","eval","compile","input"}
 assert deps<=(stdlib|names),deps
 pending[modname(path)]=(deps&names,tree)
while pending:
 ready=[n for n,(deps,_) in pending.items() if not deps.intersection(pending)]
 assert ready
 for n in ready:
  deps,tree=pending.pop(n); md=module(n,False);md.__file__="<verified>"+n;exec(compile(tree,md.__file__,"exec"),md.__dict__)
dev=sys.modules["reproduction.cellxgene_sex_profile_dev"]
def serial(obj):
 if obj is None:return None
 def e(ev):
  if ev is None:return None
  cert=ev.certificate;return {"status":ev.status,"kind":"proof" if type(cert) is tuple else "cut","ids":list(cert) if type(cert) is tuple else sorted(cert)}
 return {"allow":e(obj.allow),"deny":e(obj.deny),"status":obj.status,"reason":obj.reason,"used":obj.used,"binding_sha256":hashlib.sha256(obj.binding).hexdigest() if obj.binding is not None else None}
rules=plan["rules"];assert packed(dev.RULES)==packed(rules)
present={"PRESENT":"present","ABSENT":"observed_absent","UNOBSERVED":"unobserved"}
atoms=set(range(1,19))|{20,21}
def grade(c,desc,decision):
 v,t,o,pr,vv,avail,complete=desc["input"];assert t=="tissue" and complete is True
 declared=[(True,3),(complete,18),(v=="5.2.0",1),(v=="7.1.0",2),(v=="5.2.0",12),(v=="7.1.0",13),(v=="5.2.0",14),(v=="5.2.0",15),(v=="7.1.0",16),(v=="7.1.0",17),(o=="NCBITaxon:6239",4),(o=="NCBITaxon:9606",5),(pr=="PRESENT" and vv=="PATO:0000383",6),(pr=="PRESENT" and vv=="PATO:0000384",7),(pr=="PRESENT" and vv=="unknown",8),(pr=="PRESENT" and avail=="AVAILABLE",9),(pr=="PRESENT" and avail=="UNAVAILABLE",10),(pr=="ABSENT",11)]
 facts={i for active,i in declared if active}; assert sorted(facts)==desc["facts"]
 normalized=(v,t,o,present[pr],vv,avail.lower(),complete)
 binding=packed(("cellxgene-sex-tissue-hand-grounded/1",next(entry for entry in dev.SOURCES if entry[0]==v),dev.ATOMS,rules,normalized,sorted(facts),[20,21])).encode()
 assert binding==decision.binding and type(decision.used) is int
 # All nine heads are one of the two goals; no goal occurs in any body in this pinned fixture.
 assert all(h in {20,21} and set(body).isdisjoint({20,21}) for h,body in rules)
 triggered=[idx for idx,(h,body) in enumerate(rules) if set(body)<=facts]
 goals={rules[idx][0] for idx in triggered}
 label={(20,):"ALLOW",(21,):"DENY",():"UNKNOWN",(20,21):"UNKNOWN"}[tuple(sorted(goals))]
 assert label==decision.status==desc["expect"]
 if label=="UNKNOWN":
  assert decision.allow is None and decision.deny is None and not triggered and desc["positive_rule"] is None
  assert decision.reason=="goals: NONDERIVED/NONDERIVED"
 else:
  assert decision.reason=="" and triggered==[desc["positive_rule"]]
  for goal,ev in ((20,decision.allow),(21,decision.deny)):
   if goal in goals:
    assert ev.status=="VERIFIED" and type(ev.certificate) is tuple and tuple(triggered)==ev.certificate
    assert all(set(rules[i][1])<=facts and rules[i][0]==goal for i in ev.certificate)
   else:
    cut=ev.certificate;assert type(cut) is frozenset and ev.status=="NONDERIVED" and goal in cut and cut<=atoms and cut.isdisjoint(facts)
    assert all(h not in cut or any(b in cut for b in body) for h,body in rules)
 return label
def case(desc):
 v,t,o,pr,vv,av,c=desc["input"];return dev.FieldInput(v,t,o,dev.Presence[pr],vv,dev.Availability[av],c)
def bound(d,k=4096):assert type(d.used) is int and 0<=d.used<=k
rows=[];counts=collections.Counter();ticks={};initials=attempts=fallbacks=0
for series,seq in plan["sequences"].items():
 for mode in plan["modes"]:
  prev=prevname=None; costs=[0,0]; nd=0
  for pos,key in enumerate(seq,1):
   desc=plan["cases"][key];c=case(desc); base=dev.evaluate(c,4096,mode=mode);bound(base); grade(c,desc,base)
   initial=rc=fb=None
   if prev is None:
    trial=initial=dev.evaluate(case(desc),4096,mode=mode);spent=trial.used;initials+=1
   else:
    rc=dev.recheck(case(desc),prev,4096);attempts+=1;bound(rc)
    if rc.status!="UNKNOWN":trial=rc;spent=rc.used
    else:
     assert rc.allow is None and rc.deny is None
     trial=fb=dev.evaluate(case(desc),4096-rc.used,mode=mode);bound(fb,4096-rc.used);spent=rc.used+fb.used;fallbacks+=1
   bound(trial);assert 0<=spent<=4096;status=grade(c,desc,trial)
   assert all(getattr(base,k)==getattr(trial,k) for k in ("status","binding","reason","allow","deny"))
   counts[status]+=1;nd+=status!="UNKNOWN";costs[0]+=base.used;costs[1]+=spent
   rows.append(dict(series=series,mode=mode,position=pos,case=key,previous_valid_case=prevname,expected=desc["expect"],baseline=serial(base),initial=serial(initial),recheck=serial(rc),fallback=serial(fb),trial=serial(trial),trial_total_used=spent,exact_outcome=True))
   prev,prevname=(None,None) if status=="UNKNOWN" else (trial,key)
  ticks[series+"/"+mode]=[costs,nd]
digest=hashlib.sha256(encode(rows)).hexdigest()
assert digest==measure["expected_rows_sha256"] and len(rows)==72
print(json.dumps({"rows":len(rows),"canonical_rows_sha256":digest,"counts":dict(counts),"initial":initials,"rechecks":attempts,"fallbacks":fallbacks,"ticks_and_decided":ticks,"source_hashes_independently_recomputed":6,"source_payload_sha256":sha(s),"published_plan_raw_sha256":sha(p),"preregister_sha256":sha(reg)},separators=(",",":")))