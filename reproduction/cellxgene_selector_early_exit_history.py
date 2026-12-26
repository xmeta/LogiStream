"""Static audit of frozen r6 early-exit evidence. No timing, replay or network.

B is the exact historical r5 selector, not r5's unconditional-recheck arm.
C is its one-function early-mismatch variant. Neither archive is imported.
"""
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import statistics as st

from reproduction import cellxgene_recheck_cost_history as r3
from reproduction import cellxgene_recheck_physical_history as r4
from reproduction import cellxgene_selector_history as r5

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = "LSA-0-candidate-001-r6"
EVIDENCE = Path("research/architecture_versions/evidence") / CANDIDATE
ARTIFACT_SHA = {
    "functional-author.md": "120172223e30881fed9a092f71615a70eb175cda92a26a53025f62307740ede9",
    "functional-author-runner.py": "b8955ff881f69881b5752135d61d0613fa042a8e940011f4793dfac4595cc5a7",
    "functional-author-payload.json": "d65a58e1fec50258b9dbf486c00da7938fd24458a510f902899ceafca867ac47",
    "functional-author-stdout.txt": "6436ee28c31c07a9f508a104f1acbb2f3f13ae8c9c63667bb1fa05977adb070b",
    "functional-independent-verify.py": "484c285977b6134b46d972e88be243c1257fe8b992e933fa29596da1014f8e46",
    "functional-independent-result.json": "892adcc26c598e7cc757bd11f6aef70b6f5aae9cfaf43556c997bfa00571619d",
    "functional-input-checks.json": "fb45dd5169de7778a2738d040ec57697f412754322bd4c2a2299f5ee997bf2ab",
    "functional-author-rerun-result.json": "87fa4bd8aea0663a94d4ee515b3043fc77fdf218d6ce606cd71350b44f6ffadd",
    "functional-author-rerun-log.txt": "d5c619a18a4d0569d1ffd12c1052f33e08c5405007746dffa9f1a18954175e36",
    "functional-independent-report.md": "83ac06d08653754b53dc6e472428e18fa98b8b3fc9cecc54be4322f364a2b61f",
    "old-selector.py": "963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165",
    "new-selector.py": "0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc",
    "physical-plan.json": "4643c3a0fe140ed1aad0f2ccb6e8164bdef6e99b8778fe57ddb2fd9d5510719f",
    "worker.py": "38a5790d9ed71cb28f2e6eca7f40caf2f8a4985ce7ef272dc18e6f5131ff1f81",
    "orchestrator.py": "3657ddb6f253f25f3ca11eef23110205d669ba2f8f9b6c74441771aa9343854d",
    "analysis.py": "9cc9ee21c6bff5106da479c6c76f174c89a4091a05044b6a93be5a0edd3e8a7c",
    "physical-report.md": "ac3c93a59f56e009e69221de86f2d43fa0698a20bd33768e8b772ec4eb1359bb",
    "raw.json": "792304292c470abd2f74f3d369b19e518c4a7131dd4b24cf25d49a93007786c6",
    "raw-manifest.json": "417c70e1090ad24a115716abfb353696881b3d04a5e81536d221ae3e97e2e45a",
    "summary-part-1.txt": "fa5f64a69ddc9d7e53022c9198ebf8152bf37dc6a42532761d89cead48942168",
    "summary-part-2.txt": "f191dfa4bf4b667435e136c871e8c081754aefc212e5b71f7ae03aea3d9bd555",
    "summary-part-3.txt": "0660081c0f13e10e303c368529ca33c2c141f2f43e4fdff17f762ffcae52db5e",
    "summary-part-4.txt": "e43165362820590c7834c0944224f67476d4acbbb7b6d61ba6811e2144ef3f6e",
    "summary-manifest.json": "d1021cf24d8ca34a79acac0afb9631dc2b2ffa99d2e809e303dc420730e0e7dd",
    "physical-independent-report.md": "5745538b7ed647e7e72a001d710fce9fbdf35ded44c701d6825fa5a7d5c9d37b",
    "independent-audit.json": "525fe8c5b14b915be57fac43258ea4690e1a182504c18f7e2b10854c0fbc6ef6",
    "independent-recalculate-cell.py": "d2588b41f1791fcb26f5dcb73d1817fc07de3fbd2335722ca3d9757666b99ac2",
    "independent-cell-1.json": "0ce4775c2950e3347f21beeaef7ec66d96730dc9d1d58b9b608602817dcb6a7b",
    "independent-cell-2.json": "6e07aaa1c3f3a4a24bca4ea7142a5b1eed4e108770ff3a75af8a94905ec32e7c",
    "independent-cell-3.json": "49df29a5315615b0b7f8a7b593d96dd44cedebf5a17bd613f693d855f05b8fe8",
    "independent-cell-4.json": "e1e2549d32af2b138ed01b23b578a1111292cd3753b03fca70fd2a8b066231d0",
    "independent-cell-5.json": "f348e11db36ecb17b71e73d4443ca5900346d308570b1fa3f88bbe0e50cfbf08",
    "independent-cell-6.json": "2bbc1d3a010078a07c6f98c3eab20f988bc3757dfa028107e563a24b7d5b8338",
    "independent-cell-7.json": "e5885015e5a35cf3673013844d7b76d4d225cb0e3b63169c8ac7ac19a87e07da",
    "independent-cell-8.json": "0616ef8e0b5088c9bae9ee4d1fa773f9627197518ba7df613e9fd995248e4558",
    "independent-cell-9.json": "253f4626d2ba756b08210a7af86f4faeebf952ab61efecc112d651b395dc8e81",
    "provenance.json": "6b60f20e9c8eca4e528cb5ac7e02e7029aebbc085c183a5a1aac6d42645fb7a4"
}
OLD = ("963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165",
       "3cf4aec557ccef44792a4fce63c4dfe983bcc872", 5636)
NEW = ("0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc",
       "55eb827ac82d448fb3c93ed680b5e508b5b62b76", 6373)
TEST = ("81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847",
        "fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e", 20623)
RAW_SHA = "792304292c470abd2f74f3d369b19e518c4a7131dd4b24cf25d49a93007786c6"
SUMMARY_SHA = "15bf76b806689867faacd1a96ee27d30acb273f66026925adce539d84e35ec56"
ORIGINAL_DERIVATIVES = {
    "functional-author.md": "16976d5e36daaef22877a229ff6cfcc23e66bc5a37b3850e7e246c2c50e681aa",
    "functional-independent-report.md": "3070c7685c5b2949e3cd319697ba7105336fa6a47a5e276b97718bca2423497c",
    "raw-manifest.json": "8663def3835fa60341496c6ea04bfb41dc1c92a85c2da8f97624a2fcd45a9ba6",
    "summary-manifest.json": "5460c331bc6b761eb9235ebd4307b25eb406b2e2e46153634e659b470bdbbd1c",
    "physical-independent-report.md": "c278d72cd0de80cd1e17d57db92adaf6e4af524a8c5330f1e763a0e7e70270ed",
    "independent-audit.json": "bb1e6e6b0a196a9b013e92d4df487f73b2866ac0f7cbe3f4065cf35a50bc85b3"
}
CELLS = r4.CELLS
METRICS = r4.METRICS
ROWS_SHA = r5.SELECTOR_ROWS_SHA
CELL_FIELDS = ("wall","cpu","RSS_warm","RSS_final")

def require(ok, why):
    if not ok: raise ValueError(why)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def compact(obj):
    return json.dumps(obj,separators=(",",":"),ensure_ascii=True).encode("ascii")

def read_artifacts(root=ROOT):
    return {k:(root/EVIDENCE/k).read_bytes() for k in ARTIFACT_SHA}

def signature(raw):
    return sha(raw),r3.content_blob(raw),len(raw)

def load_artifacts(blobs):
    require(type(blobs) is dict and set(blobs)==set(ARTIFACT_SHA),"artifact set")
    for name,pin in ARTIFACT_SHA.items():
        require(type(blobs[name]) is bytes and sha(blobs[name])==pin,name+" digest")
    data={name:json.loads(raw) for name,raw in blobs.items() if name.endswith(".json")}
    raw=blobs["raw.json"]; rm=data["raw-manifest.json"]
    require(len(raw)==rm["raw_bytes"]==56065 and sha(raw)==rm["raw_sha256"]==RAW_SHA
            and rm["raw_file"]=="raw.json" and len(rm["parts"])==2,"raw manifest")
    at=0
    for i,part in enumerate(rm["parts"],1):
        require(part["original_part"]==i and sha(raw[at:at+part["bytes"]])==part["sha"],"raw part")
        at+=part["bytes"]
    require(at==len(raw),"raw part sizes")
    sm=data["summary-manifest.json"];parts=sm["parts"]
    require([x["file"] for x in parts]==[f"summary-part-{i}.txt" for i in range(1,5)],"summary parts")
    for p in parts:
        require(len(blobs[p["file"]])==p["bytes"] and sha(blobs[p["file"]])==p["sha"],"summary part digest")
    summary=b"".join(blobs[p["file"]] for p in parts)
    require(len(summary)==sm["summary_bytes"]==151118 and sha(summary)==sm["summary_sha256"]==SUMMARY_SHA,
            "summary digest")
    data["summary"]=json.loads(summary)
    provenance=data["provenance.json"]
    prov={x["file"]:x for x in provenance["artifacts"]}
    require(set(prov)==set(ARTIFACT_SHA)-{"provenance.json"} and len(prov)==len(provenance["artifacts"]),
            "provenance set")
    for n,x in prov.items():
        require(x["archive_sha256"]==ARTIFACT_SHA[n],"provenance artifact pin")
        if n in ORIGINAL_DERIVATIVES:
            require(x["kind"]=="derived" and x["original_sha256"]==ORIGINAL_DERIVATIVES[n]
                    and type(x["transform"]) is str,"public-relative derivative provenance")
        else:
            require(x["kind"]=="exact" and x["original_sha256"]==ARTIFACT_SHA[n]
                    and x["transform"] is None,"exact archival provenance")
    require(provenance["physical_attempts"]==1 and provenance["independent_physical_retest"]=="PROHIBITED_NOT_RUN"
            and provenance["default"]=="LSA-0 direct" and provenance["disposition"]=="NO_GO_HOLD","provenance disposition")
    return data

def outside_comparator(raw):
    tree=ast.parse(raw);nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_same_key"]
    require(len(nodes)==1,"single comparator function")
    node=nodes[0];lines=raw.splitlines(keepends=True)
    outside=(b"".join(lines[:node.lineno-1]),b"".join(lines[node.end_lineno:]))
    tree.body.remove(node)
    return outside,ast.dump(tree,include_attributes=False)

def check_sources(blobs,data,logical,prior_author):
    require(sha(prior_author)==r5.ARTIFACT_SHA["functional-author.md"],"prior author digest")
    historical=r5.historical_sources(prior_author)
    old=blobs["old-selector.py"];new=blobs["new-selector.py"]
    test=historical["tests/test_cellxgene_recheck_selector_dev.py"]
    require(old==historical["reproduction/cellxgene_recheck_selector_dev.py"]
            and signature(old)==OLD and signature(new)==NEW and signature(test)==TEST,
            "frozen selector/test bytes; not live implementation")
    require(outside_comparator(old)==outside_comparator(new),"same_key-only byte/AST change")
    payload=data["functional-author-payload.json"]
    require(payload["old"].encode()==old and payload["new"].encode()==new and payload["tests"].encode()==test
            and payload["plan"]==logical,"functional payload pins")
    ss={x["path"]:x for x in payload["sources"]}
    require(len(ss)==len(payload["sources"])==6 and set(ss)==set(logical["source_sha"]),"historical source set")
    packet={}
    for path in logical["source_sha"]:
        item=ss[path];pin=logical["source_sha"][path];raw=item["source"].encode()
        require(signature(raw)[:2]==(pin["sha256"],pin["blob"]) and
                item["blob"]==pin["blob"] and item["sha256"]==pin["sha256"],"historical source bytes")
        packet[path]={k:item[k] for k in ("source","blob","sha256")}
    require(sha(compact(packet))==r4.SOURCE_PACKET_SHA,"physical source packet reconstruction")

def recorded(logical,record):
    # Reuse r5's row digest derivation, never its old-track raw/dispatch checker.
    # Its B is unconditional recheck, but its C is historical exact selector.
    rows,expected,legacy_dispatch=r5.recorded_selector_rows(logical,record)
    dispatch={}
    for cell,previous in legacy_dispatch.items():
        routes=previous["selector_routes"];r=routes.get("RECHECKED",0);e=8-r
        require(previous["recheck"]["C"]==r and previous["evaluate"]["C"]==e
                and expected[cell]["B"]==expected[cell]["C"],"fixed finite selector premise")
        dispatch[cell]={"recheck":{"A":0,"B":r,"C":r},"evaluate":{"A":8,"B":e,"C":e},
                        "selector_routes":{"B":routes,"C":routes}}
    return rows,expected,dispatch

def check_functional(blobs,data,logical,record,prior_author):
    check_sources(blobs,data,logical,prior_author)
    rows,expected,dispatch=recorded(logical,record)
    author=json.loads(blobs["functional-author-stdout.txt"].splitlines()[-1])
    rerun=json.loads(blobs["functional-author-rerun-log.txt"].splitlines()[-1])
    require(author==rerun==data["functional-author-rerun-result.json"],"author functional rerun receipt")
    independent=data["functional-independent-result.json"]
    require(author["original_suite"]=={"old":6,"new":6} and
            author["rows_sha256"]==independent["canonical_rows_sha256"]==ROWS_SHA and
            independent["canonical_rows"]==rows and
            independent["labels_each"]=={"ALLOW":54,"DENY":12,"UNKNOWN":6} and
            independent["outside_same_key_bytes_ast_identical"] is True and
            author["hostile_calls"]==independent["foreign_calls"]=={} and
            author["physical"]==independent["physical"]=="NOT_RUN","functional records")
    require(sum(author["comparison"].values())==111 and sum(author["boundaries"].values())==207
            and author["early_suffix_validation_checks"]==42 and
            independent["independent_boundary_counts"]=={"exact_typed_cartesian_pairs":16384,"foreign_slot_side":56,"foreign_shape":14,"early_distinct_late_poison":42,"skip_late_type_observed":42,"different_slot_step":21,"poison_current":21,"poison_prior":21,"scope":12,"bad_scope_cap":12,"initial_boundary":9,"recheck_boundary":9,"bad_receipt_fallback":48,"early_mismatch_malformed_prior":3,"post_fault_normal":3}, "functional boundaries")
    t=independent["totals"]
    require(t=={"old_shape_calls":186,"new_shape_calls":72,"direct_ticks":22371,"unconditional_ticks":15806,"selector_ticks":15806,"rechecks":24,"evaluate":48,"requests":72,"unconditional_rechecks":57,"old_same_calls":57,"new_same_calls":57,"old_predicates":1302,"new_predicates":996,"comparisons_each":246,"unconditional_fallbacks":33},"functional totals")
    require(author["structural_totals"]=={"old":{"shape_calls":186,"same_calls":57,"shape_field":1302,"paired_left":0,"paired_right":0,"comparison":246},"new":{"shape_calls":72,"same_calls":57,"shape_field":504,"paired_left":246,"paired_right":246,"comparison":246}},"instrumented structural totals")
    require(len(author["cells"])==len(independent["per_cell"])==len(author["structural"])==9,"functional cell length")
    for j,cell in enumerate(CELLS):
        a,b,z=author["cells"][j],independent["per_cell"][j],author["structural"][j]
        require(a["series"]+"/"+a["mode"]==b["series"]+"/"+b["mode"]==z["series"]+"/"+z["mode"]==cell,
                "functional cell id")
        ex=expected[cell];calls=dispatch[cell]
        require([a["direct_ticks"],a["selector_ticks"],b["direct_ticks"],b["selector_ticks"]]==
                [ex["A"][1],ex["C"][1],ex["A"][1],ex["C"][1]] and
                a["selector_rechecks"]==b["rechecks"]==calls["recheck"]["C"] and
                a["selector_full"]==b["evaluate"]==calls["evaluate"]["C"],"functional cell cost")
        v=b["actual_first_visits"];old_pred=(8+2*len(v))*7;new_pred=56+2*sum(v)
        require((b["old_predicates"],b["new_predicates"],b["comparisons_each"])==
                (old_pred,new_pred,sum(v)) and
                (z["old"]["shape_field"],z["new"]["shape_field"]+z["new"]["paired_left"]+z["new"]["paired_right"],
                 z["old"]["comparison"],z["new"]["comparison"])==
                (old_pred,new_pred,sum(v),sum(v)), "functional structural count")
    return expected,dispatch

def check_plan(p,logical):
    require(p["historical_main"]==r3.FIXED_MAIN and p["source_pins"]==logical["source_sha"]
            and p["source_payload_sha256"]==r4.SOURCE_PACKET_SHA and
            p["published_plan_sha256"]==r3.ARTIFACT_SHA["plan.json"] and
            p["published_plan_canonical_sha256"]==r3.PLAN_CANONICAL_SHA and
            p["historical_two_arm_rows_sha256"]==r3.ROWS_SHA and
            p["expected_selector_rows_sha256"]==ROWS_SHA and
            (p["old_selector_sha256"],p["old_selector_blob"])==OLD[:2] and
            (p["new_selector_sha256"],p["new_selector_blob"])==NEW[:2] and
            (p["selector_test_sha256"],p["selector_test_blob"])==TEST[:2] and
            p["new_candidate_original_note_sha256"]==ORIGINAL_DERIVATIVES["functional-author.md"] and
            p["prior_independent_functional_report_sha256"]==ORIGINAL_DERIVATIVES["functional-independent-report.md"],
            "plan source pins")
    require(all(p[k+"_sha256"]==ARTIFACT_SHA[n] for k,n in
            (("worker","worker.py"),("parent","orchestrator.py"),("analysis","analysis.py"))),"plan harness pins")
    require(tuple(p["cells"])==CELLS and tuple(p["order_permutations"])==r5.ORDER_PERMUTATIONS
            and p["schedule"]==r5.regenerated_schedule() and p["order_seed"]==p["bootstrap_seed"]==20261227
            and tuple(p["raw_columns"])==r4.COLUMNS,"plan schedule/columns")
    keys=("cap","triplets_per_cell","warmup_streams","timed_streams","requests_per_stream","budget_seconds",
          "max_child_seconds","planned_triplets","planned_benchmark_children","planned_timed_requests",
          "planned_timed_per_arm","planned_timed_decided_per_arm","planned_timed_unknown_per_arm",
          "planned_cold_requests","planned_warmup_requests","planned_noop_consumptions")
    require(tuple(p[k] for k in keys)==(4096,12,8,32,8,120,20,108,324,82944,27648,25344,2304,2592,20736,82944)
            and p["improvement_anchor_cell"]==CELLS[0] and p["early_exit_anchor_cell"]==CELLS[5] and
            "C/A AND" in p["finite_screen"] and "C/B" in p["finite_screen"] and
            "no same-condition repeat" in p["finite_screen"],"plan budget/gates")

def check_raw(raw,expected,dispatch):
    require(raw["planned_triplets"]==len(raw["raw"])==108 and raw["stop"] is None and
            raw["environment"]==r4.ENV and 0<raw["elapsed_ns"]<=120_000_000_000,"raw denominator/environment")
    pf=raw["preflight"]
    require((pf["verified"],pf["decided"],pf["unknown"])==(72,66,6) and
            pf["old_selector_rows_sha256"]==pf["new_selector_rows_sha256"]==ROWS_SHA and
            pf["expected"]==expected and pf["dispatch"]==dispatch and
            pf["all_counts"]==dict(A=72,B=72,C=72) and pf["total_ticks"]==dict(A=22371,B=15806,C=15806),
            "raw preflight")
    counts={a:dict(child_count=0,timed_requests=0,decided=0,unknown=0) for a in "ABC"};parents=0
    for item,row in zip(r5.regenerated_schedule(),raw["raw"]):
        require(all(row[k]==v for k,v in item.items()) and row["status"]=="COMPLETE","triplet order/status")
        for arm in "ABC":
            v=row[arm]
            require(type(v) is list and len(v)==len(r4.COLUMNS) and all(type(x) is int and x>0 for x in v),
                    "raw telemetry")
            require(v[14:17]==expected[row["cell"]][arm] and v[11]>=v[10] and
                    sum(v[j] for j in (0,2,4,6,8,12))<=v[17]<=20_000_000_000,"raw stream/phase")
            parents+=v[17];c=counts[arm];c["child_count"]+=1;c["timed_requests"]+=256
            c["decided"]+=v[16]*32;c["unknown"]+=(8-v[16])*32
    require(all(c==dict(child_count=108,timed_requests=27648,decided=25344,unknown=2304)
                for c in counts.values()),"all arm denominators")
    pre=raw["preflight_parent_wall_ns"];elapsed=raw["elapsed_ns"]
    require(type(pre) is int and 0<pre<=20_000_000_000 and parents+pre<=elapsed,"parent budget accounting")
    return counts,parents,elapsed-parents-pre

def recompute(raw,summary,independent):
    require(len(summary["cells"])==len(independent)==9,"summary cells")
    results=[];matched=0
    for j,cell in enumerate(CELLS):
        entries=[x for x in raw["raw"] if x["cell"]==cell and x["status"]=="COMPLETE"]
        orders=dict(Counter(x["order"] for x in entries))
        require(len(entries)==12 and orders==dict.fromkeys(r5.ORDER_PERMUTATIONS,2),"cell denominator")
        rng=random.Random(20261227+j);draws=[[rng.randrange(12) for _ in range(12)] for _ in range(10000)]
        metrics={}
        for name,i in METRICS.items():
            vals={k:[x[k][i] for x in entries] for k in "ABC"}
            def describe(v):
                return dict(total=sum(v),median=st.median(v),min=min(v),max=max(v),p95_block_nearest_rank=max(v))
            z={k:describe(vals[k]) for k in "ABC"}
            for a,b in ("BA","CA","CB"):
                ratios=[x/y for x,y in zip(vals[a],vals[b])]
                desc=describe(ratios)
                q=st.quantiles([st.median([ratios[k] for k in draw]) for draw in draws],n=40,method="inclusive")
                desc.update(count_lt_one=sum(v<1 for v in ratios),count_gt_one=sum(v>1 for v in ratios),
                            CI95_desc_bootstrap_median=[q[0],q[-1]])
                z[a+"_over_"+b]=desc
            metrics[name]=z
        gates={ratio:{name:metrics[name][ratio]["CI95_desc_bootstrap_median"][1]<=1 for name in CELL_FIELDS}
               for ratio in ("C_over_A","C_over_B")}
        rss={ratio:{name:metrics[name][ratio]["max"]<=1 for name in ("RSS_warm","RSS_final")}
             for ratio in gates}
        screen={k:all(gates[k].values()) and all(rss[k].values()) for k in gates}
        own=dict(cell=cell,completed_triplets=12,planned_triplets=12,orders=orders,metrics=metrics,
                 finite_C_over_A_nonregression_screen=screen["C_over_A"],
                 finite_C_over_B_nonregression_screen=screen["C_over_B"])
        ind=independent[j]
        require(ind["cell"]==cell and ind["matched_scalars"]==630 and ind["metric_gates"]==gates and
                ind["all_pair_rss_gate"]==rss and ind["finite_screens"]==screen,"independent gates")
        r4.compare_dict(own,summary["cells"][j]);matched+=r4.compare_dict(metrics,ind["metrics"])
        results.append(own)
    ca=[x["cell"] for x in results if x["finite_C_over_A_nonregression_screen"]]
    cb=[x["cell"] for x in results if x["finite_C_over_B_nonregression_screen"]]
    anchor=results[0]["metrics"]["wall"]["C_over_A"]["CI95_desc_bootstrap_median"][1]<.95
    early=results[5]["metrics"]["wall"]["C_over_B"]["CI95_desc_bootstrap_median"][1]<1.0
    require(matched==5670 and ca==[CELLS[2]] and cb==[] and anchor is True and early is False and
            summary["screen"]=="NO_GO_HOLD" and summary["A_whole_anchor_improved"] is True and
            summary["B_alternation_suspended_new_vs_old_improved"] is False,"aggregate stop screen")
    return results,matched,ca,cb,anchor,early

def check_audit(data,blobs,counts,parents,residual,raw):
    a=data["independent-audit.json"];g=a["global"]
    require(a["all_numeric_scalars"]==5670 and a["per_cell_pass_CA"]==[CELLS[2]] and
            a["per_cell_pass_CB"]==[] and a["default"]=="LSA-0 unchanged" and
            a["screen"]=="NO_GO_HOLD" and a["retest"]=="PROHIBITED_NOT_RUN","independent decision")
    require(g["denominator"]==counts and g["parents"]==parents and g["residual"]==residual and
            g["elapsed"]==raw["elapsed_ns"] and g["preflight"]==raw["preflight_parent_wall_ns"] and
            g["timed"]==82944 and g["benchmark_children"]==324 and g["triplets"]==108,"independent denominators")
    require([x["file"] for x in a["chunks"]]==[f"independent-cell-{i}.json" for i in range(1,10)],"independent chunks")
    for p in a["chunks"]:
        require(len(blobs[p["file"]])==p["bytes"] and sha(blobs[p["file"]])==p["sha256"] and
                p["identical"] is True,"independent chunk hash")
    require(a["original_hashes"]["raw"]==RAW_SHA and
            a["part_source_hashes"]["summary"]["digest"]==SUMMARY_SHA,"independent origin")

def check_index(index):
    r5.check_index(index)
    rows=index["records"]
    expected=dict(id=CANDIDATE,kind="candidate",status="PROPOSED",parent="LSA-0",
                  base_sha=r3.FIXED_MAIN,implementation_sha=None,path="candidates/"+CANDIDATE+".md",promotion=None)
    require(len(rows)>=7 and rows[6]==expected and sum(r["id"]==CANDIDATE for r in rows)==1 and
            index["current"]!=CANDIDATE,"r6 append-only proposal")
    # Future separate genuine architecture promotion is not precluded.

def comparison_markdown(cells):
    rows=["| cell | wall C/A [95%] | wall C/B [95%] | max RSS C/A | max RSS C/B | screen C/A / C/B |",
          "|---|---|---|---|---|---|"]
    def fmt(r):
        lo,hi=r["CI95_desc_bootstrap_median"]
        return f'{r["median"]:.3f} [{lo:.3f}, {hi:.3f}]'
    for x in cells:
        m=x["metrics"];a="PASS" if x["finite_C_over_A_nonregression_screen"] else "HOLD"
        b="PASS" if x["finite_C_over_B_nonregression_screen"] else "HOLD"
        rows.append(f'| {x["cell"]} | {fmt(m["wall"]["C_over_A"])} | {fmt(m["wall"]["C_over_B"])} | '
                    f'{m["RSS_warm"]["C_over_A"]["max"]:.6f} | {m["RSS_warm"]["C_over_B"]["max"]:.6f} | {a} / {b} |')
    return "\n".join(rows)

def audit(root=ROOT):
    blobs=read_artifacts(root);data=load_artifacts(blobs)
    logical,record,independent=r3.load_artifact_bytes(r3.read_artifacts(root))
    r3.validate_record(logical,record,independent)
    prior=(root/r5.EVIDENCE/"functional-author.md").read_bytes()
    # Check prior frozen physical evidence bytes; existing r5 audit remains separate.
    for n in ("physical-plan.json","raw.json","summary-manifest.json",*[f"summary-part-{i}.txt" for i in range(1,5)]):
        require(sha((root/r5.EVIDENCE/n).read_bytes())==r5.ARTIFACT_SHA[n],"prior r5 artifact")
    for n in ("initial-raw.json","repeat-raw.json"):
        require(sha((root/r4.EVIDENCE/n).read_bytes())==r4.ARTIFACT_SHA[n],"prior r4 raw")
    expected,dispatch=check_functional(blobs,data,logical,record,prior)
    check_plan(data["physical-plan.json"],logical)
    raw=data["raw.json"];counts,parents,residual=check_raw(raw,expected,dispatch)
    cells,matched,ca,cb,anchor,early=recompute(raw,data["summary"],[data[f"independent-cell-{i}.json"] for i in range(1,10)])
    check_audit(data,blobs,counts,parents,residual,raw)
    table=comparison_markdown(cells)
    check_index(json.loads((root/"research/architecture_versions/index.json").read_bytes()))
    r4.check_table((root/"research/architecture_versions/candidates"/(CANDIDATE+".md")).read_text(encoding="utf8"),table)
    return dict(functional_rows=72,physical_triplets=108,timed_requests=82944,matched_numeric_scalars=matched,
                passing_CA=ca,passing_CB=cb,A_whole_anchor=anchor,B_suspended_anchor=early,
                disposition="NO_GO_HOLD",retest="PROHIBITED_NOT_RUN",promotion=None,comparison=table,
                scope="frozen archive; no timing/replay/adoption")

if __name__=="__main__":
    print(json.dumps(audit(),indent=2))
