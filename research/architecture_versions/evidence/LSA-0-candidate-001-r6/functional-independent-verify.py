import sys,json,hashlib,types,ast,collections,itertools,os
from itertools import product
def sha(s): return hashlib.sha256(s.encode("utf8")).hexdigest()
def packed(x):return json.dumps(x,ensure_ascii=True,separators=(",",":"))
def encode(x):return json.dumps(x,ensure_ascii=True,separators=(",",":"),sort_keys=True).encode()
def file_blob(raw):
 b=raw.encode("utf8");return hashlib.sha1(b"blob "+str(len(b)).encode()+bytes([0])+b).hexdigest()
packet_text=sys.argv[1];payload=json.loads(packet_text);plan=payload["plan"]
src={i["path"]:{"source":i["source"],"blob":i["blob"],"sha256":i["sha256"]} for i in payload["sources"]}
measure={"source_pins":plan["source_sha"]}
assert sys.flags.isolated==sys.flags.no_site==1 and sys.dont_write_bytecode
assert sha(packet_text)=="d65a58e1fec50258b9dbf486c00da7938fd24458a510f902899ceafca867ac47"
assert hashlib.sha256(encode(plan)).hexdigest()=="621494c1d370a4b80d0e4456a5c448124424afdc7b908932cb29a923174c8ce6"
assert plan["cap"]==4096 and len(src)==6 and plan["fixed_main"]=="f06caa62b418f3c6d280a46b4362709b1b485c9c"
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
from unittest.mock import patch
from dataclasses import replace
from enum import Enum
from collections import Counter
import builtins
oldraw,newraw,test=payload["old"],payload["new"],payload["tests"]
assert (sha(oldraw),file_blob(oldraw))==("963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165","3cf4aec557ccef44792a4fce63c4dfe983bcc872")
assert (sha(newraw),file_blob(newraw),len(newraw.encode()))==("0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc","55eb827ac82d448fb3c93ed680b5e508b5b62b76",6373)
assert (sha(test),file_blob(test))==("81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847","fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e")
def strip_same(text):
 tree=ast.parse(text);fn=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_same_key"];assert len(fn)==1
 n=fn[0];ln=text.splitlines(keepends=True);outside=("".join(ln[:n.lineno-1]),"".join(ln[n.end_lineno:]))
 tree.body.remove(n);return outside,ast.dump(tree,include_attributes=False)
assert strip_same(oldraw)==strip_same(newraw)
def make_module(name,text):
 m=module(name,False);m.__file__="<fixed-private>"+name;exec(compile(text,m.__file__,"exec"),m.__dict__);return m
old=make_module("reproduction.selector_old_independent",oldraw)
new=make_module("reproduction.selector_new_independent",newraw)
# Truth table oracle; only evaluate exact reference types, not foreign methods.
valid=[lambda v:type(v) is str,lambda v:type(v) is str,lambda v:v is None or type(v) is str,
       lambda v:type(v) is dev.Presence,lambda v:v is None or type(v) is str,lambda v:type(v) is dev.Availability,
       lambda v:type(v) is bool]
def oracle(a,b):
 if type(a) is not tuple or type(b) is not tuple or len(a)!=7 or len(b)!=7:return False
 if not all(valid[i](v) for i,v in enumerate(a)) or not all(valid[i](v) for i,v in enumerate(b)):return False
 return all((x is y if i in (3,5,6) else x==y) for i,(x,y) in enumerate(zip(a,b)))
poison_calls=Counter()
class Poison:
 def bad(self,*a,**kw):poison_calls["foreign"]+=1;raise AssertionError("unexpected foreign invocation")
 __eq__=__ne__=__hash__=__str__=__repr__=__bool__=__len__=__getitem__=__iter__=bad
class BadStr(str):
 __eq__=__ne__=__hash__=__str__=__repr__=__bool__=Poison.bad
class BadTuple(tuple):
 __eq__=__hash__=__repr__=__len__=__iter__=__getitem__=Poison.bad
class Other(Enum): PRESENT="present"; AVAILABLE="available"
vals=[("5.2.0","7.1.0"),("tissue","other"),(None,"NCBITaxon:6239"),(dev.Presence.PRESENT,dev.Presence.ABSENT),
      (None,"unknown"),(dev.Availability.AVAILABLE,dev.Availability.UNASSESSED),(True,False)]
keys=list(product(*vals));assert len(keys)==128
tests=Counter()
def compare(a,b,tag):
 w=oracle(a,b);assert old._same_key(a,b) is w and new._same_key(a,b) is w;tests[tag]+=1
for a,b in product(keys,repeat=2):compare(a,b,"exact_typed_cartesian_pairs")
good=case(plan["cases"]["old_worm_female"]);key=old._exact_key(good)
def mod(k,i,x):return k[:i]+(x,)+k[i+1:]
for i in range(7):
 for v in (Poison(),BadStr("x"),Other.PRESENT if i==3 else Other.AVAILABLE,1):
  for a,b in ((mod(key,i,v),key),(key,mod(key,i,v))):compare(a,b,"foreign_slot_side")
for b in [None,[],Poison(),BadTuple(key),key[:-1],key+(None,),()]:
 compare(key,b,"foreign_shape");compare(b,key,"foreign_shape")
# Independent guard tracing: shadow only module-global type with delegating wrapper,
# then a poison in any late slot is never inspected after earlier distinct valid pair.
different=("7.1.0","other","NCBITaxon:9606",dev.Presence.ABSENT,"unknown",dev.Availability.UNASSESSED,False)
for i in range(6):
 for j in range(i+1,7):
  bomb=Poison();changed=mod(mod(key,i,different[i]),j,bomb);observed=[]
  def tracked_type(x):
   observed.append(id(x));return builtins.type(x)
  for a,b in ((key,changed),(changed,key)):
   with patch.object(new,"type",tracked_type,create=True):assert new._same_key(a,b) is False
   assert id(bomb) not in observed;compare(a,b,"early_distinct_late_poison");tests["skip_late_type_observed"]+=1
assert not poison_calls
SC,PR="independent-early-stream","trusted-only-principal"
def fresh(m,mode):return m.RecheckSelector(stream=SC,principal=PR,mode=mode)
def selection_tuple(d):return (d.decision,d.route,d.recheck_calls,d.recheck_ticks,d.full_calls,d.full_ticks,d.recheck_reason,d.used)
ev=dev.evaluate;rc=dev.recheck
def traced(r,c,cap=4096,stream=SC,principal=PR):
 calls=[]
 def ee(q,k,*,mode):
  assert q is c;out=ev(q,k,mode=mode);calls.append(("E",k,mode,out));return out
 def rr(q,receipt,k):
  assert q is c;out=rc(q,receipt,k);calls.append(("R",k,receipt,out));return out
 with patch.object(dev,"evaluate",ee),patch.object(dev,"recheck",rr):
  try:o=r.step(c,cap,stream=stream,principal=principal)
  except ValueError as exc:
   assert not calls and r._key is r._receipt is None
   return (("ValueError",str(exc)),tuple(calls))
 if o.decision.status=="UNKNOWN":assert o.decision.allow is o.decision.deny is None and r._key is r._receipt is None
 else:assert r._receipt==o.decision and r._key is not None
 assert o.used==sum(x[-1].used for x in calls) and 0<=o.used<=cap
 assert o.recheck_calls==sum(x[0]=="R" for x in calls) and o.full_calls==sum(x[0]=="E" for x in calls)
 if o.route=="FALLBACK":assert [x[0] for x in calls]==["R","E"] and calls[1][1]==cap-calls[0][-1].used
 return (selection_tuple(o),tuple(calls))
def eqstep(pair,c,cap=4096,**kw):
 a=traced(pair[0],c,cap,**kw);b=traced(pair[1],c,cap,**kw)
 assert a==b and pair[0]._receipt==pair[1]._receipt and pair[0]._key==pair[1]._key
 return a[0],a[1]
rows=[];cells=[];totals=Counter();labels=Counter()
for series,names in plan["sequences"].items():
 for mode in plan["modes"]:
  pair=(fresh(old,mode),fresh(new,mode));prev=None;cnt=Counter();visits=[]
  # Function-entry instrumentation only; underlying branch/count derivation from real args.
  shape_old=old._key_shape;shape_new=new._key_shape;same_old=old._same_key;same_new=new._same_key
  def sh1(k):cnt["old_shape_calls"]+=1;return shape_old(k)
  def sh2(k):cnt["new_shape_calls"]+=1;return shape_new(k)
  def sm1(a,b):
   cnt["old_same_calls"]+=1
   return same_old(a,b)
  def sm2(a,b):
   cnt["new_same_calls"]+=1
   # Here all actual fixture operands are well-formed primitive tuples.
   assert all(valid[i](v) for i,v in enumerate(a)) and all(valid[i](v) for i,v in enumerate(b))
   first=next((i+1 for i,(x,y) in enumerate(zip(a,b)) if (x is not y if i in (3,5,6) else x!=y)),7)
   visits.append(first)
   return same_new(a,b)
  with patch.object(old,"_key_shape",sh1),patch.object(new,"_key_shape",sh2),patch.object(old,"_same_key",sm1),patch.object(new,"_same_key",sm2):
   for pos,k in enumerate(names,1):
    desc=plan["cases"][k];c=case(desc)
    base=ev(c,4096,mode=mode);grade(c,desc,base);bound(base)
    if prev is None:prior=ev(c,4096,mode=mode);ut=prior.used
    else:
     checked=rc(c,prev,4096);bound(checked);cnt["unconditional_rechecks"]+=1
     if checked.status=="UNKNOWN":
      assert checked.allow is checked.deny is None
      prior=ev(c,4096-checked.used,mode=mode);bound(prior,4096-checked.used);ut=checked.used+prior.used;cnt["unconditional_fallbacks"]+=1
     else:prior=checked;ut=checked.used
    grade(c,desc,prior);out,tr=eqstep(pair,c);decision=out[0];grade(c,desc,decision);bound(decision)
    assert all(getattr(base,k)==getattr(prior,k)==getattr(decision,k) for k in ("status","reason","binding","allow","deny"))
    assert ut==out[-1] and 0<=ut<=4096
    labels[decision.status]+=1
    cnt.update(direct_ticks=base.used,unconditional_ticks=ut,selector_ticks=out[-1],rechecks=out[2],evaluate=out[4],requests=1)
    rows.append([series,mode,pos,k,base.status,base.reason,hashlib.sha256(base.binding).hexdigest(),base.used,ut,out[-1],out[1]])
    prev=prior if prior.status!="UNKNOWN" else None
  cnt["old_predicates"]=7*cnt["old_shape_calls"];cnt["new_predicates"]=7*cnt["new_shape_calls"]+2*sum(visits)
  cnt["comparisons_each"]=sum(visits);totals.update(cnt)
  cells.append({"series":series,"mode":mode,**dict(cnt),"actual_first_visits":visits})
assert sha(packed(rows))=="30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930"
assert labels=={"ALLOW":54,"DENY":12,"UNKNOWN":6}
assert [totals[k] for k in ("old_shape_calls","new_shape_calls","old_predicates","new_predicates","comparisons_each","old_same_calls","new_same_calls")]==[186,72,1302,996,246,57,57]
assert [totals[k] for k in ("direct_ticks","unconditional_ticks","selector_ticks","unconditional_rechecks","rechecks","evaluate")]==[22371,15806,15806,57,24,48]
for mode in plan["modes"]:
 pair=(fresh(old,mode),fresh(new,mode));base=ev(good,4096,mode=mode);need=base.used;checkneed=rc(good,base,4096).used
 for name,val in zip(("schema","tissue","organism","presence","value","availability","profile_complete"),different):
  eqstep(pair,good)
  o,_=eqstep(pair,replace(good,**{name:val}));assert o[1]=="UNMATCHED";tests["different_slot_step"]+=1
  eqstep(pair,good)
  o,_=eqstep(pair,replace(good,**{name:Poison()}));assert o[0].status=="UNKNOWN" and o[1]=="UNMATCHED";tests["poison_current"]+=1
 for i in range(7):
  eqstep(pair,good)
  for r in pair:r._key=mod(key,i,Poison())
  o,_=eqstep(pair,good);assert o[1]=="UNMATCHED";tests["poison_prior"]+=1
 for kw in [{"stream":"outside"},{"principal":"outside"},{"principal":Poison()},{"stream":BadStr(SC)}]:
  eqstep(pair,good);o,_=eqstep(pair,good,**kw);assert o[1]=="OUTSIDE_STREAM" and o[-1]==0;tests["scope"]+=1
 for cap in (False,-1,1.0,Poison()):
  eqstep(pair,good);o,_=eqstep(pair,good,cap);assert o[0]=="ValueError";tests["bad_scope_cap"]+=1
 for cap in (0,need-1,need):
  pair=(fresh(old,mode),fresh(new,mode));o,_=eqstep(pair,good,cap);assert (o[0].status=="ALLOW")== (cap==need);tests["initial_boundary"]+=1
 for cap in (0,checkneed-1,checkneed):
  eqstep(pair,good);o,_=eqstep(pair,good,cap);assert (o[0].status=="ALLOW")== (cap==checkneed);tests["recheck_boundary"]+=1
 wrong=ev(case(plan["cases"]["new_worm_female"]),4096,mode=mode)
 for bad in (replace(base,allow=replace(base.allow,certificate=(5,))),replace(base,deny=replace(base.deny,certificate=frozenset())),replace(base,binding=wrong.binding),object()):
  cost=rc(good,bad,4096).used;required=need+cost
  for cap in (0,required-1,required,4096):
   eqstep(pair,good)
   for r in pair:r._receipt=bad
   o,trace=eqstep(pair,good,cap)
   assert o[1]=="FALLBACK" and (o[0].status=="ALLOW")== (cap>=required)
   assert trace[1][1]==cap-trace[0][-1].used
   tests["bad_receipt_fallback"]+=1
 # Different first field and trailing injected corrupt retained tuple -> evaluate, no stale auth.
 eqstep(pair,good)
 for r in pair:r._key=mod(mod(key,0,"7.1.0"),6,Poison())
 o,_=eqstep(pair,good);assert o[1]=="UNMATCHED" and o[0].status=="ALLOW";tests["early_mismatch_malformed_prior"]+=1
 assert eqstep(pair,good)[0][1]=="RECHECKED";tests["post_fault_normal"]+=1
assert not poison_calls
print(json.dumps({"python":sys.version.split()[0],"outside_same_key_bytes_ast_identical":True,"canonical_rows_sha256":sha(packed(rows)),"labels_each":labels,"totals":totals,"per_cell":cells,"independent_boundary_counts":tests,"foreign_calls":poison_calls,"canonical_rows":rows,"physical":"NOT_RUN"},separators=(",",":")))