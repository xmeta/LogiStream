import ast,collections,dataclasses,enum,hashlib,json,sys,types,unittest
from unittest.mock import patch
from dataclasses import replace
assert sys.dont_write_bytecode and sys.flags.isolated and sys.flags.no_site
payload=json.loads(sys.argv[1])
for package in ("reproduction","logistream","logistream.core","tests"):
    m=types.ModuleType(package);m.__path__=[];m.__package__=package;sys.modules[package]=m
    if "." in package:
        parent,child=package.rsplit(".",1);setattr(sys.modules[parent],child,m)
def digest(source):
    raw=source.encode()
    return dict(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),
                blob=hashlib.sha1(("blob "+str(len(raw))+"\0").encode("ascii")+raw).hexdigest())
def module(name,source,tree=None):
    parent,child=name.rsplit(".",1)
    m=types.ModuleType(name);m.__package__=parent;m.__file__="<memory:"+name+">"
    sys.modules[name]=m;setattr(sys.modules[parent],child,m)
    exec(compile(source if tree is None else tree,m.__file__,"exec"),m.__dict__)
    return m
pins=[]
for item in payload["sources"]:
    d=digest(item["source"])
    assert (d["sha256"],d["blob"])==(item["sha256"],item["blob"]),item["path"]
    module(item["path"][:-3].replace("/","."),item["source"])
    pins.append(dict(path=item["path"],**d))
old_text,new_text,test_text=payload["old"],payload["new"],payload["tests"]
old_d,new_d,test_d=map(digest,(old_text,new_text,test_text))
assert old_d["sha256"]=="963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165"
assert test_d["sha256"]=="81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847"
# Verify byte identity outside exactly one function, and AST elsewhere.
split=lambda text:(text[:text.index("def _same_key(")],text[text.index("\n\n@dataclass",text.index("def _same_key(")):])
assert split(old_text)==split(new_text)
def noncomparison_tree(source):
    tree=ast.parse(source)
    tree.body=[n for n in tree.body if not (isinstance(n,ast.FunctionDef) and n.name=="_same_key")]
    return ast.dump(tree)
assert noncomparison_tree(old_text)==noncomparison_tree(new_text)

p=sys.modules["reproduction.cellxgene_sex_profile_dev"]
old=module("reproduction.cellxgene_recheck_selector_dev",old_text)
new=module("reproduction.cellxgene_recheck_selector_early_private",new_text)
t=module("tests.test_cellxgene_recheck_selector_dev",test_text)
suite_counts={}
for name,selector in (("old",old),("new",new)):
    t.selector=selector
    result=unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromModule(t))
    assert result.wasSuccessful() and result.testsRun==6 and not result.skipped
    suite_counts[name]=result.testsRun
t.selector=old
plan=payload["plan"]
assert {k:list(v) for k,v in t.SEQUENCES.items()}==plan["sequences"]
assert list(t.MODES)==plan["modes"] and t.CAP==plan["cap"]==4096
for name,(c,label,rule,facts) in t.CASES.items():
    expected=plan["cases"][name]
    assert [c.schema,c.tissue,c.organism,c.presence.name,c.value,c.availability.name,c.profile_complete]==expected["input"]
    assert (label,rule,sorted(facts))==(expected["expect"],expected["positive_rule"],expected["facts"])

def fresh(s,mode):
    return s.RecheckSelector(stream=t.STREAM,principal=t.PRINCIPAL,mode=mode)
def snapshot(r):
    return (r.decision,r.route,r.recheck_calls,r.recheck_ticks,r.full_calls,r.full_ticks,r.recheck_reason,r.used)
actual_eval=p.evaluate;actual_recheck=p.recheck
def traced_step(r,case,cap,stream=t.STREAM,principal=t.PRINCIPAL):
    trace=[]
    def full(c,b,*,mode="whole"):
        assert c is case
        d=actual_eval(c,b,mode=mode)
        trace.append(("evaluate",b,mode,d))
        return d
    def recheck(c,receipt,b):
        assert c is case
        d=actual_recheck(c,receipt,b)
        trace.append(("recheck",b,d))
        return d
    with patch.object(p,"evaluate",full),patch.object(p,"recheck",recheck):
        try:
            result=r.step(case,cap,stream=stream,principal=principal)
        except (TypeError,ValueError) as exc:
            return ("EXCEPTION",type(exc).__name__,str(exc)),trace
    assert result.recheck_calls==sum(x[0]=="recheck" for x in trace)
    assert result.full_calls==sum(x[0]=="evaluate" for x in trace)
    assert result.used==sum(x[-1].used for x in trace) <= cap
    assert all(x[-1].used<=x[1] for x in trace)
    if result.decision.status=="UNKNOWN":
        assert result.decision.allow is result.decision.deny is None
        assert r._key is r._receipt is None
    if result.route=="FALLBACK":
        assert len(trace)==2 and trace[0][0]=="recheck" and trace[1][0]=="evaluate"
        assert trace[1][1]==cap-trace[0][-1].used
    return snapshot(result),trace
def equal_step(pair,case,cap=t.CAP,stream=t.STREAM,principal=t.PRINCIPAL):
    a,at=traced_step(pair[0],case,cap,stream,principal)
    b,bt=traced_step(pair[1],case,cap,stream,principal)
    assert a==b and at==bt
    # Only valid retained keys/actual native immutable Decision, never compare a poison.
    assert pair[0]._key==pair[1]._key and pair[0]._receipt==pair[1]._receipt
    return a,at
rows=[]; cells=[]
for series,names in t.SEQUENCES.items():
    for mode in t.MODES:
        pair=(fresh(old,mode),fresh(new,mode));prev=None;counts=collections.Counter()
        for i,name in enumerate(names,1):
            c=t.CASES[name][0]
            direct=actual_eval(c,t.CAP,mode=mode)
            unconditional,ut,retry,fb,rt,it,ft=t.unconditional(c,prev,mode,t.CAP)
            res,tr=equal_step(pair,c)
            d,route,rcc,rct,fc,ftc,rr,used=res
            assert t.quality(direct)==t.quality(unconditional)==t.quality(d)
            assert used==ut and route==t.EXPECTED_ROUTES[series][i-1]
            counts.update(requests=1,decided=int(d.status!="UNKNOWN"),unknown=int(d.status=="UNKNOWN"),
                          direct_ticks=direct.used,unconditional_ticks=ut,selector_ticks=used,
                          unconditional_rechecks=retry,unconditional_fallbacks=fb,
                          selector_rechecks=rcc,selector_full=fc)
            counts["route_"+route]+=1
            rows.append([series,mode,i,name,d.status,d.reason,hashlib.sha256(d.binding).hexdigest(),
                         direct.used,ut,used,route])
            prev=unconditional if unconditional.status!="UNKNOWN" else None
        assert (counts["unconditional_rechecks"],counts["unconditional_fallbacks"])==t.UNCONDITIONAL_COUNTS[series]
        cells.append(dict(series=series,mode=mode,**counts))
rows_sha=hashlib.sha256(json.dumps(rows,separators=(",",":")).encode()).hexdigest()
assert rows_sha=="30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930"
assert sum(x["requests"] for x in cells)==72
assert sum(x["decided"] for x in cells)==66 and sum(x["unknown"] for x in cells)==6

# Explicit hostile-key boundary: no foreign comparison, hashing, conversion or indexing.
hostile_calls=collections.Counter()
def prohibited(name):
    hostile_calls[name]+=1
    raise AssertionError("foreign "+name)
class Bomb:
    def __eq__(self,other): return prohibited("eq")
    def __ne__(self,other): return prohibited("ne")
    def __hash__(self): return prohibited("hash")
    def __str__(self): return prohibited("str")
    def __repr__(self): return prohibited("repr")
    def __bool__(self): return prohibited("bool")
    def __len__(self): return prohibited("len")
    def __getitem__(self,index): return prohibited("getitem")
    def __iter__(self): return prohibited("iter")
class FakeStr(str):
    __eq__=Bomb.__eq__;__ne__=Bomb.__ne__;__hash__=Bomb.__hash__
    __str__=Bomb.__str__;__repr__=Bomb.__repr__;__bool__=Bomb.__bool__
class FakeTuple(tuple):
    __eq__=Bomb.__eq__;__ne__=Bomb.__ne__;__hash__=Bomb.__hash__
    __str__=Bomb.__str__;__repr__=Bomb.__repr__;__bool__=Bomb.__bool__
    __len__=Bomb.__len__;__getitem__=Bomb.__getitem__;__iter__=Bomb.__iter__
class ForeignPresence(enum.Enum):
    PRESENT=p.Presence.PRESENT.value
class ForeignAvailability(enum.Enum):
    AVAILABLE=p.Availability.AVAILABLE.value
good=t.CASES["old_worm_female"][0]
key=old._exact_key(good)
assert key==new._exact_key(good)
different=(t.NEW,"cell line",t.HUMAN,p.Presence.ABSENT,"unknown",p.Availability.UNASSESSED,False)
def change(key,i,v):
    return key[:i]+(v,)+key[i+1:]
comparisons=collections.Counter()
def compare(a,b,expected,label):
    assert old._same_key(a,b) is new._same_key(a,b) is expected
    comparisons[label]+=1
compare(key,key,True,"exact")
for i in range(7):
    altered=change(key,i,different[i])
    compare(key,altered,False,"distinct")
    compare(altered,key,False,"distinct")
    for side in (0,1):
        bad=change(key,i,Bomb())
        both=[key,key];both[side]=bad
        compare(*both,False,"foreign_each_side")
        # Each possible early mismatch with a later poison, both orientations.
        for j in range(i+1,7):
            bad=change(altered,j,Bomb())
            both=[key,key];both[side]=bad
            compare(*both,False,"different_then_later_foreign")
for bad in (None,[],Bomb(),FakeTuple(key),(),key[:-1],key+(False,)):
    compare(key,bad,False,"shape_right")
    compare(bad,key,False,"shape_left")
for i,bad in ((0,FakeStr(t.OLD)),(1,FakeStr("tissue")),(2,FakeStr(t.WORM)),
              (3,ForeignPresence.PRESENT),(4,FakeStr(t.FEMALE)),
              (5,ForeignAvailability.AVAILABLE),(6,1),(6,0),(2,False),(4,False)):
    k=change(key,i,bad)
    compare(k,key,False,"spoof_left");compare(key,k,False,"spoof_right")
for i in (2,4):
    k=change(key,i,None)
    compare(k,k,True,"optional_none_same")
    compare(key,k,False,"optional_none_distinct");compare(k,key,False,"optional_none_distinct")
assert not hostile_calls
# Actual selector state injection and budget/receipt boundaries, not fabricated production auth.
boundaries=collections.Counter()
for mode in t.MODES:
    pair=(fresh(old,mode),fresh(new,mode))
    expected=actual_eval(good,t.CAP,mode=mode)
    other=actual_eval(t.CASES["new_worm_female"][0],t.CAP,mode=mode)
    full_need=expected.used;check_need=actual_recheck(good,expected,t.CAP).used
    def step(case=good,cap=t.CAP,stream=t.STREAM,principal=t.PRINCIPAL,tag="setup",route=None):
        res,_=equal_step(pair,case,cap,stream,principal)
        if route is not None:
            assert res[1]==route
        boundaries[tag]+=1
        return res
    def seed():
        step()
    for i in range(7):
        seed()
        for r in pair: r._key=change(key,i,Bomb())
        assert step(tag="poison_prior_key",route="UNMATCHED")[0].status=="ALLOW"
        # A current wrong type must not dispatch any recheck.
        r=step(replace(good,**{dataclasses.fields(good)[i].name:Bomb()}),
               tag="poison_current_input",route="UNMATCHED")
        assert r[0].status=="UNKNOWN" and r[2]==0 and r[4]==1
    for bad in (None,FakeTuple(key),Bomb(),key[:-1]):
        seed()
        for r in pair:r._key=bad
        step(tag="poison_outer",route="UNMATCHED")
    for scope in (("other",t.PRINCIPAL),(t.STREAM,"other"),(Bomb(),t.PRINCIPAL),(t.STREAM,FakeStr(t.PRINCIPAL))):
        seed()
        res=step(stream=scope[0],principal=scope[1],tag="scope",route="OUTSIDE_STREAM")
        assert res[0].status=="UNKNOWN" and res[-1]==0
    for cap in (True,-1,2.0):
        seed()
        res=step(cap=cap,tag="bad_cap")
        assert res[0]=="EXCEPTION" and res[1]=="ValueError"
    for cap in (0,full_need-1,full_need):
        for r in pair:r._key=r._receipt=None
        res=step(cap=cap,tag="initial_budget",route="INITIAL")
        assert (res[0].status=="ALLOW")== (cap==full_need)
    for cap in (0,check_need-1,check_need):
        seed();res=step(cap=cap,tag="recheck_budget")
        assert res[1]==("RECHECKED" if cap==check_need else "FALLBACK")
        assert (res[0].status=="ALLOW")== (cap==check_need)
    invalid=replace(expected,allow=replace(expected.allow,certificate=(5,)))
    wrong=replace(expected,binding=other.binding)
    for bad in (invalid,wrong,object()):
        for cap in (0,t.CAP):
            seed()
            for r in pair:r._receipt=bad
            res=step(cap=cap,tag="corrupt_receipt",route="FALLBACK")
            assert (res[0].status=="ALLOW")== (cap==t.CAP)
    bad_check=actual_recheck(good,invalid,t.CAP)
    required=bad_check.used+full_need
    for cap in (required-1,required):
        seed()
        for r in pair:r._receipt=invalid
        res=step(cap=cap,tag="fallback_boundary",route="FALLBACK")
        assert (res[0].status=="ALLOW")== (cap==required)
    assert step(tag="normal_after_faults")[0].status=="ALLOW"
assert not hostile_calls

# Separately AST-instrument both frozen functions, never use counters as physical costs.
# Each counted validation is one whole field predicate (optional None-or-type counts as one).
# A compare is one guarded comparison of the two slots, not a machine-level operation.
def instrument(source,variant):
    tree=ast.parse(source)
    shape=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_key_shape")
    same=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_same_key")
    def mark(expr,label,i):
        return ast.copy_location(ast.Call(ast.Name("_record",ast.Load()),[ast.Constant(label),ast.Constant(i),expr],[]),expr)
    def entry(f,label):
        f.body.insert(0,ast.Expr(ast.Call(ast.Name("_entry",ast.Load()),[ast.Constant(label)],[])))
    shape_ret=shape.body[-1].value
    assert isinstance(shape_ret,ast.BoolOp) and len(shape_ret.values)==9
    for i in range(7):shape_ret.values[i+2]=mark(shape_ret.values[i+2],"shape_field",i)
    entry(shape,"shape_calls")
    same_ret=same.body[-1].value
    assert isinstance(same_ret,ast.BoolOp)
    if variant=="old":
        assert len(same_ret.values)==9
        for i in range(7):same_ret.values[i+2]=mark(same_ret.values[i+2],"comparison",i)
    else:
        assert len(same_ret.values)==7
        for i,group in enumerate(same_ret.values):
            assert isinstance(group,ast.BoolOp) and len(group.values)==3
            for k,label in ((0,"paired_left"),(1,"paired_right"),(2,"comparison")):
                group.values[k]=mark(group.values[k],label,i)
    entry(same,"same_calls")
    ast.fix_missing_locations(tree)
    m=module("reproduction.instrumented_"+variant,source,tree)
    counts=collections.Counter()
    def rec(label,i,value):
        counts[label]+=1;counts[label+"_"+str(i)]+=1
        return value
    def ent(label):counts[label]+=1
    m._record=rec;m._entry=ent
    return m,counts
old_i,oc=instrument(old_text,"old");new_i,nc=instrument(new_text,"new")
# Hand-listed first distinct field positions (1-based) and eligible full matches = 7.
positions={"A_same_valid":[7]*7,"B_version_context_alternation":[1,3,1,1,3,1,1],
           "C_same_version_mixed":[7,3,5,3,4]}
struct=[]
for series,names in t.SEQUENCES.items():
    visit=positions[series]
    for mode in t.MODES:
        oc.clear();nc.clear()
        runners=(fresh(old_i,mode),fresh(new_i,mode))
        for i,name in enumerate(names):
            actual=equal_step(runners,t.CASES[name][0])
            # Uninstrumented comparison in separate fixed stream is already proved above.
            assert actual[0][1]==t.EXPECTED_ROUTES[series][i]
        assert oc["same_calls"]==nc["same_calls"]==len(visit)
        assert oc["shape_calls"]==8+2*len(visit) and nc["shape_calls"]==8
        assert oc["shape_field"]==7*(8+2*len(visit)) and nc["shape_field"]==56
        assert nc["paired_left"]==nc["paired_right"]==sum(visit)
        assert oc["comparison"]==nc["comparison"]==sum(visit)
        for i in range(7):
            expected_visits=sum(v>i for v in visit)
            assert oc["comparison_"+str(i)]==nc["comparison_"+str(i)]==expected_visits
            assert nc["paired_left_"+str(i)]==nc["paired_right_"+str(i)]==expected_visits
        struct.append(dict(series=series,mode=mode,old=dict(oc),new=dict(nc)))
# Distinct slot means trailing invalid left or right fields not even validated by new comparator.
early_checks=0
for first in range(6):
    for late in range(first+1,7):
        for side in (0,1):
            oc.clear();nc.clear()
            a,b=key,key
            if side==0:a=change(change(key,first,different[first]),late,Bomb())
            else:b=change(change(key,first,different[first]),late,Bomb())
            assert old_i._same_key(a,b) is new_i._same_key(a,b) is False
            assert nc["paired_left"]==nc["paired_right"]==nc["comparison"]==first+1
            assert nc["paired_left_"+str(late)]==nc["paired_right_"+str(late)]==0
            early_checks+=1
assert not hostile_calls
totals={v:{k:sum(s[v].get(k,0) for s in struct) for k in ("shape_calls","same_calls","shape_field","paired_left","paired_right","comparison")} for v in ("old","new")}
assert totals["old"]==dict(shape_calls=186,same_calls=57,shape_field=1302,paired_left=0,paired_right=0,comparison=246)
assert totals["new"]==dict(shape_calls=72,same_calls=57,shape_field=504,paired_left=246,paired_right=246,comparison=246)
print(json.dumps(dict(python=sys.version.split()[0],no_bytecode=sys.dont_write_bytecode,pins=pins,
                      identity=dict(old=old_d,new=new_d,test=test_d,only_function="_same_key"),
                      original_suite=suite_counts,rows_sha256=rows_sha,cells=cells,
                      comparison=dict(comparisons),boundaries=dict(boundaries),
                      hostile_calls=dict(hostile_calls),structural=struct,structural_totals=totals,
                      early_suffix_validation_checks=early_checks,physical="NOT_RUN"),
                 separators=(",",":")))
