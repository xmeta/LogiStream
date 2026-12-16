"""Frozen scope joins. This is not a proof or efficacy verifier."""
import hashlib
import json
import re

SCOPE_HASH = "31026bd25ba212a52a896c99722a9a7c24f56401539aa1c139a7fc5dd8835c2f"
RANGES_HASH = "c0553475c0a41204227c587515b1602d7269a314f80280d5ff687fc3dbd6388f"
PROPOSITIONS_HASH = "db739d0720769a07cccff9161163618ccc839377f31904ebf1b029ca8f0864ce"

def normalized_sha(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                        separators=(",",":")).encode()).hexdigest()

def fail(reason):
    raise ValueError(reason)

def validate_scope(audit, payload, manifest):
    if normalized_sha(manifest.get("ranges"))!=RANGES_HASH:
        fail("RANGE_REVIEW_RECORD_DRIFT")
    if normalized_sha(manifest.get("propositions"))!=PROPOSITIONS_HASH:
        fail("PROPOSITION_REVIEW_RECORD_DRIFT")
    # Never take display text from an unpinned user or candidate field.
    if normalized_sha(payload)!=SCOPE_HASH:
        fail("SCOPE_REVIEW_RECORD_DRIFT")
    source=payload["source"]
    if set(payload["claim_scopes"])!=set(audit.anchors):
        fail("CLAIM_SCOPE_COVERAGE")
    if set(map(int,payload["table_scopes"]))!=set(audit.tables):
        fail("TABLE_SCOPE_COVERAGE")
    if not set(payload["checked_report_ids"]).issubset(audit.evidence):
        fail("REPORT_SCOPE_REFERENCE")
    for k,x in payload["claim_scopes"].items():
        anchor=audit.anchors[k]
        if x["status"]!=anchor["registry_status"] or x["evidence"]!=anchor["evidence"]:
            fail("CLAIM_SCOPE_WRONG_REGISTRY_RECORD")
    for claim,bindings in payload["direct_claim_bindings"].items():
        for eid,b in bindings.items():
            if eid not in audit.anchors[claim]["evidence"] or b["role"] not in {"SCOPED_SUPPORT","RELATED_CONTEXT_ONLY"}:
                fail("DIRECT_REPORT_BINDING_SCOPE")
            expected_paths={x["path"] for x in audit.evidence[eid]["artifacts"]}
            if not set(b["artifacts"])<=expected_paths or (b["role"]=="RELATED_CONTEXT_ONLY" and b["artifacts"]):
                fail("DIRECT_ARTIFACT_BINDING_SCOPE")
    for h,x in payload["table_scopes"].items():
        h=int(h)
        if len(x["roles"])!=len(audit.tables[h]) or set(x["roles"])-payload["role_labels"].keys():
            fail("TABLE_SCOPE_WRONG_COLUMNS")
        if not set(x["exact_evidence_ids"])<=audit.evidence.keys(): fail("TABLE_REPORT_SCOPE")
        if any(not (1<=l<=len(audit.lines) and audit.lines[l-1].strip()) for l in x["condition_lines"]):
            fail("TABLE_CONDITION_COORDINATE")
    return payload

def explicit_report_lines(location, k, used):
    if not location:
        return None
    digit=r"([0-9]+)(?:[–-]([0-9]+))?"
    if len(used)==1 and (m:=re.fullmatch(digit,location)):
        return [int(m[1]),int(m[2] or m[1])]
    if m:=re.search(rf"(?:^|;\s*){re.escape(k)}:{digit}",location):
        return [int(m[1]),int(m[2] or m[1])]
    # LS-ROLE's line range is explicitly the E-ROLE report, not E-PHASE5.
    if k=="E-ROLE" and used==["E-ROLE","E-PHASE5"] and (m:=re.fullmatch(digit,location)):
        return [int(m[1]),int(m[2] or m[1])]
    return None

def scoped_claim(audit, ident, public):
    if ident not in audit.anchors:
        fail("UNKNOWN_CLAIM_ID")
    a=audit.anchors[ident]
    c=audit.scope["claim_scopes"][ident]
    out={"id":ident,"line":a["line"],"source_role":"registered_statement_locator","recorded_status":a["registry_status"],
         "in_scope":c["in_scope"],"outside_scope":c["outside_scope"],
         "bound_reports":[],"issue_context":[f"https://github.com/xmeta/LogiStream/issues/{i}" for i in c["issue_context"]],
         "audit_state":"STATIC_SCOPE_LINK_ONLY","scientific_acceptance":"NOT_ESTABLISHED"}
    for k in c["evidence"]:
        e=audit.evidence[k]
        rng=explicit_report_lines(c["report_locations"],k,c["evidence"])
        url=f"{public}{e['snapshot']}/{e['path']}"
        if rng: url+=f"#L{rng[0]}-L{rng[1]}"
        binding=audit.scope["direct_claim_bindings"].get(ident,{}).get(k)
        role=binding["role"] if binding else "REGISTERED_REPORT_SCOPE_ONLY"
        exact_ranges=binding["lines"] if binding else ([rng] if rng else [])
        base=f"{public}{e['snapshot']}/{e['path']}"
        urls=[f"{base}#L{q[0]}-L{q[1]}" for q in exact_ranges] or [base]
        paths=set(binding["artifacts"]) if binding and role=="SCOPED_SUPPORT" else set()
        out["bound_reports"].append({"id":k,"url":urls[0],"report_urls":urls,"location_ranges":exact_ranges,"role":role,
          "report_snapshot":e["snapshot"],"report_blob":e["blob_sha"],
          "report_blob_statically_checked":k in audit.scope["checked_report_ids"],
          "artifact_registrations":[{k:x[k] for k in ("path","blob_sha","execution_commit","version_source")} for x in e["artifacts"] if x["path"] in paths],
          "reported_code_only":binding.get("reported_code_only") if binding else None,
          "boundary":"Registry and version references are not fresh runs. Only reviewed same-claim matching artifacts appear; related material is not direct evidence."})
    return out

def table_scope(audit,h,column=None):
    item=audit.scope["table_scopes"][str(h)]
    labels=audit.scope["role_labels"]
    cols=audit.tables[h]
    role_view=[{"column":i+1,"role":labels[role]} for i,(q,role) in enumerate(zip(cols,item["roles"]))]
    return {"header_line":h,"scope_note":item["context"],"condition_lines":item["condition_lines"],
            "applies_to":"TABLE_AND_COLUMN_CONTEXT_ONLY",
            "scope_boundary":"A table note describes the whole table. A column role describes a column, not the selected cell. Neither establishes that a condition applies to that cell or that the cell has direct evidence. Inspect the cited row and any separately mapped cell.",
            "columns":role_view if column is None else role_view[column-1:column],
            "reference_category":item["evidence_kind"],"exact_evidence_ids":item["exact_evidence_ids"],"not_implied":item["do_not_infer"],
            "audit_state":"PAPER_TABLE_SCOPE_ONLY","independent_measurement_check":False}
