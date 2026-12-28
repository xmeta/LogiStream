
import sys, json, hashlib, types
assert sys.dont_write_bytecode
def need(b,msg):
    if not b: raise AssertionError(msg)
source_order=[
 "reproduction/horn_budget_solver.py",
 "logistream/core/_horn_original_evidence.py",
 "logistream/core/semantic_core.py",
 "reproduction/horn_original_check.py",
 "reproduction/horn_indexed_original_dev.py",
 "reproduction/cellxgene_sex_profile_dev.py",
]
for package in ("reproduction","logistream","logistream.core"):
    m=types.ModuleType(package)
    m.__path__=[]
    m.__package__=package
    sys.modules[package]=m
    if "." in package:
        parent,child=package.rsplit(".",1)
        setattr(sys.modules[parent],child,m)
source_checks={}
for path in source_order:
    s=DATA[path]
    raw=s["source"].encode("utf-8")
    blob=hashlib.sha1(("blob "+str(len(raw))+"\0").encode("ascii")+raw).hexdigest()
    sha256=hashlib.sha256(raw).hexdigest()
    need(blob==s["blob"]==PLAN["source_sha"][path]["blob"] and sha256==s["sha256"]==PLAN["source_sha"][path]["sha256"],path+" byte identity mismatch")
    source_checks[path]={"blob":blob,"sha256":sha256,"bytes":len(raw)}
    name=path[:-3].replace("/",".")
    parent,child=name.rsplit(".",1)
    mod=types.ModuleType(name)
    mod.__package__=parent
    mod.__file__="<pinned:"+PLAN["fixed_main"]+"/"+path+">"
    sys.modules[name]=mod
    setattr(sys.modules[parent],child,mod)
    exec(compile(raw,mod.__file__,"exec"),mod.__dict__)
p=sys.modules["reproduction.cellxgene_sex_profile_dev"]
RULES=tuple((h,tuple(b)) for h,b in PLAN["rules"])
ATOM_IDS=set(range(1,19))|{20,21}
need(p.RULES==RULES and {key for key,_ in p.ATOMS}==ATOM_IDS,"fixed rules/dictionary")
CAP=PLAN["cap"]
cases={}
for case,desc in PLAN["cases"].items():
    s,t,o,pres,val,avail,complete=desc["input"]
    cases[case]=p.FieldInput(s,t,o,p.Presence[pres],val,p.Availability[avail],complete)

def evidence_tuple(e):
    return None if e is None else {"status":e.status,
                                   "kind":"proof" if type(e.certificate) is tuple else "cut",
                                   "ids":list(e.certificate) if type(e.certificate) is tuple else sorted(e.certificate)}
def signature(d):
    return (d.status,d.reason,d.binding,evidence_tuple(d.allow),evidence_tuple(d.deny))
def obj(d):
    if d is None:return None
    return dict(status=d.status,reason=d.reason,used=d.used,
                binding_sha256=None if d.binding is None else hashlib.sha256(d.binding).hexdigest(),
                allow=evidence_tuple(d.allow),deny=evidence_tuple(d.deny))
def check_result(name,d):
    desc=PLAN["cases"][name];F=set(desc["facts"]);case=cases[name]
    need(type(d.used) is int and d.used>=0,name+" used")
    need(d.status==desc["expect"],name+" unexpected status "+d.status)
    reached=set(F)
    while True:
        add={h for h,b in RULES if set(b)<=reached}-reached
        if not add:break
        reached|=add
    closure_status="ALLOW" if 20 in reached and 21 not in reached else "DENY" if 21 in reached and 20 not in reached else "UNKNOWN"
    need(closure_status==desc["expect"],name+" manual closure mismatch")
    need(type(d.binding) is bytes,name+" missing binding")
    bind=json.loads(d.binding)
    need(bind[0]=="cellxgene-sex-tissue-hand-grounded/1" and bind[1][0]==case.schema,name+" binding source version")
    need({x[0] for x in bind[2]}==ATOM_IDS and tuple((h,tuple(b)) for h,b in bind[3])==RULES,name+" binding rules/ids")
    need(bind[4]==[case.schema,case.tissue,case.organism,case.presence.value,case.value,case.availability.value,case.profile_complete],name+" binding case")
    need(bind[5]==sorted(F) and bind[6]==[20,21],name+" binding facts/goals")
    if d.status=="UNKNOWN":
        need(d.allow is None and d.deny is None,name+" partial evidence")
        return
    positive_goal=20 if d.status=="ALLOW" else 21
    for goal,e in ((20,d.allow),(21,d.deny)):
        need(type(e) is p.Evidence,name+" evidence type")
        cert=e.certificate
        if goal==positive_goal:
            need(e.status=="VERIFIED" and type(cert) is tuple and cert==(desc["positive_rule"],),name+" positive identity")
            step=set(F)
            for i in cert:
                need(type(i) is int and 0<=i<len(RULES),name+" proof ID")
                h,b=RULES[i];need(set(b)<=step,name+" proof premise");step.add(h)
            need(goal in step,name+" proof goal")
        else:
            need(e.status=="NONDERIVED" and type(cert) is frozenset,name+" cut type")
            need(goal in cert and not (F&cert) and all(type(a) is int and a in ATOM_IDS for a in cert),name+" cut members")
            need(all(h not in cert or bool(set(b)&cert) for h,b in RULES),name+" cut complete")

rows=[]
summaries=[]
for series,seq in PLAN["sequences"].items():
    for mode in PLAN["modes"]:
        prior=None; prior_name=None
        base_total=trial_total=0
        initial_count=initial_ticks=retry_count=retry_ticks=retry_ok=retry_unknown=fallback_count=fallback_ticks=0
        exact_outputs=0; expected_decisions=expected_unknowns=0
        for pos,name in enumerate(seq):
            case=cases[name]
            baseline=p.evaluate(case,CAP,mode=mode)
            check_result(name,baseline)
            need(baseline.used<=CAP,"baseline cap")
            base_total+=baseline.used
            previous=prior_name
            rcheck=None;fallback=None;initial=None
            if prior is None:
                initial=p.evaluate(case,CAP,mode=mode)
                initial_count+=1;initial_ticks+=initial.used
                outcome=initial;used=initial.used
            else:
                rcheck=p.recheck(case,prior,CAP)
                retry_count+=1;retry_ticks+=rcheck.used
                need(0<=rcheck.used<=CAP,"recheck cap")
                if rcheck.status=="UNKNOWN":
                    retry_unknown+=1
                    need(rcheck.allow is None and rcheck.deny is None,"recheck exported partial")
                    fallback=p.evaluate(case,CAP-rcheck.used,mode=mode)
                    need(fallback.used<=CAP-rcheck.used,"fallback cap")
                    fallback_count+=1;fallback_ticks+=fallback.used
                    outcome=fallback;used=rcheck.used+fallback.used
                else:
                    retry_ok+=1;outcome=rcheck;used=rcheck.used
            check_result(name,outcome)
            need(used<=CAP,"combined cap")
            same=signature(baseline)==signature(outcome)
            exact_outputs+=int(same)
            need(same,"different outcome/evidence under same mode and case")
            expected_decisions+=int(outcome.status!="UNKNOWN")
            expected_unknowns+=int(outcome.status=="UNKNOWN")
            trial_total+=used
            rows.append({"series":series,"mode":mode,"position":pos+1,"case":name,
                         "previous_valid_case":previous,"expected":PLAN["cases"][name]["expect"],
                         "baseline":obj(baseline),"initial":obj(initial),"recheck":obj(rcheck),"fallback":obj(fallback),
                         "trial":obj(outcome),"trial_total_used":used,"exact_outcome":same})
            prior=outcome if outcome.status!="UNKNOWN" else None
            prior_name=name if prior is not None else None
        need(trial_total==initial_ticks+retry_ticks+fallback_ticks,"accounting identity")
        need(initial_count+retry_count==len(seq) and retry_count==retry_ok+retry_unknown and retry_unknown==fallback_count,"count accounting")
        summaries.append(dict(series=series,mode=mode,requests=len(seq),decisions=expected_decisions,
                              unknown=expected_unknowns,exact_output_matches=exact_outputs,baseline_ticks=base_total,
                              trial_ticks=trial_total,delta_ticks=base_total-trial_total,
                              initial_count=initial_count,initial_ticks=initial_ticks,
                              recheck_count=retry_count,recheck_ticks=retry_ticks,recheck_ok=retry_ok,
                              recheck_unknown=retry_unknown,fallback_count=fallback_count,fallback_ticks=fallback_ticks))
print(json.dumps(dict(python=sys.version,dont_write_bytecode=sys.dont_write_bytecode,source_checks=source_checks,
                      plan_sha256=hashlib.sha256(json.dumps(PLAN,sort_keys=True,separators=(",",":")).encode("utf-8")).hexdigest(),
                      summaries=summaries,rows=rows),separators=(",",":")))
