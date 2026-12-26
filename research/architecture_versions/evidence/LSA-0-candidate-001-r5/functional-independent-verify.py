import sys,json,hashlib,types,ast,collections,itertools,os
from itertools import product
def sha(s): return hashlib.sha256(s.encode("utf8")).hexdigest()
def packed(x):return json.dumps(x,ensure_ascii=True,separators=(",",":"))
def encode(x):return json.dumps(x,ensure_ascii=True,separators=(",",":"),sort_keys=True).encode()
def file_blob(raw):
 b=raw.encode("utf8");return hashlib.sha1(b"blob "+str(len(b)).encode()+bytes([0])+b).hexdigest()
s,p,m,dr=sys.argv[1:];src,plan,measure,drafts=map(json.loads,(s,p,m,dr))
assert sys.flags.isolated==1 and sys.flags.no_site==1 and sys.dont_write_bytecode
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
from dataclasses import replace
from enum import Enum
import unittest
from unittest.mock import patch
from collections import Counter
from itertools import product
draft_pins={
 "reproduction/cellxgene_recheck_selector_dev.py":("963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165","3cf4aec557ccef44792a4fce63c4dfe983bcc872"),
 "tests/test_cellxgene_recheck_selector_dev.py":("81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847","fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e")}
assert set(drafts)==set(draft_pins)
module("tests",True)
for path in draft_pins:
 text=drafts[path];assert (sha(text),file_blob(text))==draft_pins[path]
 n=modname(path);md=module(n,False);md.__file__="<candidate>"+path
 exec(compile(text,md.__file__,"exec"),md.__dict__)
sel=sys.modules["reproduction.cellxgene_recheck_selector_dev"]
unitmod=sys.modules["tests.test_cellxgene_recheck_selector_dev"]
suite=unittest.defaultTestLoader.loadTestsFromModule(unitmod)
r=unittest.TextTestRunner(stream=sys.stderr,verbosity=2).run(suite)
assert r.wasSuccessful() and r.testsRun==6 and not r.skipped
SC,PR="independent-stream-62","trusted-principal-62"
def maker(mode,stream=SC,principal=PR):return sel.RecheckSelector(stream=stream,principal=principal,mode=mode)
def step(s,c,k=4096,stream=SC,principal=PR):return s.step(c,k,stream=stream,principal=principal)
quality=lambda x:(x.status,x.reason,x.binding,x.allow,x.deny)
def unknown(d):
 assert d.status=="UNKNOWN" and d.allow is None and d.deny is None
def valid_selection(q,cap):
 bound(q.decision,cap); assert type(q.used) is int and 0<=q.used<=cap and q.used==q.recheck_ticks+q.full_ticks
 assert q.recheck_calls in (0,1) and q.full_calls in (0,1)
 if q.decision.status=="UNKNOWN":unknown(q.decision)
 if q.full_calls:assert q.full_ticks==q.decision.used
 if q.route=="RECHECKED":assert q.recheck_ticks==q.decision.used
rows=[];full_rows=[];cells=[];labels=Counter();tally=Counter()
for series,seq in plan["sequences"].items():
 for mode in plan["modes"]:
  prev=None; keys=[]; counts=Counter(); runner=maker(mode)
  for pos,key in enumerate(seq,1):
   desc=plan["cases"][key];c=case(desc);base=dev.evaluate(c,4096,mode=mode);bound(base);grade(c,desc,base)
   direct=base.used
   chk=None;fb=None
   if prev is None:
    old=dev.evaluate(case(desc),4096,mode=mode);cost=old.used
   else:
    chk=dev.recheck(case(desc),prev,4096);bound(chk);counts["old_recheck"]+=1
    if chk.status=="UNKNOWN":
     unknown(chk);fb=dev.evaluate(case(desc),4096-chk.used,mode=mode);bound(fb,4096-chk.used)
     old=fb;cost=chk.used+fb.used;counts["old_fallback"]+=1
    else:
     old=chk;cost=chk.used
   assert 0<=cost<=4096;grade(c,desc,old)
   calls=[];original_recheck=dev.recheck;original_evaluate=dev.evaluate
   def traced_recheck(c,receipt,cap):
    ans=original_recheck(c,receipt,cap);calls.append(("R",c,receipt,cap,ans));return ans
   def traced_evaluate(c,cap,*,mode):
    ans=original_evaluate(c,cap,mode=mode);calls.append(("E",c,cap,mode,ans));return ans
   with patch.object(dev,"recheck",traced_recheck),patch.object(dev,"evaluate",traced_evaluate):
    out=step(runner,c)
   valid_selection(out,4096);grade(c,desc,out.decision)
   assert quality(base)==quality(old)==quality(out.decision)
   assert out.recheck_calls==sum(k[0]=="R" for k in calls) and out.full_calls==sum(k[0]=="E" for k in calls)
   assert out.used==sum(k[-1].used for k in calls)
   should_check=(pos>1 and keys[-1][0]!="UNKNOWN" and keys[-1][1]==desc["input"])
   if should_check:
    assert out.route=="RECHECKED" and len(calls)==1 and calls[0][0]=="R" and quality(calls[0][-1])==quality(out.decision)
   else:
    assert out.route==("INITIAL" if pos==1 or keys[-1][0]=="UNKNOWN" else "UNMATCHED")
    assert len(calls)==1 and calls[0][0]=="E" and calls[0][2]==4096 and calls[0][3]==mode
    if chk is not None:
     assert chk.status=="UNKNOWN" and chk.used==0;counts["avoided_zero_tick_recheck"]+=1
   keys.append((out.decision.status,desc["input"]))
   counts.update(direct_ticks=direct,old_ticks=cost,selector_ticks=out.used,selector_rechecks=out.recheck_calls,selector_full=out.full_calls,decided=out.decision.status!="UNKNOWN",unknown=out.decision.status=="UNKNOWN")
   labels[out.decision.status]+=1
   rows.append([series,mode,pos,key,base.status,base.reason,hashlib.sha256(base.binding).hexdigest(),base.used,cost,out.used,out.route])
   full_rows.append(dict(series=series,mode=mode,position=pos,case=key,baseline=serial(base),unconditional=serial(old),recheck=serial(chk),fallback=serial(fb),unconditional_total_ticks=cost,selector=serial(out.decision),selector_total_ticks=out.used,route=out.route,recheck_calls=out.recheck_calls,full_calls=out.full_calls,selector_calls=[x[0] for x in calls]))
   prev=None if old.status=="UNKNOWN" else old
  cells.append(dict(series=series,mode=mode,**dict(counts)));tally.update(counts)
digest=sha(packed(rows));assert digest=="30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930"
assert len(rows)==72 and labels=={"ALLOW":54,"DENY":12,"UNKNOWN":6}
assert (tally["direct_ticks"],tally["old_ticks"],tally["selector_ticks"])==(22371,15806,15806)
assert (tally["old_recheck"],tally["selector_rechecks"],tally["avoided_zero_tick_recheck"],tally["selector_full"])==(57,24,33,48)
# Adversarial type handling, no foreign dunder calls. Include str subclass even for optional fields.
class Hostile:
 def bad(self,*a,**kw):raise AssertionError("untrusted conversion/comparison")
 __eq__=__ne__=__hash__=__str__=__repr__=__bool__=__len__=__lt__=bad
class StrHostile(str):
 __eq__=__ne__=__hash__=__str__=__repr__=__bool__=Hostile.bad
class EvilField(dev.FieldInput):
 __eq__=__ne__=__hash__=__repr__=Hostile.bad
class Foreign(Enum): PRESENT="present"
g=case(plan["cases"]["old_worm_female"])
k=sel._exact_key(g);fieldnames=("schema","tissue","organism","presence","value","availability","profile_complete")
tests=Counter()
for mode in plan["modes"]:
 s=maker(mode)
 for name,bad in list(product(fieldnames,[Hostile(),StrHostile("foreign")]))+[("presence",Foreign.PRESENT),("profile_complete",1),("availability",Foreign.PRESENT)]:
  assert step(s,g).decision.status=="ALLOW"
  broken=replace(g,**{name:bad})
  assert sel._exact_key(broken) is None and not sel._same_key(sel._exact_key(broken),k)
  with patch.object(dev,"recheck",side_effect=AssertionError("invalid input must not recheck")):
   out=step(s,broken)
  unknown(out.decision);valid_selection(out,4096);assert out.route=="UNMATCHED" and out.full_calls==1 and out.recheck_calls==0
  tests["foreign_field"]+=1;assert step(s,g).route=="INITIAL"
 for bad in (Hostile(),EvilField(*[getattr(g,n) for n in fieldnames])):
  step(s,g)
  with patch.object(dev,"recheck",side_effect=AssertionError("foreign outer input recheck")):out=step(s,bad)
  assert out.route=="UNMATCHED" and out.full_calls==1;unknown(out.decision);tests["foreign_outer"]+=1
 for name,val in zip(fieldnames,("7.1.0","cell line","NCBITaxon:9606",dev.Presence.ABSENT,"PATO:0000384",dev.Availability.UNASSESSED,False)):
  changed=replace(g,**{name:val})
  assert sel._exact_key(changed) is not None and not sel._same_key(k,sel._exact_key(changed))
  step(s,g)
  with patch.object(dev,"recheck",side_effect=AssertionError("different field recheck")):out=step(s,changed)
  assert out.route=="UNMATCHED" and out.full_calls==1 and quality(out.decision)==quality(dev.evaluate(changed,4096,mode=mode));tests["different_field"]+=1
 for stream,principal in ((Hostile(),PR),(SC,StrHostile(PR)),("alternate",PR),(SC,"other"),(None,PR)):
  step(s,g)
  with patch.object(dev,"recheck",side_effect=AssertionError("outscope recheck")),patch.object(dev,"evaluate",side_effect=AssertionError("outscope eval")):out=step(s,g,stream=stream,principal=principal)
  assert out.route=="OUTSIDE_STREAM" and out.used==out.recheck_calls==out.full_calls==0;unknown(out.decision);assert step(s,g).route=="INITIAL";tests["outscope"]+=1
 for invalid_cap in (-1,True,0.5,Hostile()):
  step(s,g)
  with patch.object(dev,"recheck",side_effect=AssertionError("invalid cap recheck")),patch.object(dev,"evaluate",side_effect=AssertionError("invalid cap evaluate")):
   try:step(s,g,invalid_cap)
   except ValueError:pass
   else:raise AssertionError("invalid cap accepted")
  assert step(s,g).route=="INITIAL";tests["invalid_cap"]+=1
 a=maker(mode);b=maker(mode);assert step(a,g).route=="INITIAL" and step(b,g).route=="INITIAL"
 try:a.step(g,4096,stream=SC,principal=PR,receipt=step(b,g).decision)
 except TypeError:pass
 else:raise AssertionError("receipt ingress")
 tests["fresh_and_ingress"]+=1
 full=dev.evaluate(g,4096,mode=mode);need=full.used;check=dev.recheck(g,full,4096).used
 for cap in (0,need-1,need):
  h=maker(mode);out=step(h,g,cap);valid_selection(out,cap)
  if cap<need:unknown(out.decision);assert step(h,g).route=="INITIAL"
  else:assert quality(out.decision)==quality(full)
  tests["initial_boundary"]+=1
 for cap in (0,check-1,check):
  h=maker(mode);step(h,g);out=step(h,g,cap);valid_selection(out,cap)
  if cap<check:unknown(out.decision);assert out.route=="FALLBACK" and step(h,g).route=="INITIAL"
  else:assert quality(out.decision)==quality(full) and out.route=="RECHECKED"
  tests["recheck_boundary"]+=1
 # corrupt both proof and cut; change the input-binding bytes separately.
 wrong=dev.evaluate(case(plan["cases"]["new_worm_female"]),4096,mode=mode)
 invalids=[replace(full,allow=replace(full.allow,certificate=(5,))),replace(full,deny=replace(full.deny,certificate=frozenset())),replace(full,binding=wrong.binding),object()]
 for bad in invalids:
  unusable=dev.recheck(g,bad,4096);unknown(unusable);required=unusable.used+need
  for cap in (0,required-1,required,4096):
   h=maker(mode);step(h,g);h._receipt=bad
   expected_rc=dev.recheck(g,bad,cap);unknown(expected_rc);expected_fb=dev.evaluate(g,cap-expected_rc.used,mode=mode)
   real_rc=dev.recheck;real_ev=dev.evaluate
   with patch.object(dev,"recheck",wraps=real_rc) as cr,patch.object(dev,"evaluate",wraps=real_ev) as ce:
    out=step(h,g,cap)
   cr.assert_called_once_with(g,bad,cap);ce.assert_called_once_with(g,cap-expected_rc.used,mode=mode);valid_selection(out,cap)
   assert out.route=="FALLBACK" and out.recheck_reason==expected_rc.reason and out.used==expected_rc.used+expected_fb.used and quality(out.decision)==quality(expected_fb)
   if cap<required:unknown(out.decision);assert step(h,g).route=="INITIAL"
   else:assert quality(out.decision)==quality(full)
   tests["corrupt_fallback_boundary"]+=1
 # unknown direct should clear and next call be INITIAL; deliberately malformed retained key also cannot recheck.
 h=maker(mode);step(h,g);u=case(plan["cases"]["new_unobserved_field"]);unknown(step(h,u).decision);assert step(h,g).route=="INITIAL";tests["unknown_reset"]+=1
 for bad in (Hostile(),tuple([Hostile()]*7),(g.schema,g.tissue,g.organism,Hostile(),g.value,g.availability,True)):
  h=maker(mode);step(h,g);h._key=bad
  with patch.object(dev,"recheck",side_effect=AssertionError("bad retained key")):out=step(h,g)
  assert out.route=="UNMATCHED" and quality(out.decision)==quality(full);tests["invalid_retained_key"]+=1
 # frozen key should retain immutable values even if original FieldInput is externally object.__setattr__d.
 c=replace(g);h=maker(mode);step(h,c);object.__setattr__(c,"schema","7.1.0")
 out=step(h,c);assert out.route=="UNMATCHED" and out.decision.status=="DENY";tests["key_snapshot"]+=1
 # independent broad all 2*3*6*2 profile patterns, plus unsupported tissue, etc. Repeated exact valid or invalid typed case.
 for vv,org,(pr,val,av),complete in product(("5.2.0","7.1.0"),(None,"NCBITaxon:6239","NCBITaxon:9606"),((dev.Presence.PRESENT,"PATO:0000383",dev.Availability.AVAILABLE),(dev.Presence.PRESENT,"PATO:0000384",dev.Availability.AVAILABLE),(dev.Presence.PRESENT,"unknown",dev.Availability.UNAVAILABLE),(dev.Presence.ABSENT,None,dev.Availability.UNASSESSED),(dev.Presence.UNOBSERVED,None,dev.Availability.UNASSESSED),(dev.Presence.PRESENT,"unknown",dev.Availability.AVAILABLE)),(True,False)):
  c=dev.FieldInput(vv,"tissue",org,pr,val,av,complete);d=dev.evaluate(c,4096,mode=mode);h=maker(mode)
  x=step(h,c);y=step(h,replace(c));assert quality(d)==quality(x.decision)==quality(y.decision);valid_selection(x,4096);valid_selection(y,4096)
  assert x.route=="INITIAL" and y.route==("INITIAL" if d.status=="UNKNOWN" else "RECHECKED");tests["broader_profile_repeated_pairs"]+=1
print(json.dumps(dict(tests_run=r.testsRun,test_errors=len(r.errors),test_failures=len(r.failures),test_skips=len(r.skipped),draft_pins=draft_pins,rows_sha256=digest,full_rows_sha256=hashlib.sha256(encode(full_rows)).hexdigest(),canonical_digest_rows=rows,labels=labels,total=tally,per_cell=cells,extra_checks=tests,python=sys.version),separators=(",",":")))