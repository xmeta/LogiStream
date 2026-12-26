import sys, json, hashlib, types
assert sys.dont_write_bytecode and sys.flags.isolated and sys.flags.no_site
database=json.loads(sys.argv[1])
plan=json.loads(sys.argv[2])
def hashbytes(b): return hashlib.sha256(b).hexdigest()
source_checks={}
# Load only exact audited public bytes, no repository state or site imports.
for parent in ("logistream","logistream.core","reproduction"):
    package=types.ModuleType(parent)
    package.__package__=parent
    package.__path__=[]
    sys.modules[parent]=package
    if "." in parent:
        host,child=parent.rsplit(".",1)
        setattr(sys.modules[host],child,package)
load_order=("reproduction/horn_budget_solver.py","logistream/core/semantic_core.py",
"logistream/core/_horn_original_evidence.py","reproduction/horn_original_check.py",
"reproduction/horn_indexed_original_dev.py","reproduction/cellxgene_sex_profile_dev.py")
for pathname in load_order:
    data=database[pathname]; source=data["source"].encode()
    gitsha=hashlib.sha1(b"blob "+str(len(source)).encode()+b"\x00"+source).hexdigest()
    value=hashbytes(source)
    assert gitsha==plan["source_sha"][pathname]["blob"]==data["blob"]
    assert value==plan["source_sha"][pathname]["sha256"]
    source_checks[pathname]={"blob":gitsha,"sha256":value,"bytes":len(source)}
    name=pathname[:-3].replace("/",".")
    mod=types.ModuleType(name)
    mod.__package__,child=name.rsplit(".",1)
    mod.__file__="<published:"+plan["fixed_main"]+"/"+pathname+">"
    sys.modules[name]=mod
    setattr(sys.modules[mod.__package__],child,mod)
    exec(compile(source,mod.__file__,"exec"),mod.__dict__)
profile=sys.modules["reproduction.cellxgene_sex_profile_dev"]
assert profile.RULES==tuple((h,tuple(b)) for h,b in plan["rules"])
assert set(a for a,v in profile.ATOMS)==set(range(1,19))|{20,21}
allowed=set(range(1,19))|{20,21}
rules=tuple((head,set(body)) for head,body in plan["rules"])
# Independently derive the finite input interpretation from the restricted contract,
# not from the result's label or the pre-labelled list.
def meaning(case):
    ver,tissue,organism,pres,value,avail,complete=case
    assert tissue=="tissue" and complete is True
    old=ver=="5.2.0"
    assert old or ver=="7.1.0"
    f={1,3,12,14,15,18} if old else {2,3,13,16,17,18}
    if organism=="NCBITaxon:6239": f.add(4)
    elif organism=="NCBITaxon:9606": f.add(5)
    else: assert organism is None
    if pres=="ABSENT":
        assert value is None and avail=="UNASSESSED"; f.add(11); label="DENY"
    elif pres=="UNOBSERVED":
        assert value is None and avail=="UNASSESSED"; label="UNKNOWN"
    else:
        assert pres=="PRESENT"
        if value=="unknown":
            assert avail=="UNAVAILABLE"; f|={8,10}; label="ALLOW"
        else:
            assert value=="PATO:0000383" and avail=="AVAILABLE"
            f|={6,9}
            label="ALLOW" if old or organism=="NCBITaxon:9606" else ("DENY" if organism=="NCBITaxon:6239" else "UNKNOWN")
    completed=set(f)
    for _ in range(len(allowed)+1):
        nxt={h for h,b in rules if b<=completed}
        if nxt<=completed: break
        completed|=nxt
    else: raise AssertionError("closure failed to settle")
    assert (20 in completed,21 in completed)=={"ALLOW":(True,False),"DENY":(False,True),"UNKNOWN":(False,False)}[label]
    return label,f

def check_result(o,label,f):
    assert o["status"]==label and type(o["used"]) is int and 0<=o["used"]<=4096
    assert o["binding_sha256"] is not None and len(o["binding_sha256"])==64
    if label=="UNKNOWN":
        assert o["allow"] is None and o["deny"] is None
        return
    assert o["reason"]==""
    for name,goal in (("allow",20),("deny",21)):
        ev=o[name]; ids=ev["ids"]
        assert all(type(i) is int for i in ids)
        if label.lower()==name:
            assert ev["status"]=="VERIFIED" and ev["kind"]=="proof"
            assert len(ids)<=len(rules)
            reached=f.copy()
            for i in ids:
                assert 0<=i<len(rules)
                h,b=rules[i];assert b<=reached; reached.add(h)
            assert goal in reached
        else:
            assert ev["status"]=="NONDERIVED" and ev["kind"]=="cut"
            S=set(ids)
            assert ids==sorted(S) and S<=allowed and goal in S and S.isdisjoint(f)
            assert all(h not in S or bool(b&S) for h,b in rules)

def quality(o):return {k:v for k,v in o.items() if k!="used"}

def form(case):
    v,t,o,p,x,a,c=case
    return profile.FieldInput(v,t,o,profile.Presence[p],x,profile.Availability[a],c)

def serialize(decision):
    if decision is None: return None
    def ev_to_json(e):
        if e is None:return None
        return dict(status=e.status,kind="proof" if type(e.certificate) is tuple else "cut",
                    ids=list(e.certificate) if type(e.certificate) is tuple else sorted(e.certificate))
    return dict(status=decision.status,reason=decision.reason,used=decision.used,
                binding_sha256=hashbytes(decision.binding) if decision.binding is not None else None,
                allow=ev_to_json(decision.allow),deny=ev_to_json(decision.deny))

def validate(dec,case,expected,f):
    assert type(dec) is profile.Decision
    # Derive expected binding without calling _compile.
    schema,tissue,taxon,pre,value,avail,complete=case
    source=profile.SOURCES[0 if schema=="5.2.0" else 1]
    json_tuple=(profile.PROFILE,source,profile.ATOMS,tuple((h,tuple(b)) for h,b in plan["rules"]),
                (schema,tissue,taxon,profile.Presence[pre].value,value,profile.Availability[avail].value,complete),
                tuple(sorted(f)),(20,21))
    expected_binding=json.dumps(json_tuple,ensure_ascii=True,separators=(",",":")).encode("ascii")
    assert dec.binding==expected_binding
    data=serialize(dec)
    check_result(data,expected,f)
    return data

# The independent loop treats the previous positive/negative trial result as a
# one-item buffer. The baseline does not share state with this buffer.
table=[]
for series, names in plan["sequences"].items():
    for mode in plan["modes"]:
        history=None
        prevname=None
        for pos,name in enumerate(names,1):
            rowcase=plan["cases"][name]; input_=rowcase["input"]
            expected,f=meaning(input_)
            assert expected==rowcase["expect"] and f==set(rowcase["facts"])
            cap=plan["cap"]
            case=form(input_)
            base=profile.evaluate(case,cap,mode=mode)
            vb=validate(base,input_,expected,f)
            steps={"initial":None,"recheck":None,"fallback":None}
            previous_name=prevname
            if history is None:
                steps["initial"]=profile.evaluate(case,cap,mode=mode)
                final=steps["initial"]
            else:
                check=profile.recheck(case,history,cap)
                assert type(check.used) is int and 0<=check.used<=cap
                steps["recheck"]=check
                if check.status=="UNKNOWN":
                    assert check.allow is None and check.deny is None
                    assert check.binding==base.binding and check.binding!=history.binding
                    assert check.reason=="receipt binding or shape" and check.used==0
                    steps["fallback"]=profile.evaluate(case,cap-check.used,mode=mode)
                    final=steps["fallback"]
                    assert final.used<=cap-check.used
                else:
                    final=check
            # Use independent semantics and original rule proof / blocking-cut
            # checks for every final result, not the producer's runner or labels.
            vt=validate(final,input_,expected,f)
            subtotal=sum(x.used for x in steps.values() if x is not None)
            assert 0<=subtotal<=cap and quality(vb)==quality(vt)
            packed=dict(series=series,mode=mode,position=pos,case=name,
                        previous_valid_case=previous_name,expected=expected,
                        baseline=vb,initial=serialize(steps["initial"]),
                        recheck=serialize(steps["recheck"]),fallback=serialize(steps["fallback"]),
                        trial=vt,trial_total_used=subtotal,exact_outcome=True)
            table.append(packed)
            history,prevname=(None,None) if final.status=="UNKNOWN" else (final,name)
assert len(table)==72
print(json.dumps({"environment":{"python":sys.version,"isolated":sys.flags.isolated,"no_site":sys.flags.no_site,"dont_write_bytecode":sys.dont_write_bytecode},"source_checks":source_checks,"rows":table},separators=(",",":")))
