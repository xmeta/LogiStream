"""Audit frozen r5 evidence, with no physical timing, source replay, or network.

Historical selector/test bytes are restored from the immutable author diff,
not pinned to future working-tree implementations. New live files are ordinary
opt-in development modules and may evolve without invalidating this record.
"""
import hashlib
import json
import math
from pathlib import Path
import random
import statistics as st
from collections import Counter

from reproduction import cellxgene_recheck_cost_history as r3
from reproduction import cellxgene_recheck_physical_history as r4

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path("research/architecture_versions/evidence/LSA-0-candidate-001-r5")
CANDIDATE = "LSA-0-candidate-001-r5"
FIXED_MAIN = r3.FIXED_MAIN
SELECTOR_ROWS_SHA = "30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930"
FULL_ROWS_RECORDED_SHA = "647737f19a3f1bad5377be64b78ca14e27cb2f4aad060461ba2bd3d1684f419f"
SOURCE_PINS = {
    "reproduction/cellxgene_recheck_selector_dev.py": (
        "963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165",
        "3cf4aec557ccef44792a4fce63c4dfe983bcc872", 5636),
    "tests/test_cellxgene_recheck_selector_dev.py": (
        "81d750136b1ec4d6bee0ac85443ab44d376e394ee074959dcf763b67955e1847",
        "fa8cc2a4fcd6e6c38bafd9e4229a9a6efce8525e", 20623),
}
ARTIFACT_SHA = {
    "functional-author.md": "2d325eca27679d9a31457d0bafe157c0380d1a00037195574acb066c86311acd",
    "physical-plan.json": "1678436a0f08fbd3010709b1e21391d658dd033753970eabd97ed2c47a272052",
    "worker.py": "27d0ce198f77507489f5ce71be5f74cf17df70a38f9d7440bc9c337b350eac6f",
    "orchestrator.py": "183c5e0363087c4198d8721c22d4b8c3f83b261ec54d28e9f37cde82fb8af1ec",
    "analysis.py": "023e17eadde892e95dec96553582002cbf7a238a815c47f48fd704e737703705",
    "raw.json": "3b8710c0a14b6d4b7537d3e9965500c3f0ef632a9aeac44bb63c68bf759815f4",
    "physical-report.md": "6cc7997d48095a06c93480ea0d057bbdc88751c077c32ad9f37d204faf0ac472",
    "summary-part-1.txt": "93e94397ad70e75492963124fc5ddc385d8bea0a724f4125161ebf05cf42ea09",
    "summary-part-2.txt": "119046efc626db4091e00af9fc2aa7f36c645ce8c8f7119850960aad04399c08",
    "summary-part-3.txt": "4dc44dcc52074085c3e2b6bfbe7ab07ea2355e7d5834bfbb73ff4722019a7e78",
    "summary-part-4.txt": "a7ba23ac12b93f145022648321cfe0aee21b7c66497b7310a124a0493b952a52",
    "summary-manifest.json": "d07c582437ef54f1e685fe4dce791776c848f65dc446d7eb61d08df7db7e5960",
    "profile-plan.md": "88a823cfdf942b7c43c4fd4fdef58eb11ab90985b537740cdbf27b1bd01efe33",
    "profile-result.md": "b4f9a84ec4fb784a287fa21c6dfd89b3a28aeb87d3e25e9ac36d307837fb0e47",
    "functional-independent-report.md": "a9e9908a7e33643be219e2f6e29f5eb9e8206f8f82245cdbc7e7717ce5d380ab",
    "functional-independent-verify.py": "606f9433dc2655a256f74f068ec92955fc6ddfb3101cfe36257fda48a9273ea5",
    "functional-independent-result.json": "0e4d0c102e818b93557e1ac41e1a1cc8cf5df75f9d956058a81ea8563cb12733",
    "functional-input-validation.json": "67971fdd86f4952efdb744393858f70b33fc057161c68bd8a80f11a30c7739ff",
    "physical-independent-report.md": "3e32a063d6aa1ddbea4075a2d4665c9e5e975c787463abf760fbd34fa0a8a09e",
    "physical-independent-audit.json": "f0133b9d8e5d54ccc5082ae50716e12e1bdaa0c9cf30eb3ffdd4e1c03a3df9f3",
    "independent-recalculate-cell.py": "5231725f6a04b10621b6db113ac83842b39ac7afa6fcb391fe020d13cceb335e",
    "independent-summary-cells-1.json": "b325f59e10e2665ab88e3ced351492c0e90659adc425564e9e14c54a0a102b18",
    "independent-summary-cells-2.json": "ed91ff9149218b7eae45b74659e94af5e120814193b69ef0328107060ef4add7",
    "independent-summary-cells-3.json": "ee806eccd729c01b9b22123e70f1b0cd4a267ec7948a65fd5735b4377cbf3f5e",
    "provenance.json": "801198ac81fc1db8760e424630688e16b1a45e8f108e4151ffec04e5831ae736",
    "profile-stdout.txt": "df8d2097ddef58af797252251296d67eb44b8c4efe1223d47ee63daa905958c4",
}
SOURCE_PACKET_SHA = r4.SOURCE_PACKET_SHA
SUMMARY_SHA = "86fd39fd2eb29202ab77e9d1d69d215c1973c9182e00bd003a40c8d58a317dbe"
PROFILE_RUNNER_SHA = "1d299eb22a401fb3c919fa2c355ae0cd75b1770d2767498285f8d7401795db67"
PROFILE_PAYLOAD_SHA = "705917e78989f4f49c440fd349f7c000be657277a6ce24b646e2f1a004a01527"
ORDER_PERMUTATIONS = ("ABC", "ACB", "BAC", "BCA", "CAB", "CBA")
CELLS = r4.CELLS
METRICS = r4.METRICS
COLUMNS = r4.COLUMNS
CRC = r4.CRC
EXTRA = dict(foreign_field=51, foreign_outer=6, different_field=21, outscope=15,
             invalid_cap=12, fresh_and_ingress=3, initial_boundary=9,
             recheck_boundary=9, corrupt_fallback_boundary=48, unknown_reset=3,
             invalid_retained_key=9, key_snapshot=3, broader_profile_repeated_pairs=216)
TOTAL = dict(direct_ticks=22371, old_ticks=15806, selector_ticks=15806,
             selector_rechecks=24, selector_full=48, decided=66, unknown=6,
             old_recheck=57, old_fallback=33, avoided_zero_tick_recheck=33)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_artifact_bytes(root=ROOT):
    return {name: (root / EVIDENCE / name).read_bytes() for name in ARTIFACT_SHA}


def load_artifacts(blobs):
    require(type(blobs) is dict and set(blobs) == set(ARTIFACT_SHA), "artifact set")
    for name, pin in ARTIFACT_SHA.items():
        require(type(blobs[name]) is bytes and sha(blobs[name]) == pin, name + " digest")
    data = {name: json.loads(raw) for name, raw in blobs.items() if name.endswith(".json")}
    manifest = data["summary-manifest.json"]
    require([x["file"] for x in manifest["parts"]] ==
            [f"summary-part-{i}.txt" for i in range(1, 5)], "summary parts/order")
    for part in manifest["parts"]:
        raw = blobs[part["file"]]
        require(len(raw) == part["bytes"] and sha(raw) == part["sha"], "summary part digest")
    summary = b"".join(blobs[x["file"]] for x in manifest["parts"])
    require(len(summary) == manifest["summary_bytes"] == 149368 and
            sha(summary) == manifest["summary_sha256"] == SUMMARY_SHA, "summary digest")
    data["summary"] = json.loads(summary)
    return data


def fence(doc, kind):
    return [t.split(b"\n```", 1)[0] for t in doc.split(b"```" + kind + b"\n")[1:]]


def historical_sources(author):
    # Genuine fixed two-added-file diff, only hunk additions, no live code access.
    diffs = fence(author, b"diff")
    require(len(diffs) == 1, "historical diff")
    restored = {}
    for section in diffs[0].split(b"diff --git ")[1:]:
        lines = section.splitlines()
        pathlines = [x[6:] for x in lines if x.startswith(b"+++ b/")]
        require(len(pathlines) == 1, "diff path")
        path = pathlines[0].decode("ascii")
        require(path in SOURCE_PINS and path not in restored, "diff path set")
        at = [i for i, x in enumerate(lines) if x.startswith(b"@@ ")]
        require(len(at) == 1 and all(x.startswith(b"+") for x in lines[at[0]+1:]),
                "new-file diff hunk")
        raw = b"\n".join(x[1:] for x in lines[at[0]+1:]) + b"\n"
        pin, blob, size = SOURCE_PINS[path]
        require(sha(raw) == pin and r3.content_blob(raw) == blob and len(raw) == size,
                "historical source pin")
        restored[path] = raw
    require(set(restored) == set(SOURCE_PINS), "historical diff paths")
    return restored


def recorded_selector_rows(logical, record):
    require(len(record["rows"]) == 72 and sha(r3.canonical(record["rows"])) == r3.ROWS_SHA,
            "r3 rows")
    rows = []
    expected = {}
    dispatch = {}
    for cell in CELLS:
        series, mode = cell.split("/")
        rr = [r for r in record["rows"] if (r["series"], r["mode"]) == (series, mode)]
        require(len(rr) == 8 and [r["case"] for r in rr] == logical["sequences"][series]
                and [r["position"] for r in rr] == list(range(1, 9)), "series rows")
        routes = Counter()
        for r in rr:
            name, previous = r["case"], r["previous_valid_case"]
            route = ("INITIAL" if previous is None else
                     "RECHECKED" if logical["cases"][name]["input"] ==
                      logical["cases"][previous]["input"] else "UNMATCHED")
            a = r["baseline"]
            require(r["exact_outcome"] and 0<=a["used"]<=4096 and
                    0<=r["trial_total_used"]<=4096, "row cap/quality")
            routes[route] += 1
            rows.append([series, mode, r["position"], name, a["status"], a["reason"],
                         a["binding_sha256"], a["used"], r["trial_total_used"],
                         r["trial_total_used"], route])
        decided = sum(r["expected"] != "UNKNOWN" for r in rr)
        crc = CRC[CELLS.index(cell)//3]
        baseline = sum(r["baseline"]["used"] for r in rr)
        trial = sum(r["trial_total_used"] for r in rr)
        expected[cell] = {"A": [crc, baseline, decided], "B": [crc, trial, decided],
                          "C": [crc, trial, decided]}
        dispatch[cell] = {
            "recheck": {"A": 0, "B": sum(r["recheck"] is not None for r in rr),
                        "C": routes["RECHECKED"]},
            "evaluate": {"A": 8, "B": sum(r["initial"] is not None or r["fallback"] is not None
                                         for r in rr),
                         "C": routes["INITIAL"] + routes["UNMATCHED"]},
            "selector_routes": dict(routes)}
    require(sha(json.dumps(rows, separators=(",", ":")).encode()) == SELECTOR_ROWS_SHA,
            "selector row summary digest")
    return rows, expected, dispatch


def check_functional(blobs, data, logical, record):
    historical_sources(blobs["functional-author.md"])
    author = json.loads(fence(blobs["functional-author.md"], b"json")[0])
    independent = data["functional-independent-result.json"]
    require((author["tests_run"], author["failures"], author["errors"], author["skipped"]) ==
            (6, 0, 0, 0) and (independent["tests_run"], independent["test_failures"],
            independent["test_errors"], independent["test_skips"]) == (6, 0, 0, 0),
            "recorded actual functional runs")
    require(author["rows_sha256"] == independent["rows_sha256"] == SELECTOR_ROWS_SHA
            and independent["full_rows_sha256"] == FULL_ROWS_RECORDED_SHA
            and independent["labels"] == {"ALLOW":54, "DENY":12, "UNKNOWN":6}
            and independent["total"] == TOTAL and independent["extra_checks"] == EXTRA,
            "independent recorded scope")
    require({x["path"]: (x["sha256"], x["blob"], x["bytes"]) for x in author["draft"]}
            == SOURCE_PINS and independent["draft_pins"] ==
            {path: list(pin[:2]) for path,pin in SOURCE_PINS.items()}, "author/independent source pins")
    source_pins = logical["source_sha"]
    require({x["path"]:{k:x[k] for k in ("blob","sha256")} for x in author["source_checks"]}
            == source_pins, "author source pins")
    inp = data["functional-input-validation.json"]["source_path_ref_checks"]
    refs = (FIXED_MAIN, "c2e66e2c528a73f243c54d7cd88c32712cffe788",
            "0c9cd285219b9018a819854363c31a5c626fd6e4")
    require({(x["path"],x["ref"]) for x in inp} ==
            {(p,r) for p in source_pins for r in refs} and len(inp)==18 and
            all(x["blob_match"] is x["byte_match"] is True and x["isError"] is False and
                x["sha"]==source_pins[x["path"]]["blob"] for x in inp), "18 source record matches")
    rows, expected, dispatch = recorded_selector_rows(logical, record)
    require(independent["canonical_digest_rows"] == rows, "independent actual summary rows")
    require(len(author["summary"])==len(independent["per_cell"])==9, "per-cell records")
    for a,b,cell in zip(author["summary"],independent["per_cell"],CELLS):
        require(a["series"]+"/"+a["mode"]==b["series"]+"/"+b["mode"]==cell,
                "functional cell")
        ex=expected[cell]; calls=dispatch[cell]
        require((a["direct_ticks"],a["unconditional_ticks"],a["selector_ticks"])==
                (ex["A"][1],ex["B"][1],ex["C"][1]) and
                (b["direct_ticks"],b["old_ticks"],b["selector_ticks"])==
                (ex["A"][1],ex["B"][1],ex["C"][1]) and
                a["selector_rechecks"]==b["selector_rechecks"]==calls["recheck"]["C"] and
                a["selector_full"]==b["selector_full"]==calls["evaluate"]["C"] and
                a["unconditional_rechecks"]==b["old_recheck"]==calls["recheck"]["B"] and
                a["decided"]==b["decided"]==ex["A"][2] and
                a["unknown"]==b["unknown"]==8-ex["A"][2], "functional cell results")
    # full_rows_sha256 is an attested digest for detailed evidence columns, not re-created
    # from missing data. canonical_digest_rows is present and checked completely.
    return expected, dispatch


def regenerated_schedule():
    orders = []
    for j in range(9):
        arr = list(ORDER_PERMUTATIONS)*2
        state = 20261227+j
        for i in range(11,0,-1):
            state=(1664525*state+1013904223) & 0xffffffff
            k=state%(i+1)
            arr[i],arr[k]=arr[k],arr[i]
        orders.append(arr)
    return [dict(round=i+1,cell=c,order=orders[j][i])
            for i in range(12) for j,c in enumerate(CELLS)]


def check_plan(p, logical):
    require(p["historical_main"]==FIXED_MAIN and p["source_pins"]==logical["source_sha"]
            and p["source_payload_sha256"]==SOURCE_PACKET_SHA
            and p["published_plan_sha256"]==r3.ARTIFACT_SHA["plan.json"]
            and p["published_plan_canonical_sha256"]==r3.PLAN_CANONICAL_SHA
            and p["expected_rows_sha256"]==r3.ROWS_SHA
            and p["expected_selector_rows_sha256"]==SELECTOR_ROWS_SHA
            and p["selector_sha256"]==SOURCE_PINS["reproduction/cellxgene_recheck_selector_dev.py"][0]
            and p["selector_blob"]==SOURCE_PINS["reproduction/cellxgene_recheck_selector_dev.py"][1]
            and p["selector_test_sha256"]==SOURCE_PINS["tests/test_cellxgene_recheck_selector_dev.py"][0],
            "fixed historical input pins")
    require(all(p[k+"_sha256"]==ARTIFACT_SHA[n] for k,n in
                (("worker","worker.py"),("parent","orchestrator.py"),("analysis","analysis.py"))),
            "harness pins")
    require(tuple(p["cells"])==CELLS and tuple(p["order_permutations"])==ORDER_PERMUTATIONS
            and p["schedule"]==regenerated_schedule() and p["order_seed"]==p["bootstrap_seed"]==20261227
            and tuple(p["raw_columns"])==COLUMNS, "frozen schedule")
    require(tuple(p[k] for k in ("cap","triplets_per_cell","warmup_streams","timed_streams",
              "requests_per_stream","budget_seconds","max_child_seconds","planned_triplets",
              "planned_benchmark_children","planned_timed_requests"))==
            (4096,12,8,32,8,120,20,108,324,82944)
            and p["improvement_anchor_cell"]==CELLS[0], "fixed budget/denominator")


def check_raw(raw, expected, dispatch):
    require(raw["planned_triplets"]==len(raw["raw"])==108 and raw["stop"] is None and
            raw["environment"]==r4.ENV and 0<raw["elapsed_ns"]<=120_000_000_000,
            "complete raw denominator/environment")
    pf=raw["preflight"]
    require((pf["verified"],pf["decided"],pf["unknown"])==(72,66,6)
            and pf["canonical_rows_sha256"]==r3.ROWS_SHA
            and pf["selector_rows_sha256"]==SELECTOR_ROWS_SHA and pf["expected"]==expected
            and pf["dispatch"]==dispatch and pf["all_counts"]==dict(A=72,B=72,C=72)
            and pf["total_ticks"]==dict(A=22371,B=15806,C=15806), "preflight")
    counts={a:dict(child_count=0,timed_requests=0,decided=0,unknown=0) for a in "ABC"}
    parents=0
    for item,row in zip(regenerated_schedule(),raw["raw"]):
        require({k:row[k] for k in item}==item and row["status"]=="COMPLETE",
                "triplet order/status")
        for arm in "ABC":
            v=row[arm]
            require(type(v) is list and len(v)==len(COLUMNS) and
                    all(type(x) is int and x>0 for x in v), "raw telemetry")
            require(v[14:17]==expected[row["cell"]][arm] and v[11]>=v[10] and
                    sum(v[j] for j in (0,2,4,6,8,12))<=v[17]<=20_000_000_000,
                    "raw stream/cap/phase checks")
            parents+=v[17]
            c=counts[arm];c["child_count"]+=1;c["timed_requests"]+=256
            c["decided"]+=v[16]*32;c["unknown"]+=(8-v[16])*32
    require(all(c==dict(child_count=108,timed_requests=27648,decided=25344,unknown=2304)
                for c in counts.values()), "all arm denominators")
    pre=raw["preflight_parent_wall_ns"];elapsed=raw["elapsed_ns"]
    require(type(pre) is int and 0<pre<=20_000_000_000 and parents+pre<=elapsed,
            "parent budget accounting")
    return counts, parents, elapsed-parents-pre


def recompute(raw, summary, independent):
    # Deterministic static reaggregation: no timers, solver, stored runner or subprocess.
    require(len(summary["cells"])==len(independent)==9,"aggregate cells")
    matched=0
    screens=[]
    cells=[]
    for j,cell in enumerate(CELLS):
        rows=[x for x in raw["raw"] if x["cell"]==cell]
        orders=dict(Counter(x["order"] for x in rows))
        require(len(rows)==12 and orders==dict.fromkeys(ORDER_PERMUTATIONS,2),"cell denominator")
        rng=random.Random(20261227+j)
        draws=[tuple(rng.randrange(12) for _ in range(12)) for _ in range(10000)]
        metrics={}
        for name,idx in METRICS.items():
            vals={a:[x[a][idx] for x in rows] for a in "ABC"}
            stats={}
            def describe(v):
                return dict(total=sum(v),median=st.median(v),min=min(v),max=max(v),
                            p95_block_nearest_rank=max(v))
            for a,v in vals.items():
                stats[a]=describe(v)
            for n,d in (("B","A"),("C","A"),("C","B")):
                ratios=[u/v for u,v in zip(vals[n],vals[d])]
                z=describe(ratios)
                q=st.quantiles([st.median([ratios[k] for k in pick]) for pick in draws],
                               n=40,method="inclusive")
                z.update(count_lt_one=sum(x<1 for x in ratios),
                         count_gt_one=sum(x>1 for x in ratios),
                         CI95_desc_bootstrap_median=[q[0],q[-1]])
                stats[n+"_over_"+d]=z
            metrics[name]=stats
        g={k:metrics[k]["C_over_A"]["CI95_desc_bootstrap_median"][1]<=1 for k in
           ("wall","cpu","RSS_warm","RSS_final")}
        rss={k:metrics[k]["C_over_A"]["max"]<=1 for k in ("RSS_warm","RSS_final")}
        screen=all(g.values()) and all(rss.values())
        own=dict(cell=cell,completed_triplets=12,planned_triplets=12,orders=orders,metrics=metrics,
                 finite_C_over_A_nonregression_screen=screen)
        require(summary["cells"][j]["cell"]==independent[j]["cell"]==cell and
                independent[j]["matched_scalars"]==630 and independent[j]["metric_gates"]==g
                and independent[j]["all_pair_rss_gate"]==rss and
                independent[j]["finite_screen"]==screen, "independent cell counter/gates")
        r4.compare_dict(own, summary["cells"][j])
        matched+=r4.compare_dict(metrics, independent[j]["metrics"])
        if screen:screens.append(cell)
        cells.append(own)
    anchor=cells[0]["metrics"]["wall"]["C_over_A"]["CI95_desc_bootstrap_median"][1]<.95
    require(matched==5670 and screens==[CELLS[1]] and anchor is True,
            "recomputed finite screen")
    require(summary["screen"]=="NO_GO_HOLD" and summary["anchor_improved"] is True,
            "aggregate disposition")
    return cells,matched,screens,anchor


def check_independent_audit(data,counts,parents,residual,blobs):
    audit=data["physical-independent-audit.json"]
    g=audit["global"]
    original=audit["original_file_hashes"]
    require({k:original[k] for k in ("plan","worker","parent","analysis","raw","report")}==
            {"plan":ARTIFACT_SHA["physical-plan.json"],"worker":ARTIFACT_SHA["worker.py"],
             "parent":ARTIFACT_SHA["orchestrator.py"],"analysis":ARTIFACT_SHA["analysis.py"],
             "raw":ARTIFACT_SHA["raw.json"],"report":ARTIFACT_SHA["physical-report.md"]}
            and original["selector"]==SOURCE_PINS["reproduction/cellxgene_recheck_selector_dev.py"][0],
            "independent input hashes")
    p=audit["part_and_source_checks"]
    require(p["summary"]==p["summary_expected"]==SUMMARY_SHA and
            p["raw_js_crosscheck"]==ARTIFACT_SHA["raw.json"] and
            p["source_packet"]==SOURCE_PACKET_SHA and p["published_plan"]==r3.ARTIFACT_SHA["plan.json"]
            and all(x["part"]==j and x["expected"]==x["actual"]==ARTIFACT_SHA[f"summary-part-{j}.txt"]
                    for j,x in enumerate(p["summary_parts"],1)) and len(p["summary_parts"])==4 and
            len(p["raw_parts"])==2 and
            all(x["part"]==j and x["expected"]==x["actual"]==sha(raw) for j,(x,raw)
                in enumerate(zip(p["raw_parts"],(blobs["raw.json"][:30000],blobs["raw.json"][30000:])),1)),
            "independent concatenation checks")
    require(audit["matched_numeric_scalars"]==5670 and
            audit["individual_full_gate_pass_cells"]==[CELLS[1]]
            and audit["anchor_improved"] is True and audit["overall"]=="NO_GO_HOLD"
            and audit["repeat_physical"]=="NOT_RUN" and
            tuple(g[k] for k in ("raw_triplets","benchmark_children","verify_children",
              "each_order_every_cell","total_timed","cold","warmup","noop_consumptions"))==
            (108,324,1,2,82944,2592,20736,82944)
            and g["expected_counts"]==counts and g["parent_child_sum_ns"]==parents
            and g["parent_residual_ns"]==residual and g["elapsed_ns"]==data["raw.json"]["elapsed_ns"]
            and g["preflight_parent_wall_ns"]==data["raw.json"]["preflight_parent_wall_ns"],
            "independent raw/aggregate scope")
    summary=data["summary"]
    require(summary["arm_denominators"]==counts and summary["completed_triplets"]==
            summary["planned_triplets"]==108 and summary["stop"] is None and
            summary["elapsed_ns"]==g["elapsed_ns"],"original aggregate denominator")


def check_profile(blobs,logical):
    # The one instrumented run is represented by its actual receipt and accounting.
    # No timing or profile execution is required for this audit.
    run=fence(blobs["profile-plan.md"],b"python")
    require(len(run)==1 and sha(run[0]+b"\n")==PROFILE_RUNNER_SHA, "profile runner pin")
    receipts=fence(blobs["profile-result.md"],b"json")
    require(len(receipts)==2,"profile receipts")
    d,calc=map(json.loads,receipts)
    stdout=blobs["profile-stdout.txt"].splitlines()
    require(len(stdout)==2 and stdout[0]==b"PREEXEC_HASHES_VERIFIED" and
            json.loads(stdout[1])==d, "profile original stdout receipt")
    require((d["warmup_series_per_case_arm"],d["measured_series_per_case_arm"],
             d["queries_per_series"],d["cap"],d["mode"],d["scope_checks"])==
            (8,128,8,4096,"suspended",2),"profile conditions")
    require(d["draft"]["sha256"]==SOURCE_PINS["reproduction/cellxgene_recheck_selector_dev.py"][0]
            and d["draft"]["blob"]==SOURCE_PINS["reproduction/cellxgene_recheck_selector_dev.py"][1]
            and {x["path"]:{k:x[k] for k in ("blob","sha256")} for x in d["source_checks"]}
            ==logical["source_sha"] and d["qualities"]=="complete exact A/B quality and binding+manual proof/cut matched",
            "profile source/quality pins")
    b=d["reports"]["B_version_context_alternation"];a=d["reports"]["A_same_valid"]
    require(tuple(b["order"])==("direct","selector") and tuple(a["order"])==("selector","direct"),
            "profile fixed order")
    for series,which in ((a,"A"),(b,"B")):
        c=series["comparison"]
        require((c["requests"],c["decided"],c["unknown"])==(1024,1024,0),"profile quality denominator")
        nf=128 if which=="A" else 1024
        nr=896 if which=="A" else 0
        require((c["direct_ticks"],c["selector_ticks"],c["selector_full"],c["selector_rechecks"])==
                ((201728,49408,nf,nr) if which=="A" else (214400,214400,nf,nr)),
                "profile logical costs")
        fn=series["profiles"]["selector"]["functions"]
        require({k:fn[k]["calls"] for k in
                ("native.evaluate","native.recheck","_exact_key","_key_shape","_same_key",
                 "Selection.__init__","RecheckSelector.__init__","RecheckSelector.step")}==
                {"native.evaluate":nf,"native.recheck":nr,"_exact_key":1024,
                 "_key_shape":2816,"_same_key":896,"Selection.__init__":1024,
                 "RecheckSelector.__init__":128,"RecheckSelector.step":1024},"profile call counts")
        df=series["profiles"]["direct"]["functions"]
        require(df["native.evaluate"]["calls"]==1024 and df["native.recheck"]["calls"]==0,
                "profile direct calls")
    def ms(x,arm,name):return x["profiles"][arm]["functions"][name]["cumulative_seconds"]*1000
    bd,bs=ms(b,"direct","runner"),ms(b,"selector","runner")
    be=ms(b,"selector","native.evaluate")-ms(b,"direct","native.evaluate")
    actual={"B":{"directRunnerMS":bd,"selectorRunnerMS":bs,
                 "profiledElapsedDeltaMS":(b["profiles"]["selector"]["profiled_elapsed_ns"]-
                                          b["profiles"]["direct"]["profiled_elapsed_ns"])/1e6,
                 "runnerDeltaMS":bs-bd,"nativeEvalDeltaMS":be,
                 "nonNativeRunnerDeltaMS":bs-bd-be,
                 "selectorStepExcludingNativeMS":ms(b,"selector","RecheckSelector.step")-
                                                  ms(b,"selector","native.evaluate"),
                 "functionCallsDelta":b["profiles"]["selector"]["profile_all_calls"]-
                                      b["profiles"]["direct"]["profile_all_calls"]},
            "A":{"directRunnerMS":ms(a,"direct","runner"),"selectorRunnerMS":ms(a,"selector","runner"),
                 "selectorStepExcludingNativeMS":ms(a,"selector","RecheckSelector.step")-
                 ms(a,"selector","native.evaluate")-ms(a,"selector","native.recheck")}}
    r4.compare_dict(actual,calc)
    return actual


def comparison_markdown(cells):
    def fmt(m):
        a,b=m["CI95_desc_bootstrap_median"]
        return f'{m["median"]:.3f} [{a:.3f}, {b:.3f}]'
    lines=["| 系列・mode | C/direct wall | C/direct CPU | C/unconditional wall | C/unconditional CPU |",
           "|---|---:|---:|---:|---:|"]
    for c in cells:
        label=c["cell"][0]+" "+c["cell"].split("/")[1]
        vals=[fmt(c["metrics"][m][ratio]) for ratio in ("C_over_A","C_over_B")
              for m in ("wall","cpu")]
        lines.append("| "+" | ".join([label]+vals)+" |")
    return "\n".join(lines)


def check_index(index):
    r4.check_index(index)
    rows=index["records"]
    expected=dict(id=CANDIDATE,kind="candidate",status="PROPOSED",parent="LSA-0",
                  base_sha=FIXED_MAIN,implementation_sha=None,path="candidates/"+CANDIDATE+".md",
                  promotion=None)
    require(len(rows)>=6 and rows[5]==expected and
            sum(r["id"]==CANDIDATE for r in rows)==1 and index["current"]!=CANDIDATE,
            "r5 append-only candidate")


def audit(root=ROOT):
    blobs=read_artifact_bytes(root)
    data=load_artifacts(blobs)
    logical,record,independent=r3.load_artifact_bytes(r3.read_artifacts(root))
    r3.validate_record(logical,record,independent)
    expected,dispatch=check_functional(blobs,data,logical,record)
    check_plan(data["physical-plan.json"],logical)
    counts,parents,residual=check_raw(data["raw.json"],expected,dispatch)
    cells,matched,screens,anchor=recompute(data["raw.json"],data["summary"],
        [c for n in (1,2,3) for c in data[f"independent-summary-cells-{n}.json"]])
    check_independent_audit(data,counts,parents,residual,blobs)
    profile=check_profile(blobs,logical)
    table=comparison_markdown(cells)
    check_index(json.loads((root/"research/architecture_versions/index.json").read_bytes()))
    r4.check_table((root/"research/architecture_versions/candidates"/(CANDIDATE+".md")).read_text(
                   encoding="utf-8"),table)
    return dict(fixed_main=FIXED_MAIN,historical_selector_sha=SOURCE_PINS[
                "reproduction/cellxgene_recheck_selector_dev.py"][0],functional_rows=72,
                physical_triplets=108,timed_requests=82944,matched_numeric_scalars=matched,
                passing_cells=screens,anchor_improved=anchor,disposition="NO_GO_HOLD",
                independent_repeat="NOT_RUN",profile_accounting=profile,comparison=table,
                scope="frozen records only; no timing/replay/CI or adoption")


if __name__=="__main__":
    print(json.dumps(audit(),ensure_ascii=False,indent=2))
