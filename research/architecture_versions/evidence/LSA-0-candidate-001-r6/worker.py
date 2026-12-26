import sys,json,hashlib,types,time,resource,platform,zlib,os
assert sys.dont_write_bytecode and sys.flags.isolated and sys.flags.no_site
def req(ok,reason):
    if not ok: raise ValueError(reason)
def sha(b): return hashlib.sha256(b).hexdigest()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":")).encode("ascii")
P=time.perf_counter_ns;C=time.process_time_ns
d0,c0=P(),C()
data=json.loads(sys.argv[1]);plan=json.loads(sys.argv[2]);old_text=sys.argv[3];new_text=sys.argv[4];cfg=json.loads(sys.argv[5])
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
def load_selector(arm,source,pin,blob):
    raw=source.encode("utf-8")
    req(sha(raw)==pin and hashlib.sha1(("blob "+str(len(raw))+"\0").encode()+raw).hexdigest()==blob,"selector source pin")
    label="cellxgene_recheck_selector_"+("old" if arm=="B" else "new")+"_dev"
    module=types.ModuleType("reproduction."+label)
    module.__package__="reproduction";module.__file__="<pinned>/"+label+".py"
    sys.modules[module.__name__]=module;setattr(sys.modules["reproduction"],label,module)
    exec(compile(raw,module.__file__,"exec"),module.__dict__)
    return module
SEL={"B":load_selector("B",old_text,"963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165","3cf4aec557ccef44792a4fce63c4dfe983bcc872"),
     "C":load_selector("C",new_text,"0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc","55eb827ac82d448fb3c93ed680b5e508b5b62b76")}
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
    crc=0; ticks=decided=0; saved=[] if keep else None
    selector=SEL[track].RecheckSelector(stream=series,principal=PRINCIPAL,mode=mode) if track in ("B","C") else None
    for i,spec in enumerate(specs):
        case=form(spec)
        if frozen is not None:
            final,used=frozen[i]
        elif track in ("B","C"):
            selection=selector.step(case,4096,stream=series,principal=PRINCIPAL)
            final,used=selection.decision,selection.used
        else:
            final=profile.evaluate(case,4096,mode=mode);used=final.used
        req(type(used) is int and 0<=used<=4096,"timed request total cap")
        crc=consume(crc,final)
        ticks+=used;decided+=int(final.status!="UNKNOWN")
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
    # Independently record real native dispatch/arguments in the preflight only.
    evaluate=profile.evaluate;recheck=profile.recheck;trace=[]
    def traced_eval(case,cap,*,mode="whole"):
        trace.append(("evaluate",cap,mode,None))
        return evaluate(case,cap,mode=mode)
    def traced_recheck(case,receipt,cap):
        trace.append(("recheck",cap,None,receipt))
        return recheck(case,receipt,cap)
    profile.evaluate=traced_eval;profile.recheck=traced_recheck
    def check_selection(res,previous,call_trace,mode):
        req(type(res.used) is int and 0<=res.used<=4096 and 0<=res.recheck_ticks<=4096 and 0<=res.full_ticks<=4096-res.recheck_ticks,"selector remaining cap")
        req(res.recheck_calls==sum(x[0]=="recheck" for x in call_trace) and res.full_calls==sum(x[0]=="evaluate" for x in call_trace),"native dispatch metadata")
        if res.route in ("INITIAL","UNMATCHED"):
            req(call_trace==[("evaluate",4096,mode,None)],"direct route")
        elif res.route=="RECHECKED":
            req(len(call_trace)==1 and call_trace[0][:3]==("recheck",4096,None) and call_trace[0][3] is previous,"own receipt route")
        elif res.route=="FALLBACK":
            req(len(call_trace)==2 and call_trace[0][:3]==("recheck",4096,None) and call_trace[0][3] is previous and call_trace[1]==("evaluate",4096-res.recheck_ticks,mode,None),"own receipt residual route")
        else:raise ValueError("unexpected selector route")
        return tuple(x[:3] for x in call_trace)
    oldrows=[];newrows=[];expected={};dispatch={};total_ticks={k:0 for k in "ABC"};total_decided={k:0 for k in "ABC"};total_queries={k:0 for k in "ABC"}
    for series,seq in plan["sequences"].items():
        for mode in plan["modes"]:
            selectors={k:SEL[k].RecheckSelector(stream=series,principal=PRINCIPAL,mode=mode) for k in "BC"}
            metrics={k:[0,0,0] for k in "ABC"};full={k:0 for k in "ABC"};checks={k:0 for k in "ABC"};routes={k:{} for k in "BC"}
            for pos,name in enumerate(seq,1):
                desc=plan["cases"][name];inp=desc["input"]
                trace.clear();a=profile.evaluate(form(inp),4096,mode=mode);req(trace==[("evaluate",4096,mode,None)],"direct native call")
                av=obj(a);la=semantic(desc,av);full["A"]+=1
                result={};actual_trace={}
                for arm in "BC":
                    selector=selectors[arm];previous=selector._receipt
                    trace.clear();rs=selector.step(form(inp),4096,stream=series,principal=PRINCIPAL)
                    result[arm]=rs;actual_trace[arm]=check_selection(rs,previous,trace,mode)
                    checks[arm]+=rs.recheck_calls;full[arm]+=rs.full_calls
                    routes[arm][rs.route]=routes[arm].get(rs.route,0)+1
                b,c=result["B"],result["C"]
                bv,cv=obj(b.decision),obj(c.decision);lb,lc=semantic(desc,bv),semantic(desc,cv)
                req(quality(av)==quality(bv)==quality(cv) and bv==cv,"quality and native final cost")
                req(a.binding==b.decision.binding==c.decision.binding and all(getattr(a,k)==getattr(b.decision,k)==getattr(c.decision,k) for k in ("status","reason","allow","deny")),"full evidence equality")
                req(all(getattr(b,k)==getattr(c,k) for k in ("route","recheck_calls","recheck_ticks","full_calls","full_ticks","recheck_reason","used")) and actual_trace["B"]==actual_trace["C"],"old/new route and costs")
                req(selectors["B"]._key==selectors["C"]._key and selectors["B"]._receipt==selectors["C"]._receipt and (b.decision.status!="UNKNOWN" or (selectors["B"]._receipt is None and selectors["C"]._receipt is None)),"old/new state lifecycle")
                base=[series,mode,pos,name,a.status,a.reason,sha(a.binding),a.used]
                oldrows.append(base+[b.used,b.used,b.route]);newrows.append(base+[b.used,c.used,c.route])
                for k,d,cost,label in (("A",a,a.used,la),("B",b.decision,b.used,lb),("C",c.decision,c.used,lc)):
                    m=metrics[k];m[0]=consume(m[0],d);m[1]+=cost;m[2]+=int(label!="UNKNOWN")
                    total_ticks[k]+=cost;total_decided[k]+=int(label!="UNKNOWN");total_queries[k]+=1
            req(metrics["A"][0]==metrics["B"][0]==metrics["C"][0] and metrics["A"][2]==metrics["B"][2]==metrics["C"][2],"stream output/checksum")
            cell=series+"/"+mode;expected[cell]=metrics;dispatch[cell]={"recheck":checks,"evaluate":full,"selector_routes":routes}
    od=sha(json.dumps(oldrows,separators=(",",":")).encode());nd=sha(json.dumps(newrows,separators=(",",":")).encode())
    req(len(oldrows)==len(newrows)==72 and od==nd=="30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930","old/new selector rows pinned")
    req(total_queries=={"A":72,"B":72,"C":72} and total_ticks=={"A":22371,"B":15806,"C":15806} and total_decided=={"A":66,"B":66,"C":66},"denominators and cost")
    req({k:sum(v["recheck"][k] for v in dispatch.values()) for k in "ABC"}=={"A":0,"B":24,"C":24} and {k:sum(v["evaluate"][k] for v in dispatch.values()) for k in "ABC"}=={"A":72,"B":48,"C":48},"real native dispatch totals")
    print(json.dumps({"verified":72,"old_selector_rows_sha256":od,"new_selector_rows_sha256":nd,"expected":expected,"dispatch":dispatch,"total_ticks":total_ticks,"decided":66,"unknown":6,"all_counts":total_queries,"elapsed_module_wall_ns":module_wall},separators=(",",":")))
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
