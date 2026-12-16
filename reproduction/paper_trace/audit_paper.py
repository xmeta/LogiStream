"""Read-only traceability view for the fixed LogiStream v0.2 paper."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from .audit_scope import validate_scope, scoped_claim, table_scope, normalized_sha
from .audit_atoms import load_atoms, atom_view

PAPER = "docs/LogiStream_Paper_v02_ja.md"
REGISTRY = "research/registry.json"
BASE = "1add21377c49443eccadb522a0708960841cb2b1"
PAPER_BLOB = "a79133a969f8e1928ab61ca099156b21e42951bb"
REGISTRY_BLOB = "994becbe14b6b093af668f215424c8fa6ac83b86"
PUBLIC = "https://github.com/xmeta/LogiStream/blob/"
FAIL_CLOSED = "NOT_ESTABLISHED"
PUBLIC_MANIFEST_SHA256 = "3ced2fa3c6eaedf9ba827028ed66859b653754153ea356dea8d8a49b30f99af5"
from .inputs import read_fixed, repo_root, SourceInputError

PACKAGE = Path(__file__).resolve().parent

def package_json(name):
    return json.loads(read_fixed(PACKAGE,name))

class InvalidAudit(ValueError):
    pass

def check(condition, code):
    if not condition:
        raise InvalidAudit(code)

def git_blob(payload):
    return hashlib.sha1(f"blob {len(payload)}\0".encode() + payload).hexdigest()

def split_cells(line):
    return [x.strip() for x in re.split(r"(?<!\\)\|", line.strip()[1:-1])]

def source_url(line):
    return f"{PUBLIC}{BASE}/{PAPER}#L{line}"

def unique(items, field, reason):
    keyed = {v[field]:v for v in items}
    check(len(keyed)==len(items), reason)
    return keyed

def project(registry, lines):
    check(registry["schema_version"]==2,"REGISTRY_SCHEMA")
    claims=unique(registry["claims"],"id","REGISTRY_DUPLICATE_CLAIM")
    mapping=unique(registry["paper_mapping"],"claim","REGISTRY_DUPLICATE_MAPPING")
    evidence=unique(registry["experiments"],"id","REGISTRY_DUPLICATE_EVIDENCE")
    anchors=unique([{"id":m[1],"line":n} for n,line in enumerate(lines,1)
        if (m:=re.fullmatch(r'<a id="(LS-[A-Z0-9-]+)"></a>',line))],"id","PAPER_DUPLICATE_ANCHOR")
    check(claims.keys()==mapping.keys()==anchors.keys(),"ANCHOR_SET")
    for q, located in anchors.items():
        i=located["line"]
        check(mapping[q]=={"claim":q,"path":PAPER,"anchor":q},"ANCHOR_MAPPING")
        check(lines[i]==f"### {q} — {claims[q]['status']}","ANCHOR_STATUS")
        check(all(k in evidence for k in claims[q]["evidence"]),"EVIDENCE_LINK")
        located["registry_status"]=claims[q]["status"]
        # The registry statement itself is intentionally never projected.
        located["evidence"]=claims[q]["evidence"]
    valid_oid=lambda x: isinstance(x,str) and re.fullmatch(r"[a-f0-9]{40}",x)
    for v in evidence.values():
        check(valid_oid(v["snapshot"]) and valid_oid(v["blob_sha"]),"SAVED_PIN")
        for a in v["artifacts"]:
            src,head=a["version_source"],a["execution_commit"]
            check((src=="UNRECORDED" and head is None) or (src in {"RESULT_HEAD","REPORT"} and valid_oid(head)),
                  "EXECUTION_PIN")
            check(valid_oid(a["blob_sha"]),"ARTIFACT_BLOB")
    return anchors,evidence

def scan_tables(lines):
    within=set()
    header_by_row={}
    tables={}
    for i in range(1,len(lines)):
        if not (re.fullmatch(r"\s*\|.*\|\s*",lines[i-1]) and
                re.fullmatch(r"\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*",lines[i])):
            continue
        cols=split_cells(lines[i-1])
        j=i+2
        while j<=len(lines) and re.fullmatch(r"\s*\|.*\|\s*",lines[j-1]):
            fields=split_cells(lines[j-1])
            check(len(fields)==len(cols),"TABLE_WIDTH")
            header_by_row[j]=i
            j+=1
        tables[i]=cols
        within.update([i,i+1])
    return tables,header_by_row,within

def reviewed_digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
                  separators=(",",":")).encode("utf-8")).hexdigest()

def load_manifest(raw, lines, evidence, rows):
    check(raw["schema"]==1 and raw["paper_blob"]==PAPER_BLOB and raw["registry_blob"]==REGISTRY_BLOB,"MANIFEST_VERSION")
    items=unique(raw["items"],"id","MANIFEST_DUPLICATE_ID")
    check(reviewed_digest(raw)==PUBLIC_MANIFEST_SHA256,"PUBLIC_PROJECTION_DRIFT")
    allowed={"LIMIT_ONLY","DEFINITION_ONLY","LEGACY_REPORTED","REGISTERED_REPORT","SEPARATE_REPORT","NOT_EVALUATED"}
    for v in items.values():
        check(v["status"] in allowed,"STATUS_PROMOTION")
        n=v["line"]
        related=v["related"]
        check(isinstance(n,int) and 1<=n<=len(lines) and lines[n-1].strip(),"ITEM_LOCATION")
        check(isinstance(related,list) and len(related)==len(set(related)) and all(
            isinstance(q,int) and 1<=q<=len(lines) and lines[q-1].strip() and not lines[q-1].lstrip().startswith("<a id=")
            for q in related),"RELATED_LOCATION")
        check(v["reason"].strip(),"REASON_MISSING")
        links=v["reports"]
        check(all(r in evidence for r in links),"MANIFEST_REPORT")
        mode=v["execution"]["kind"]
        check(mode in {"REGISTERED_RESULT","UNRECORDED","NOT_APPLICABLE"},"EXECUTION_KIND")
        if mode=="REGISTERED_RESULT":
            a=v["execution"]
            matches=[x for e in links for x in evidence[e]["artifacts"] if x["path"]==a["path"]]
            check(v["status"]=="REGISTERED_REPORT" and len(matches)==1 and
                matches[0]["execution_commit"]==a["commit"] and a["commit"] is not None,"EXECUTION_SCOPE")
        else:
            check(set(v["execution"])=={"kind"},"EXECUTION_UNSUPPORTED")
    def item(k):
        check(k in items,"REQUIRED_BOUNDARY_MISSING")
        return items[k]
    check(item("delta-nonexpansive")["related"]==[320],"RELATED_FALSE_NONEXPANSION")
    check(item("input-main")["line"]==82 and item("input-main")["related"]==[84],"INPUT_NUMERATOR_LOCATION")
    follow=item("input-supplement")
    check(follow["line"]==84 and follow["status"]=="SEPARATE_REPORT" and follow["reports"]==["E-INPUT"]
          and follow["execution"]=={"kind":"UNRECORDED"},"LS48A_EXECUTION_UNRECORDED")
    row=item("calibration-ineligible")
    check(row["line"] in rows and all(cell==chr(0x2014) for cell in split_cells(lines[row["line"]-1])[1:5])
          and row["normalized_status"]=="NO_CALIBRATION_ELIGIBLE_SETTING"
          and row["assessment"]=="INELIGIBLE_VALUES_ABSENT_NOT_ZERO","INELIGIBLE_NOT_ZERO")
    check(item("alarm-vs-recertification")["classification"]=={"alarm":False,"recertified":False},"ALARM_NOT_RECERTIFICATION")
    check(item("legacy-edits")["reports"]==[] and item("legacy-edits")["execution"]=={"kind":"UNRECORDED"},
          "LEGACY_EDITS_NOT_TRUTH")
    bands=raw["ranges"]
    check([(x["first"],x["last"]) for x in bands]==[(1,154),(155,742),(743,878),(879,1329),(1330,1617),(1618,1899)]
          and all(x["unresolved"].strip() for x in bands),"RANGE_COVERAGE")
    props=raw["propositions"]
    check({x["number"] for x in props}==set(range(1,20)) and len(props)==19,"PROPOSITION_SET")
    for x in props:
        n,k=x["line"],x["number"]
        check(1<=n<=len(lines) and re.search(rf"命題{k}(?![0-9])",lines[n-1]) and
              x["status"]=="NOT_REASSESSED" and x["current_claim_id"] is None and x["reason"].strip(),"PROPOSITION_SCOPE")
    return items

class Audit:
    def __init__(self, paper, registry, manifest, scope_payload=None):
        check(git_blob(paper)==PAPER_BLOB,"PAPER_BLOB")
        check(git_blob(registry)==REGISTRY_BLOB,"REGISTRY_BLOB")
        self.lines=paper.decode("utf-8").removesuffix("\n").split("\n")
        self.anchors,self.evidence=project(json.loads(registry),self.lines)
        self.tables,self.data_rows,self.table_markup=scan_tables(self.lines)
        self.items=load_manifest(manifest,self.lines,self.evidence,self.data_rows)
        self.ranges=manifest['ranges']; self.propositions=manifest['propositions']
        if scope_payload is None:
            scope_payload=package_json("audit_scope_data.json")
        self.scope=validate_scope(self,scope_payload,manifest)
        self.atom_payload=package_json("audit_atoms_data.json")
        self.atoms,self.atoms_by_line,self.atom_groups=load_atoms(self,self.atom_payload,normalized_sha)
        self.by_line={}
        for item in self.items.values():
            self.by_line.setdefault(item["line"],[]).append(item)

    def lookup(self,n,column=None,atom=None):
        check(1<=n<=len(self.lines),"LINE_RANGE")
        if column is not None:
            check(n in self.data_rows and 1<=column<=len(self.tables[self.data_rows[n]]),"COLUMN_RANGE")
        records=self.by_line.get(n,[])
        source_kind="PROSE_OR_DEFINITION"
        value=None
        if n in self.data_rows:
            source_kind="TABLE_DATA"
            hd=self.data_rows[n]; width=len(self.tables[hd])
            value={"header_line":hd,"column_count":width} if column is None else {
                "header_line":hd,"column":column,"source_locator":source_url(n)}
        elif re.match(r"^\s*関連[:：]",self.lines[n-1]): source_kind="PURE_POINTER"
        elif n in self.table_markup: source_kind="TABLE_STRUCTURE"
        elif not self.lines[n-1].strip(): source_kind="BLANK"
        elif 1739<=n<=1850 and n!=1741: source_kind="BIBLIOGRAPHY"
        elif re.match(r"\s*(#|<a id=|<!--)",self.lines[n-1]): source_kind="SECTION_OR_MARKUP"
        anchors=[r for r in self.anchors.values() if n in (r["line"],r["line"]+1)]
        ids={e for row in records+anchors for e in row.get("reports",row.get("evidence",[]))}
        roles={k:{row.get("report_role","REGISTERED_REPORT_CONTEXT") for row in records+anchors
              if k in row.get("reports",row.get("evidence",[]))} for k in ids}
        reports={}
        for k in sorted(ids):
            raw=self.evidence[k]
            if roles[k]=={"REPORT_ONLY"}:
                reports[k]={"id":k,"path":raw["path"],"blob_sha":raw["blob_sha"],"snapshot":raw["snapshot"],
                            "url":f"{PUBLIC}{raw['snapshot']}/{raw['path']}",
                            "role":"REPORT_ONLY","execution_status":"UNRECORDED_FOR_THIS_ITEM"}
            else:
                reports[k]={"id":k,"path":raw["path"],"snapshot":raw["snapshot"],"blob_sha":raw["blob_sha"],
                            "role":"REPORT_CONTEXT_ONLY","url":f"{PUBLIC}{raw['snapshot']}/{raw['path']}"}
                explicit={row["execution"]["path"] for row in records if row.get("report_role")=="EXECUTION_BOUND_REPORT"
                          and k in row.get("reports",[]) and row["execution"]["kind"]=="REGISTERED_RESULT"}
                if explicit and roles[k]=={"EXECUTION_BOUND_REPORT"}:
                    reports[k]["artifacts"]=[a for a in raw["artifacts"] if a["path"] in explicit]
                    reports[k]["role"]="EXECUTION_BOUND_REPORT"
        pending=(not records and source_kind in {"PROSE_OR_DEFINITION","TABLE_DATA"})
        for k in roles:
            if roles[k]=={"REPORT_ONLY"} and n==84 and k=="E-INPUT":
                q=self.scope["followup_input"]
                start,end=q["report_lines"]
                reports[k]["url"]+=f"#L{start}-L{end}"
                reports[k]["claim_specific_scope"]=q
        h=self.data_rows.get(n,n if n in self.tables else None)
        tv=table_scope(self,h,column) if h is not None else None
        public_records=[{k:row[k] for k in ("id","line","status","reason","related","reports","execution")} for row in records]
        return {"line":n,"source_seen":source_url(n),"source_kind":source_kind,"table":value,
                "table_scope":tv,
                "claim_scopes_at_anchor_or_following_status_heading":[scoped_claim(self,x["id"],PUBLIC) for x in anchors],
                "atom_scope":atom_view(self,n,atom,column,PUBLIC),
                "range_scope":next(x for x in self.ranges if x["first"]<=n<=x["last"]),
                "historical_propositions_at_line":[x for x in self.propositions if x["line"]==n],
                "registered_anchors_at_line":anchors,"manual_items":public_records,"public_report_links":reports,
                "item_assessment":"NOT_INDIVIDUALLY_MAPPED" if pending else ("LIMITED_TRACE_ONLY" if records else ("POINTER_ONLY" if source_kind=="PURE_POINTER" else "NOT_A_STANDALONE_ASSESSMENT")),
                "scientific_acceptance":FAIL_CLOSED}

    def summary(self):
        return {"source_commit":BASE,"paper_blob":PAPER_BLOB,"registry_blob":REGISTRY_BLOB,
                "registry_anchors":len(self.anchors),"report_records":len(self.evidence),"tables":len(self.tables),
                "table_rows":len(self.data_rows),"table_cells":sum(len(self.tables[h]) for h in self.data_rows.values()),
                "curated_items":len(self.items),"atom_review_candidates":len(self.atoms),"atom_unjoined_ranges":self.atom_payload["not_yet_joined"],"atom_semantic_coverage":"PARTIAL; completeness not asserted","group_notes_not_atom_verdicts":len(self.atom_payload["groups"]),"registered_claim_scope_count":len(self.scope["claim_scopes"]),"scoped_table_count":len(self.scope["table_scopes"]),"curated_integrity":"Matches an independently pinned reviewed record, not proof of the record or full semantic coverage.","historical_propositions":len(self.propositions),"range_scopes":self.ranges,"individual_coverage":"PARTIAL; semantic atom denominator undetermined",
                "scientific_acceptance":FAIL_CLOSED}

def pinned_input_bytes(root):
    paper=read_fixed(root,PAPER)
    check(git_blob(paper)==PAPER_BLOB,"PAPER_BLOB")
    registry=read_fixed(root,REGISTRY)
    check(git_blob(registry)==REGISTRY_BLOB,"REGISTRY_BLOB")
    return paper,registry

def probe_fixed_root(root):
    try:
        pinned_input_bytes(root)
    except (InvalidAudit, SourceInputError) as exc:
        return str(exc)
    return "FIXED"

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path,nargs="?",default=repo_root(),help="repository root; defaults to this package checkout")
    views=ap.add_mutually_exclusive_group()
    views.add_argument("--line",type=int)
    views.add_argument("--claim")
    views.add_argument("--proposition",type=int)
    ap.add_argument("--column",type=int)
    ap.add_argument("--atom")
    ap.add_argument("--require-accepted",action="store_true")
    ns=ap.parse_args(argv)
    check((ns.column is None and ns.atom is None) or ns.line is not None,"COLUMN_OR_ATOM_REQUIRES_LINE")
    au=Audit(*pinned_input_bytes(ns.root),package_json("audit_manifest.json"))
    if ns.claim is not None:
        result=scoped_claim(au,ns.claim,PUBLIC)
        result["source_seen"]=source_url(result["line"])
    elif ns.proposition is not None:
        check(1<=ns.proposition<=19,"PROPOSITION_RANGE")
        result=next(x for x in au.propositions if x["number"]==ns.proposition).copy()
        result["source_seen"]=source_url(result["line"])
        result["scientific_acceptance"]=FAIL_CLOSED
    else:
        result=au.summary() if ns.line is None else au.lookup(ns.line,ns.column,ns.atom)
    print(json.dumps(result,ensure_ascii=False,sort_keys=True))
    return 3 if ns.require_accepted else 0

if __name__=="__main__":
    try:
        raise SystemExit(main())
    except (InvalidAudit, OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise SystemExit(f"audit blocked: {exc}")
