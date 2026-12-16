"""Pinned claim-atom display; scope links do not establish a scientific result."""
import re

ATOM_HASH="9052ea709e32d1ac56118b6da5583b228ed680b4b2d372e29bc1aca9b486ef0b"
SHAPE=["key","line","span","column","status","ref","reason"]
KINDS={
 "BLOB":r"[a-f0-9]{40}","HISTORICAL_PROPOSITION":r"P-(?:[1-9]|1[0-9])",
 "REGISTERED_REPORT":r"E-[A-Z0-9-]+","REGISTERED_REPORT_ARTIFACT_RUN_UNRECORDED":r"E-[A-Z0-9-]+",
 "REGISTERED_CLAIM":r"LS-[A-Z0-9-]+","PAPER_PLAN":r"L[1-9]\d*(?:-C\d+-\d+|-LINE)?",
 "HISTORICAL_SAVED_ARTIFACT_RUN_UNCONFIRMED":r"L[1-9]\d*(?:-C\d+-\d+|-LINE)?",
 "POSTDATED_PR":r"369","TABLE":r"[1-9]\d{0,3}",
 "ARCHIVE":r"[a-z][a-z0-9_]+","SAVED":r"[a-z][a-z0-9_]+",
 "SAVED_RUN_UNKNOWN":r"[a-z][a-z0-9_]+",
 "ANALYSIS":r"L[1-9]\d*(?:-[1-9]\d*)?","DESIGN":r"L[1-9]\d*(?:-[1-9]\d*)?",
 "LEGACY_PAPER":r"L[1-9]\d*(?:-[1-9]\d*)?",
}
ARCHIVE_KNOWN={"results","structured_results","reasoning_results","compositional_results","block_results",
 "demand_results","cpu_benchmark_results","routing_results","budget_results","hourglass_results"}
LOCAL_TEXT={"ANALYSIS","DESIGN","LEGACY_PAPER"}

class AuditAtomError(ValueError): pass

def fail(code):
    raise AuditAtomError(code)

def normalize_ref(ref, binding=None):
    if ref is None:
        if binding: fail("ATOM_REF_BINDING_WITHOUT_REFERENCE")
        return None
    if isinstance(ref,str):
        if re.fullmatch(r"E-[A-Z0-9-]+",ref):
            if not binding or binding.get("id")!=ref or binding.get("kind") not in {"DIRECT_REPORT","REPORT_ONLY"}:
                fail("ATOM_BARE_REPORT_BINDING_REQUIRED")
            kind,ident="REGISTERED_REPORT",ref
        elif ref.count(":")==1:
            kind,ident=ref.split(":")
            kind={"archive":"ARCHIVE","saved":"SAVED","saved_run_unknown":"SAVED_RUN_UNKNOWN",
                  "analysis":"ANALYSIS","design":"DESIGN","legacy_paper":"LEGACY_PAPER","table":"TABLE"}.get(kind,kind)
        else: fail("ATOM_REF_SYNTAX")
    elif isinstance(ref,dict) and set(ref)=={"type","id"}:
        kind,ident=ref["type"],ref["id"]
    else: fail("ATOM_REF_SHAPE")
    if not isinstance(kind,str) or not isinstance(ident,str) or kind not in KINDS or not re.fullmatch(KINDS[kind],ident):
        fail("ATOM_REF_TYPE_OR_ID")
    return {"type":kind,"id":ident}

def coordinate(x):
    span=tuple(x["span"]) if x["span"] is not None else None
    return x["line"],span,x["column"]

def scope_signature(x):
    return (x["status"],x["ref"],x["reason"])

def verify_coords(rows):
    """Exact coordinate disagreements block; exact aliases are retained."""
    seen={}
    coords={}
    for x in rows:
        k,at=x["key"],coordinate(x)
        if k in seen:
            old=seen[k]
            fail("ATOM_DUPLICATE_KEY" if coordinate(old)==at and scope_signature(old)==scope_signature(x) else "ATOM_KEY_CONFLICT")
        seen[k]=x
        prior=coords.setdefault(at,[])
        if any(scope_signature(z)!=scope_signature(x) for z in prior):
            fail("ATOM_COORDINATE_CONFLICT")
        prior.append(x)
    return seen

def load_atoms(audit,payload,digest):
    if digest(payload)!=ATOM_HASH: fail("ATOM_FROZEN_RECORD_DRIFT")
    if payload["schema"]!=2 or payload["record_shape"]!=SHAPE: fail("ATOM_SCHEMA")
    rows=[]; index={}; group_index={}
    for raw in payload["records"]:
        if len(raw)!=len(SHAPE): fail("ATOM_ROW_SHAPE")
        x=dict(zip(SHAPE,raw)); k,n,span,column,status=x["key"],x["line"],x["span"],x["column"],x["status"]
        if not isinstance(k,str) or not re.fullmatch(r"[A-Za-z0-9_.-]+",k): fail("ATOM_KEY")
        if type(n) is not int or not 1<=n<=len(audit.lines) or not audit.lines[n-1].strip(): fail("ATOM_SOURCE_LINE")
        if status in {"UNMAPPED_ATOM","LAYOUT_ONLY","ACCEPTED"} or not isinstance(x["reason"],str) or not x["reason"].strip():
            fail("ATOM_REVIEW_STATUS")
        binding=payload["links"].get(k)
        ref=normalize_ref(x["ref"],binding); x["ref"]=ref
        if column is not None:
            if span is not None or type(column) is not int or n not in audit.data_rows or not 1<=column<=len(audit.tables[audit.data_rows[n]]): fail("ATOM_CELL_COORDINATE")
            if ref!={"type":"TABLE","id":str(audit.data_rows[n])}: fail("ATOM_CELL_SCOPE")
        elif span is not None and (not isinstance(span,list) or len(span)!=2 or any(type(t) is not int for t in span)
          or not 0<=span[0]<span[1]<=len(audit.lines[n-1].strip()) or not audit.lines[n-1].strip()[span[0]:span[1]].strip()):
            fail("ATOM_SPAN")
        if ref:
            kind,ident=ref["type"],ref["id"]
            if kind.startswith("REGISTERED_REPORT") and ident not in audit.evidence: fail("ATOM_UNKNOWN_REPORT")
            if kind=="REGISTERED_CLAIM" and ident not in audit.anchors: fail("ATOM_UNKNOWN_CLAIM")
            if kind in {"PAPER_PLAN","HISTORICAL_SAVED_ARTIFACT_RUN_UNCONFIRMED"} and ident!=k: fail("ATOM_LOCATOR_ID_SCOPE")
            if kind=="ARCHIVE" and ident not in ARCHIVE_KNOWN: fail("LEGACY_ARCHIVE_POINTER")
            if kind=="SAVED" and ident not in payload["saved_artifacts"]: fail("LEGACY_SAVED_POINTER")
            if kind=="SAVED_RUN_UNKNOWN" and (ident not in payload["saved_observations"] or payload["saved_observations"][ident]["run"]!="UNKNOWN"): fail("LEGACY_SAVED_EXECUTION_UNKNOWN")
            if kind in LOCAL_TEXT:
                a,_,b=ident[1:].partition("-")
                a,b=int(a),int(b or a)
                if not 879<=a<=b<=1329 or not audit.lines[a-1].strip() or not audit.lines[b-1].strip(): fail("LEGACY_TEXT_LOCATOR")
            if kind=="POSTDATED_PR" and (n!=369 or ident not in payload["postdated"]): fail("POSTDATED_SCOPE")
        if binding:
            if ref is None or ref["id"]!=binding.get("id") or binding["kind"] not in {"DIRECT_REPORT","REPORT_ONLY"}: fail("ATOM_REPORT_BINDING")
            paths={a["path"] for a in audit.evidence[ref["id"]]["artifacts"]}
            if not set(binding["artifacts"])<=paths or (binding["kind"]=="REPORT_ONLY" and binding["artifacts"]): fail("ATOM_ARTIFACT_BINDING")
        if status=="POINTER_ONLY" and (ref is None or ref["type"]!="REGISTERED_REPORT" or binding): fail("POINTER_SCOPE")
        rows.append(x);index.setdefault(n,[]).append(x)
    seen=verify_coords(rows)
    if not payload["links"].keys()<=seen.keys(): fail("ATOM_UNBOUND_DIRECT_LINK")
    for group in payload["groups"]:
        if group["status"]!="CONTEXT_ONLY_NOT_A_SUBCLAIM_VERDICT": fail("ATOM_GROUP_PROMOTION")
        for key,n,span in group["members"]:
            if not 155<=n<=742 or not audit.lines[n-1].strip() or (span is not None and
              (not isinstance(span,list) or len(span)!=2 or not 0<=span[0]<span[1]<=len(audit.lines[n-1].strip()))):
                fail("ATOM_GROUP_SPAN")
            group_index.setdefault(n,[]).append({"group":group["id"],"key":key,"span":span,
                "role":"CONTEXT_ONLY","member_verdict":"UNMAPPED_ATOM"})
    for q in payload["qualifiers"]:
        n=q["line"]; span=q["span"]
        if type(n) is not int or not 155<=n<=742 or not isinstance(span,list) or len(span)!=2 or not 0<=span[0]<span[1]<=len(audit.lines[n-1].strip()):
            fail("ATOM_QUALIFIER_COORDINATE")
        if not q["scope"].strip() or not q["noninheritance"].strip(): fail("ATOM_QUALIFIER_SCOPE")
    return seen,index,group_index

def atom_source(audit, x, public):
    ref=x["ref"]
    if ref is None: return None
    kind,ident=ref["type"],ref["id"]; payload=audit.atom_payload
    if kind.startswith("REGISTERED_REPORT"):
        e=audit.evidence[ident];binding=payload["links"].get(x["key"])
        if x["status"]=="POINTER_ONLY": return {"role":"POINTER_ONLY_NO_ASSERTION","id":ident,"url":f"{public}{e['snapshot']}/{e['path']}"}
        url=f"{public}{e['snapshot']}/{e['path']}"
        if binding and binding["kind"]=="REPORT_ONLY" and ident=="E-INPUT":
            y=audit.scope["followup_input"]
            return {"role":"REPORT_ONLY","report":ident,"url":url+"#L44-L47","report_blob":e["blob_sha"],
                    "snapshot":e["snapshot"],"input_items":y["input_items"],"downstream_queries":y["downstream_queries"],"execution_commit":None}
        if binding and binding["kind"]=="REPORT_ONLY":
            lines=binding.get("report_lines",[])
            return {"role":"REPORT_ONLY","report":ident,"url":url,"report_blob":e["blob_sha"],
                    "snapshot":e["snapshot"],"report_line_links":[f"{url}#L{n}" for n in lines],
                    "execution_commit":None}
        approved=set(binding["artifacts"]) if binding else set()
        return {"role":"DIRECT_REPORTED_RESULT" if binding else "SCOPED_REPORT_WITHOUT_ATOM_EXECUTION",
            "id":ident,"path":e["path"],"report_snapshot":e["snapshot"],"blob":e["blob_sha"],"url":url,
            "artifact_bindings":[{key:z[key] for key in ("path","blob_sha","execution_commit","version_source")} for z in e["artifacts"] if z["path"] in approved]}
    if kind=="REGISTERED_CLAIM":
        return {"role":"REGISTERED_CONTEXT_ONLY","id":ident,"paper_anchor_line":audit.anchors[ident]["line"]}
    if kind=="BLOB": return {"role":"STATIC_CODE_SNAPSHOT_ONLY","blob":ident,"url":"https://api.github.com/repos/xmeta/LogiStream/git/blobs/"+ident}
    if kind=="TABLE": return {"role":"TABLE_CONDITION_ONLY","header_line":int(ident)}
    if kind=="HISTORICAL_PROPOSITION": return {"role":"NOT_REASSESSED","historical_id":ident}
    if kind=="SAVED": return {"role":"SAVED_ARTIFACT_NOT_RUN",**payload["saved_artifacts"][ident]}
    if kind=="SAVED_RUN_UNKNOWN": return {"role":"SAVED_OBSERVATION_NOT_RUN",**payload["saved_observations"][ident],"execution_commit":None}
    if kind=="ARCHIVE": return {"role":"LEGACY_ARCHIVE_NAME_ONLY","name":ident,"execution_commit":None}
    if kind in LOCAL_TEXT: return {"role":"PAPER_POINTER_NOT_EXECUTION","pointer_type":kind,"paper_position":ident,"execution_commit":None}
    if kind=="POSTDATED_PR": return {"role":"POSTDATED_CONTEXT_ONLY",**payload["postdated"][ident],"baseline_atom_verdict_changed":False}
    if kind=="HISTORICAL_SAVED_ARTIFACT_RUN_UNCONFIRMED": return {"role":"PAPER_HISTORICAL_POINTER_ONLY","execution_commit":None}
    return {"role":"PLAN_POINTER_ONLY"}

def atom_view(audit,n,key,column,public):
    line=audit.lines[n-1].strip()
    if key is not None and (not isinstance(key,str) or not re.fullmatch(r"[A-Za-z0-9_.-]+",key)): fail("QUERY_ATOM_KEY")
    known=audit.atoms.get(key)
    if known and (known["line"]!=n or (column is not None and known["column"]!=column)): fail("QUERY_ATOM_SCOPE")
    candidates=[x for x in audit.atoms_by_line.get(n,[]) if column is None or x["column"]==column]
    spans=[x["span"] for x in candidates if x["span"] is not None]
    remaining=[]; start=None
    for i in range(len(line)+1):
        pending=(i<len(line) and line[i].isalnum() and not any(a<=i<b for a,b in spans))
        if pending and start is None: start=i
        if not pending and start is not None: remaining.append([start,i]);start=None
    overlaps=[]
    for i,x in enumerate(candidates):
        for y in candidates[i+1:]:
            if x["column"] is None and y["column"] is None and (x["span"] is None or y["span"] is None or
                max(x["span"][0],y["span"][0])<min(x["span"][1],y["span"][1])):
                overlaps.append([x["key"],y["key"]])
    answer={"status":"CHOOSE_EXACT_ATOM" if key is None and candidates else "UNMAPPED_ATOM",
       "coverage":"PARTIAL_OR_UNCONFIRMED","unreviewed_text_offsets":remaining if n not in audit.data_rows else [],
       "group_context_without_member_verdict":audit.atom_groups.get(n,[]),
       "scope_annotations_not_atom_verdicts":[q for q in audit.atom_payload["qualifiers"] if q["line"]==n],
       "overlapping_locations_not_semantic_equivalence":overlaps,
       "candidates":[{k:x[k] for k in ("key","span","column","status")} for x in candidates],"matched":None}
    if known:
        span=known["span"]
        answer["status"]=known["status"]
        answer["matched"]=dict(known,source_role=atom_source(audit,known,public))
    if not key and candidates and all(x["status"]=="POINTER_ONLY" for x in candidates):
        answer["status"]="POINTER_ONLY"
    if str(n) in audit.atom_payload["revision_notes"]:
        answer["note"]=audit.atom_payload["revision_notes"][str(n)]
    return answer
