import sys,json,hashlib,types,time,resource,platform,zlib,os
assert sys.dont_write_bytecode and sys.flags.isolated and sys.flags.no_site
def req(ok,reason):
    if not ok: raise ValueError(reason)
def sha(b): return hashlib.sha256(b).hexdigest()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":")).encode("ascii")
P=time.perf_counter_ns;C=time.process_time_ns
d0,c0=P(),C()
data=json.loads(sys.argv[1]);plan=json.loads(sys.argv[2]);selector_text=sys.argv[3];cfg=json.loads(sys.argv[4])
payload_ns=P()-d0;payload_cpu_ns=C()-c0
req(platform.system()=="Linux" and os.name=="posix","unknown RSS units/environment")
req(sha(canonical(plan))=="621494c1d370a4b80d0e4456a5c448124424afdc7b908932cb29a923174c8ce6","fixed plan pin")
req(plan["cap"]==4096,"cap")
m0,mc0=P(),C()
for package in ("logistream","logistream.core","reproduction"):
    mod=types.ModuleType(package); mod.__package__=package; mod.__path__=[];sys.modules[package]=mod
    if "." in package:
        parent,child=package.rsplit(".",1);setattr(sys.modules[parent],child,mod)
order=("reproduction/horn_budget_solver.py","logistream/core/semantic_core.py","logistream/core/_horn_original_evidence.py","reproduction/horn_original_check.py","reproduction/horn_indexed_original_dev.py","reproduction/cellxgene_sex_profile_dev.py")
req(set(order)==set(data)==set(plan["source_sha"]),"source set")
for path in order:
    d=data[path]; raw=d["source"].encode(); pin=plan["source_sha"][path]
    req(hashlib.sha1(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()==d["blob"]==pin["blob"] and sha(raw)==d["sha256"]==pin["sha256"],"source pin")
    name=path[:-3].replace("/",".");package,child=name.rsplit(".",1)
    mod=types.ModuleType(name);mod.__package__=package;mod.__file__="<pinned>/"+path
    sys.modules[name]=mod;setattr(sys.modules[package],child,mod);exec(compile(raw,mod.__file__,"exec"),mod.__dict__)
profile=sys.modules["reproduction.cellxgene_sex_profile_dev"]
path="reproduction/cellxgene_recheck_selector_dev.py"
raw=selector_text.encode("utf-8")
req(sha(raw)=="963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165" and hashlib.sha1(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()=="3cf4aec557ccef44792a4fce63c4dfe983bcc872","selector source pin")
selmod=types.ModuleType("reproduction.cellxgene_recheck_selector_dev")
selmod.__package__="reproduction";selmod.__file__="<pinned>/"+path
sys.modules[selmod.__name__]=selmod;setattr(sys.modules["reproduction"],"cellxgene_recheck_selector_dev",selmod)
exec(compile(raw,selmod.__file__,"exec"),selmod.__dict__)
module_wall=P()-m0;module_cpu=C()-mc0
req(tuple((h,tuple(b)) for h,b in plan["rules"])==profile.RULES and tuple(plan["modes"])==profile.MODES,"fixed rule/mode")
def form(v):
    schema,tissue,organism,pres,value,avail,complete=v
    return profile.FieldInput(schema,tissue,organism,profile.Presence[pres],value,profile.Availability[avail],complete)
def obj(d):
    if d is None:return None
    def ev(e):
        if e is None:return None
        return {"status":e.status,"kind":"proof" if type(e.certificate) is tuple else "cut","ids":list(e.certificate) if type(e.certificate) is tuple else sorted(e.certificate)}
    return {"status":d.status,"reason":d.reason,"used":d.used,"binding_sha256":sha(d.binding) if d.binding is not None else None,"allow":ev(d.allow),"deny":ev(d.deny)}
def quality(o):return {k:v for k,v in o.items() if k!="used"}
def consume(k,d):
    # Same lightweight field/evidence consumption in both tracks; used is summed separately.
    k=zlib.crc32(d.status.encode("ascii"),k);k=zlib.crc32(b"\0"+d.reason.encode("utf-8"),k)
    k=zlib.crc32(b"\0"+(d.binding if d.binding is not None else b""),k)
    for e in (d.allow,d.deny):
        if e is None:k=zlib.crc32(b"\x00",k)
        else:
            ids=e.certificate if type(e.certificate) is tuple else sorted(e.certificate)
            k=zlib.crc32(b"\x01"+e.status.encode("ascii")+b"\0",k);k=zlib.crc32(bytes(ids),k)
    return k
PRINCIPAL="finite-physical-fixture"
def stream(specs,mode,track,series,keep=False,frozen=None):
    prior=None; crc=0; ticks=decided=0; saved=[] if keep else None
    selector=selmod.RecheckSelector(stream=series,principal=PRINCIPAL,mode=mode) if track=="C" else None
    for i,spec in enumerate(specs):
        case=form(spec)
        if frozen is not None:
            final,used=frozen[i]
        elif track=="C":
            selection=selector.step(case,4096,stream=series,principal=PRINCIPAL)
            final,used=selection.decision,selection.used
        elif track=="B" and prior is not None:
            checked=profile.recheck(case,prior,4096)
            used=checked.used
            if checked.status=="UNKNOWN":
                final=profile.evaluate(case,4096-used,mode=mode)
                used+=final.used
            else:final=checked
        else:
            final=profile.evaluate(case,4096,mode=mode);used=final.used
        req(type(used) is int and 0<=used<=4096,"timed request total cap")
        crc=consume(crc,final)
        ticks+=used;decided+=int(final.status!="UNKNOWN")
        if track=="B":prior=final if final.status!="UNKNOWN" else None
        if keep:saved.append((final,used))
    return (crc,ticks,decided),saved
def semantic(desc,o):
    schema,tissue,organism,pres,value,avail,complete=desc["input"]
    facts=set([1,3,12,14,15,18] if schema=="5.2.0" else [2,3,13,16,17,18])
    req(tissue=="tissue" and complete is True,"profile")
    if organism is not None:facts.add({"NCBITaxon:6239":4,"NCBITaxon:9606":5}[organism])
    if pres=="PRESENT":
        facts.add({"PATO:0000383":6,"PATO:0000384":7,"unknown":8}[value])
        if avail=="AVAILABLE":facts.add(9)
        if avail=="UNAVAILABLE":facts.add(10)
    elif pres=="ABSENT":facts.add(11)
    req(sorted(facts)==desc["facts"],"facts")
    reached=set(facts)
    for _ in range(len(plan["rules"])+1):
        new=set(h for h,b in plan["rules"] if set(b)<=reached)-reached
        if not new:break
        reached|=new
    label="ALLOW" if 20 in reached and 21 not in reached else "DENY" if 21 in reached and 20 not in reached else "UNKNOWN"
    req(label==desc["expect"]==o["status"],"quality/label")
    expected=json.dumps((profile.PROFILE,profile.SOURCES[0 if schema=="5.2.0" else 1],profile.ATOMS,profile.RULES,(schema,tissue,organism,profile.Presence[pres].value,value,profile.Availability[avail].value,complete),tuple(sorted(facts)),(20,21)),separators=(",",":"),ensure_ascii=True).encode("ascii")
    req(o["binding_sha256"]==sha(expected),"binding")
    req(type(o["used"]) is int and 0<=o["used"]<=4096,"cost")
    if label=="UNKNOWN":req(o["allow"] is None and o["deny"] is None and o["reason"]=="goals: NONDERIVED/NONDERIVED","UNKNOWN partial/reason");return label
    req(o["reason"]=="","reason")
    for name,goal in (("allow",20),("deny",21)):
        e=o[name];ids=e["ids"]
        if name.upper()==label:
            req(e["status"]=="VERIFIED" and e["kind"]=="proof" and ids==[desc["positive_rule"]],"positive")
            seen=set(facts)
            for i in ids:
                h,b=plan["rules"][i];req(set(b)<=seen,"proof support");seen.add(h)
            req(goal in seen,"proof goal")
        else:
            cut=set(ids);req(e["status"]=="NONDERIVED" and e["kind"]=="cut" and ids==sorted(cut) and goal in cut and cut.isdisjoint(facts) and cut<=({20,21}|set(range(1,19))) and all(h not in cut or bool(set(b)&cut) for h,b in plan["rules"]),"complete cut")
    return label
if cfg["action"]=="verify":
    rows=[]; selector_rows=[]; expected={}; dispatch={}; all_counts={"A":0,"B":0,"C":0}; total_ticks={"A":0,"B":0,"C":0}; total_decided={"A":0,"B":0,"C":0}
    for series,seq in plan["sequences"].items():
        for mode in plan["modes"]:
            prior=None; prior_name=None; selector=selmod.RecheckSelector(stream=series,principal=PRINCIPAL,mode=mode)
            metrics={arm:[0,0,0] for arm in "ABC"}
            full={arm:0 for arm in "ABC"}; checks={arm:0 for arm in "ABC"}; routes={}
            for pos,name in enumerate(seq,1):
                desc=plan["cases"][name];inp=desc["input"]
                a=profile.evaluate(form(inp),4096,mode=mode);av=obj(a);la=semantic(desc,av);full["A"]+=1
                initial=rc=fb=None;case=form(inp)
                if prior is None:
                    initial=profile.evaluate(case,4096,mode=mode);t=initial;used=t.used;full["B"]+=1
                else:
                    rc=profile.recheck(case,prior,4096);checks["B"]+=1
                    req(type(rc.used) is int and 0<=rc.used<=4096,"rc cap")
                    if rc.status=="UNKNOWN":
                        req(rc.allow is None and rc.deny is None,"recheck evidence")
                        fb=profile.evaluate(case,4096-rc.used,mode=mode);t=fb;used=rc.used+fb.used;full["B"]+=1
                        req(0<=fb.used<=4096-rc.used,"remaining cap")
                    else:t=rc;used=rc.used
                tv=obj(t);lb=semantic(desc,tv)
                selected=selector.step(form(inp),4096,stream=series,principal=PRINCIPAL)
                c=selected.decision;cv=obj(c);lc=semantic(desc,cv)
                req(quality(av)==quality(tv)==quality(cv) and 0<=used<=4096 and 0<=selected.used<=4096,"quality/combined cap")
                req(a.binding==t.binding==c.binding and all(getattr(a,k)==getattr(t,k)==getattr(c,k) for k in ("status","reason","allow","deny")),"full output equality")
                req(type(selected.used) is int and 0<=selected.recheck_ticks<=4096 and 0<=selected.full_ticks<=4096-selected.recheck_ticks,"selector remaining cap")
                req(selected.used==used and selected.recheck_calls in (0,1) and selected.full_calls in (0,1),"selector dispatch/cost")
                checks["C"]+=selected.recheck_calls;full["C"]+=selected.full_calls;routes[selected.route]=routes.get(selected.route,0)+1
                rows.append(dict(series=series,mode=mode,position=pos,case=name,previous_valid_case=prior_name,expected=desc["expect"],baseline=av,initial=obj(initial),recheck=obj(rc),fallback=obj(fb),trial=tv,trial_total_used=used,exact_outcome=True))
                selector_rows.append([series,mode,pos,name,a.status,a.reason,sha(a.binding),a.used,used,selected.used,selected.route])
                for arm,d,cost,label in (("A",a,a.used,la),("B",t,used,lb),("C",c,selected.used,lc)):
                    m=metrics[arm];m[0]=consume(m[0],d);m[1]+=cost;m[2]+=int(label!="UNKNOWN")
                    total_ticks[arm]+=cost;total_decided[arm]+=int(label!="UNKNOWN");all_counts[arm]+=1
                prior,prior_name=(None,None) if t.status=="UNKNOWN" else (t,name)
            req(metrics["A"][0]==metrics["B"][0]==metrics["C"][0] and metrics["A"][2]==metrics["B"][2]==metrics["C"][2],"stream output/checksum")
            cell=series+"/"+mode
            expected[cell]=metrics;dispatch[cell]={"recheck":checks,"evaluate":full,"selector_routes":routes}
    digest=sha(canonical(rows));sdigest=sha(json.dumps(selector_rows,separators=(",",":")).encode())
    req(len(rows)==72 and digest=="d19fd467f40c4b67751977f1d4daacd1a743d65adbfe63ffe766e93ad6469218","fixed r3 rows")
    req(len(selector_rows)==72 and sdigest=="30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930","fixed selector rows")
    req(all_counts=={"A":72,"B":72,"C":72} and total_ticks=={"A":22371,"B":15806,"C":15806} and total_decided=={"A":66,"B":66,"C":66},"full denominator/totals")
    req({x:sum(v["recheck"][x] for v in dispatch.values()) for x in "ABC"}=={"A":0,"B":57,"C":24} and {x:sum(v["evaluate"][x] for v in dispatch.values()) for x in "ABC"}=={"A":72,"B":48,"C":48},"dispatch totals")
    print(json.dumps({"verified":len(rows),"canonical_rows_sha256":digest,"selector_rows_sha256":sdigest,"expected":expected,"dispatch":dispatch,"total_ticks":total_ticks,"decided":66,"unknown":6,"all_counts":all_counts,"elapsed_module_wall_ns":module_wall},separators=(",",":")))
else:
    req(cfg["action"]=="bench","invalid action")
    series,mode,track=cfg["series"],cfg["mode"],cfg["track"];req(track in ("A","B","C"),"track")
    prep0,pc0=P(),C()
    specs=tuple(tuple(plan["cases"][name]["input"]) for name in plan["sequences"][series]);req(len(specs)==8,"length")
    want=tuple(cfg["expected"])
    prep_wall=P()-prep0;prep_cpu=C()-pc0
    c0,cc0=P(),C();cold,frozen=stream(specs,mode,track,series,keep=True);cold_wall=P()-c0;cold_cpu=C()-cc0
    req(cold==want,"cold output/ticks")
    warmup=[stream(specs,mode,track,series)[0] for _ in range(8)]
    req(all(x==want for x in warmup),"warmup output/ticks")
    w0,wc0=P(),C();values=[stream(specs,mode,track,series)[0] for _ in range(32)];wall=P()-w0;cpu=C()-wc0
    rss_warm=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    req(all(x==want for x in values),"timed output/ticks")
    n0,nc0=P(),C();noops=[stream(specs,mode,"N",series,frozen=frozen)[0] for _ in range(32)];noop_wall=P()-n0;noop_cpu=C()-nc0
    req(all(x==want for x in noops),"noop consistency")
    rss_final=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    req(type(rss_warm) is int and rss_warm>0 and type(rss_final) is int and rss_final>=rss_warm,"RSS telemetry")
    info={"python":sys.version,"system":platform.system(),"release":platform.release(),"machine":platform.machine(),"rss_unit":"KiB (Linux ru_maxrss)","perf_resolution_ns":time.get_clock_info("perf_counter").resolution*1e9,"cpu_resolution_ns":time.get_clock_info("process_time").resolution*1E9,"isolated":sys.flags.isolated,"no_site":sys.flags.no_site}
    print(json.dumps({"values":[payload_ns,payload_cpu_ns,module_wall,module_cpu,prep_wall,prep_cpu,cold_wall,cold_cpu,wall,cpu,rss_warm,rss_final,noop_wall,noop_cpu,*want],"env":info},separators=(",",":")))
