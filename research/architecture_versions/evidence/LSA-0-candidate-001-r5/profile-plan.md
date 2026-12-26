# Finite selector cProfile diagnosis — pre-execution freeze

Status: planned, NOT_RUN. Must wait for the independent physical_verifier 3-arm raw review and root's explicit start. No physical speed comparison, no production adoption or version promotion.

Fixed sources: the six exact Git blobs and SHA-256 pins of historical f06caa62b418f3c6d280a46b4362709b1b485c9c, verified read-only identical at c2e66e2c528a73f243c54d7cd88c32712cffe788 in selector functional task. Selector private file SHA-256 963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165 (computed Git blob 3cf4aec557ccef44792a4fce63c4dfe983bcc872). r3 plan canonical SHA-256 621494c1d370a4b80d0e4456a5c448124424afdc7b908932cb29a923174c8ce6; runner SHA-256 1d299eb22a401fb3c919fa2c355ae0cd75b1770d2767498285f8d7401795db67 (9048 ASCII bytes, ending newline); JSON argument bytes SHA-256 705917e78989f4f49c440fd349f7c000be657277a6ce24b646e2f1a004a01527. Native JS SHA-256 verified against empty and abc vectors. The runner/argument are frozen, not a GitHub file.

- A_same_valid and B_version_context_alternation, suspended mode, cap4096. Warmup: eight complete 8-question sequences per series/arm; 128 independent complete 8-question sequences thereafter, 1024 requests per series/arm, fresh selector per sequence, no state crossing sequence labels. Direct/selector both same case order and cap, preconstructed labels/inputs. Fixed diagnosis order B direct then selector; A selector then direct. No randomized timing or statistical physical speed trial.
- cProfile actual code-object identities (not just function names, which can collide for dataclass constructors), calls / recursive calls / inline (self) seconds / cumulative seconds for native evaluate/recheck, _exact_key/_key_shape/_same_key, Selection.__init__, RecheckSelector.__init__, step, and the respective runner. Also profile entry count, call total, sum self time and perf_counter_ns over profiled workload. Cumulative times overlap nested functions. All timings are instrumented, include profiler overhead; the overhead is not independently estimated; no unprofiled speed comparison or CPU/RSS/p95 claim.
- Warmups and all output/label/manual evidence/binding/scope checks outside the profiled window. Expected A direct 201728 logical ticks, selector 49408; A direct evaluate 1024, selector evaluate128/recheck896. B direct and selector each214400 ticks and1024 eval, recheck0. Both selector _exact_key1024, _same_key896, _key_shape2816, Selection/step1024, constructor128. No quality downgrade, 1024 full comparisons per case, 0 UNKNOWN expected in these two fixture streams. The two malformed scope checks are unprofiled and must abstain without evidence/cost.
- Only after measured call/time distribution inspect likely one-change reductions: avoiding redundant validation of a freshly exact-key-shaped local tuple while retaining exact prior-key validation and arbitrary comparison prohibition; reduce allocation only if Selection constructor evidence warrants, preserving exposed result/evidence/counters. If timing unclear, HOLD. No source modification in this card.

Reproduction payload is the JSON string built from sources/pins (r3 plan order), private selector path/source/sha256/blob, and parsed frozen r3 plan. The exact runner is below. Read-only Cloud Python -I -S -B, no filesystem writes/network/pycache/dependency installation/user PC. Provide runner text via -c and JSON via argv; no output file. Execute only after root GO.

```python
import sys, json, hashlib, types, cProfile, time, collections
assert sys.dont_write_bytecode
data=json.loads(sys.argv[1])
assert hashlib.sha256(json.dumps(data["plan"], sort_keys=True, separators=(",",":")).encode("ascii")).hexdigest()=="621494c1d370a4b80d0e4456a5c448124424afdc7b908932cb29a923174c8ce6"
for package in ("reproduction","logistream","logistream.core"):
    m=types.ModuleType(package);m.__path__=[];m.__package__=package;sys.modules[package]=m
    if "." in package:
        parent,child=package.rsplit(".",1);setattr(sys.modules[parent],child,m)
def load(item):
    path=item["path"];raw=item["source"].encode()
    sha=hashlib.sha256(raw).hexdigest()
    blob=hashlib.sha1(("blob "+str(len(raw))+"\0").encode("ascii")+raw).hexdigest()
    assert (sha,blob)==(item["sha256"],item["blob"]),path
    name=path[:-3].replace("/",".");parent,child=name.rsplit(".",1)
    mod=types.ModuleType(name);mod.__package__=parent;mod.__file__="<pinned:"+path+">"
    sys.modules[name]=mod;setattr(sys.modules[parent],child,mod)
    exec(compile(raw,mod.__file__,"exec"),mod.__dict__)
    return dict(path=path,sha256=sha,blob=blob,bytes=len(raw))
source_checks=[load(item) for item in data["sources"]]
draft=load(data["selector"])
assert draft["sha256"]=="963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165"
p=sys.modules["reproduction.cellxgene_sex_profile_dev"]
s=sys.modules["reproduction.cellxgene_recheck_selector_dev"]
plan=data["plan"];CAP=4096;MODE="suspended";WARMUP=8;MEASURED=128
assert plan["cap"]==CAP
CASES={}
for name,case in plan["cases"].items():
    schema,tissue,organism,presence,value,availability,complete=case["input"]
    CASES[name]=p.FieldInput(schema,tissue,organism,p.Presence[presence],value,p.Availability[availability],complete)
RULES=tuple((h,tuple(b)) for h,b in plan["rules"])
assert p.RULES==RULES
ATOMS=set(range(1,19))|{20,21}
PRINCIPAL="fixture-principal"
warm_labels=tuple("warmup-%03d"%i for i in range(WARMUP))
labels=tuple("profile-%03d"%i for i in range(MEASURED))
def run_direct(cases, stream_labels):
    out=[]
    for _ in stream_labels:
        for case in cases:
            out.append(p.evaluate(case,CAP,mode=MODE))
    return out
def run_selector(cases, stream_labels):
    out=[]
    for stream in stream_labels:
        selector=s.RecheckSelector(stream=stream,principal=PRINCIPAL,mode=MODE)
        for case in cases:
            out.append(selector.step(case,CAP,stream=stream,principal=PRINCIPAL))
    return out
def measure(fn,cases):
    warm=fn(cases,warm_labels)
    assert len(warm)==WARMUP*len(cases)
    del warm
    profile=cProfile.Profile()
    start=time.perf_counter_ns()
    profile.enable()
    try:
        rows=fn(cases,labels)
    finally:
        profile.disable()
    profiled_elapsed_ns=time.perf_counter_ns()-start
    entries=profile.getstats()
    target={"native.evaluate":p.evaluate,"native.recheck":p.recheck,"_exact_key":s._exact_key,
            "_key_shape":s._key_shape,"_same_key":s._same_key,"Selection.__init__":s.Selection.__init__,
            "RecheckSelector.__init__":s.RecheckSelector.__init__,"RecheckSelector.step":s.RecheckSelector.step,
            "runner":fn}
    stats={}
    for name,f in target.items():
        found=[item for item in entries if item.code is f.__code__]
        assert len(found)<=1,name
        if found:
            item=found[0]
            stats[name]=dict(calls=item.callcount,recursive=item.reccallcount,self_seconds=item.inlinetime,
                             cumulative_seconds=item.totaltime)
        else:
            stats[name]=dict(calls=0,recursive=0,self_seconds=0.0,cumulative_seconds=0.0)
    return rows,dict(profile_entries=len(entries),profile_all_calls=sum(x.callcount for x in entries),
                     profile_total_self_seconds=sum(x.inlinetime for x in entries),
                     profiled_elapsed_ns=profiled_elapsed_ns,functions=stats)
def quality(d):
    return d.status,d.reason,d.binding,d.allow,d.deny
def verify(name,d):
    expected=plan["cases"][name];F=set(expected["facts"]);case=CASES[name]
    assert type(d.used) is int and 0<=d.used<=CAP and d.status==expected["expect"]
    binding=json.loads(d.binding)
    assert binding[0]==p.PROFILE and binding[1][0]==case.schema and {x[0] for x in binding[2]}==ATOMS
    assert tuple((h,tuple(b)) for h,b in binding[3])==RULES
    assert binding[4]==[case.schema,case.tissue,case.organism,case.presence.value,case.value,case.availability.value,True]
    assert binding[5]==sorted(F) and binding[6]==[20,21]
    if d.status=="UNKNOWN":
        assert d.allow is None and d.deny is None
        return
    assert d.reason==""
    for g,e in ((20,d.allow),(21,d.deny)):
        if g==(20 if d.status=="ALLOW" else 21):
            assert e.status=="VERIFIED" and type(e.certificate) is tuple and e.certificate==(expected["positive_rule"],)
            reached=set(F)
            for i in e.certificate:
                assert type(i) is int and 0<=i<len(RULES)
                h,b=RULES[i];assert set(b)<=reached;reached.add(h)
            assert g in reached
        else:
            assert e.status=="NONDERIVED" and type(e.certificate) is frozenset and g in e.certificate
            assert not F.intersection(e.certificate) and all(type(a) is int and a in ATOMS for a in e.certificate)
            assert all(h not in e.certificate or bool(set(b)&e.certificate) for h,b in RULES)
reports={}
for series in ("B_version_context_alternation","A_same_valid"):
    names=plan["sequences"][series];cases=tuple(CASES[name] for name in names)
    assert len(cases)==8
    # Fixed order alternation for diagnosis, not a randomized physical benchmark.
    arms=("direct","selector") if series.startswith("B") else ("selector","direct")
    results={}; profiles={}
    for arm in arms:
        fn=run_direct if arm=="direct" else run_selector
        results[arm],profiles[arm]=measure(fn,cases)
    direct,selected=results["direct"],results["selector"]
    assert len(direct)==len(selected)==MEASURED*8
    counts=collections.Counter()
    for i,(d,row) in enumerate(zip(direct,selected,strict=True)):
        name=names[i%8];verify(name,d);verify(name,row.decision)
        assert quality(d)==quality(row.decision)
        assert 0<=row.used<=CAP and row.used==row.recheck_ticks+row.full_ticks
        counts.update(requests=1,decided=int(d.status!="UNKNOWN"),unknown=int(d.status=="UNKNOWN"),
                      direct_ticks=d.used,selector_ticks=row.used,selector_rechecks=row.recheck_calls,
                      selector_full=row.full_calls,selector_recheck_ticks=row.recheck_ticks,
                      selector_full_ticks=row.full_ticks)
        counts["route_"+row.route]+=1
    if series.startswith("B"):
        assert counts["direct_ticks"]==counts["selector_ticks"]==1675*MEASURED
        assert counts["selector_rechecks"]==0 and counts["selector_full"]==MEASURED*8
    else:
        assert counts["direct_ticks"]==1576*MEASURED and counts["selector_ticks"]==386*MEASURED
        assert counts["selector_rechecks"]==7*MEASURED and counts["selector_full"]==MEASURED
    # Check profiler counts against actual results and predicted selector shape.
    dprof=profiles["direct"]["functions"];sprof=profiles["selector"]["functions"]
    assert dprof["native.evaluate"]["calls"]==MEASURED*8 and dprof["native.recheck"]["calls"]==0
    assert sprof["native.evaluate"]["calls"]==counts["selector_full"]
    assert sprof["native.recheck"]["calls"]==counts["selector_rechecks"]
    assert sprof["RecheckSelector.step"]["calls"]==MEASURED*8
    assert sprof["_exact_key"]["calls"]==MEASURED*8
    assert sprof["_same_key"]["calls"]==7*MEASURED
    assert sprof["_key_shape"]["calls"]==(8+2*7)*MEASURED
    assert sprof["Selection.__init__"]["calls"]==MEASURED*8
    assert sprof["RecheckSelector.__init__"]["calls"]==MEASURED
    reports[series]=dict(order=arms,comparison=dict(counts),profiles=profiles)
# Scope guard not profiled: independent instances cannot import receipts;
# wrong stream/principal must return a receipt-free zero-work UNKNOWN.
case=CASES["old_worm_female"]
instance=s.RecheckSelector(stream="scope-a",principal="subject-a",mode=MODE)
assert instance.step(case,CAP,stream="scope-a",principal="subject-a").decision.status=="ALLOW"
for stream,principal in (("scope-b","subject-a"),("scope-a","subject-b")):
    out=instance.step(case,CAP,stream=stream,principal=principal)
    assert out.route=="OUTSIDE_STREAM" and out.used==0 and out.decision.status=="UNKNOWN"
    assert out.decision.allow is None and out.decision.deny is None
    assert instance.step(case,CAP,stream="scope-a",principal="subject-a").route=="INITIAL"
print(json.dumps(dict(python=sys.version.split()[0],warmup_series_per_case_arm=WARMUP,
                      measured_series_per_case_arm=MEASURED,queries_per_series=8,cap=CAP,mode=MODE,
                      source_checks=source_checks,draft=draft,qualities="complete exact A/B quality and binding+manual proof/cut matched",scope_checks=2,reports=reports),separators=(",",":")))
```
