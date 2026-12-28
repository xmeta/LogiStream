"""Static audit of the immutable r4 historical physical records (no timing or replay).

The checked-in Python experiment artifacts are hashed as data, never executed here.
Run independent historical reproduction only by deliberate separate action; see r4.
"""
import hashlib
import json
import math
from pathlib import Path
import random
import statistics as st

from reproduction import cellxgene_recheck_cost_history as r3

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path("research/architecture_versions/evidence/LSA-0-candidate-001-r4")
CANDIDATE = "LSA-0-candidate-001-r4"
FIXED_MAIN = r3.FIXED_MAIN
ROWS_SHA = r3.ROWS_SHA
ARTIFACT_SHA = {
    "physical-plan.json": "5134577132920de531948313ea07367b874a7edd456062ab83208a82ce6d67c8",
    "initial-raw.json": "bd12c6647e5998e99e992946b030b9faa3e246fbd8afec900c3ee9251f243b00",
    "worker.py": "1ac8e9f88bfb941fda19a2487a910123d15bb59c45070afbd49897563e5ed2a8",
    "orchestrator.py": "d63170de0e83eb225478851f2fe2d694dba948e9ff3ac7e5558a0fc22a77301f",
    "initial-analysis.py": "5a9c049814e352012a78c9bce7f07ba489dc8b8f4bd2a9c327598d54f3276ae5",
    "initial-summary-A.json": "07515b68fdd6dcd83506d418c5dac58d0e1032a6f0e8d46e3bcc1f752c8ccbd1",
    "initial-summary-B.json": "45f690ba72d89e82b1ef8332f4df118ed404e477f88cec8faeb9e13336034d4e",
    "initial-summary-C.json": "098199181f83ada3f49538da7bf1d4633cd774272138df3e65a1ee860591aec8",
    "repeat-plan.json": "e13d0b61d8053b6bca4453410fa454fccb45eef40574281e9443ced5efbba163",
    "repeat-raw.json": "27db264b3010068ebef9a4b4676af87e2ed3df042989c6fd5dd6c7db7762d14c",
    "initial-recalculation.json": "e02511c2f9289d4d7355ed140483d37e493f49edbe43e3e52b98b4a5131a5821",
    "repeat-recalculation.json": "6ee30d0404f95dfe2c01f2296aa07ba4f1f3d846e419eede6791b1bba719f250",
    "independent-verify.py": "3003eda61be163520544e5b5b419c987f19e79d9fb520fa7aa1a730322136327",
    "independent-analyze.py": "9c72e05fe098c37f02068139993ac3abb49e107d5d8a3fb65358842bccaed7f2",
    "input-checks.json": "89aff48e1c0012a943df6777887cd934670aed0a8583df16fca00db698ce9a03",
    "repeat-report.md": "930de0db5ffaff9b75e29908537a76ba753556f0bab77feef0c5b9b0bc579cc7",
}
SOURCE_PACKET_SHA = "3e5ae8c26e6545af2ad42c55f708291cb52d69f738c633541ba2546be2199a06"
ORIGINAL_REPORT_SHA = "0c397a241659e7bf7f5cd2e230336f04c7c0203322a7611bd271e7807ae4c6db"
CELLS = tuple(f"{s}/{m}" for s in ("A_same_valid", "B_version_context_alternation",
                                    "C_same_version_mixed")
              for m in ("whole", "cone", "suspended"))
SCHEDULE = [{"round": n, "cell": c, "order": "AB" if n % 2 else "BA"}
            for n in range(1, 13) for c in CELLS]
COLUMNS = ("payload_wall_ns", "payload_cpu_ns", "module_wall_ns", "module_cpu_ns",
           "spec_prep_wall_ns", "spec_prep_cpu_ns", "cold_wall_ns", "cold_cpu_ns",
           "warm_wall_ns", "warm_cpu_ns", "ru_maxrss_after_warm_kib",
           "ru_maxrss_final_kib", "noop_wall_ns", "noop_cpu_ns", "stream_quality_crc32",
           "stream_ticks", "stream_decided", "parent_child_wall_ns")
METRICS = {"wall": 8, "cpu": 9, "RSS_warm": 10, "RSS_final": 11, "cold_wall": 6,
           "cold_cpu": 7, "noop_wall": 12, "noop_cpu": 13, "payload_wall": 0,
           "payload_cpu": 1, "module_wall": 2, "module_cpu": 3, "spec_prep_wall": 4,
           "spec_prep_cpu": 5, "parent_wall": 17}
CRC = (2704500261, 475788243, 1071707077)
ENV = {"python": "3.12.16 (main, Dec  8 2026, 22:30:23) [Clang 23.1.3 ]",
       "system": "Linux", "release": "6.18.64", "machine": "x86_64",
       "rss_unit": "KiB (Linux ru_maxrss)", "perf_resolution_ns": 1,
       "cpu_resolution_ns": 1, "isolated": 1, "no_site": 1}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_artifact_bytes(root=ROOT):
    return {name: (root / EVIDENCE / name).read_bytes() for name in ARTIFACT_SHA}


def load_artifacts(blobs):
    require(type(blobs) is dict and set(blobs) == set(ARTIFACT_SHA), "artifact set")
    for name, pin in ARTIFACT_SHA.items():
        require(type(blobs[name]) is bytes and sha(blobs[name]) == pin, name + " digest")
    return {name: json.loads(raw) for name, raw in blobs.items() if name.endswith(".json")}


def check_plans(a, b, logical):
    require(a["fixed_main"] == b["fixed_commit"] == logical["fixed_main"] == FIXED_MAIN,
            "historical commit")
    require(a["published_plan_sha256"] == r3.ARTIFACT_SHA["plan.json"]
            and a["published_plan_canonical_sha256"] == r3.PLAN_CANONICAL_SHA
            and a["expected_rows_sha256"] == ROWS_SHA
            and a["source_pins"] == logical["source_sha"]
            and a["source_payload_sha256"] == SOURCE_PACKET_SHA
            and a["worker_sha256"] == ARTIFACT_SHA["worker.py"]
            and a["parent_sha256"] == ARTIFACT_SHA["orchestrator.py"], "original plan pins")
    require(b["pins"] == {
        "previous_protocol": ARTIFACT_SHA["physical-plan.json"],
        "unchanged_worker": ARTIFACT_SHA["worker.py"],
        "unchanged_parent": ARTIFACT_SHA["orchestrator.py"],
        "original_raw": ARTIFACT_SHA["initial-raw.json"],
        "original_logical_plan_bytes": r3.ARTIFACT_SHA["plan.json"],
        "original_logical_plan_canonical": r3.PLAN_CANONICAL_SHA,
        "source_packet": SOURCE_PACKET_SHA, "sources": logical["source_sha"],
        "preflight_full_rows": ROWS_SHA}, "repeat input pins")
    require(tuple(a["cells"]) == tuple(b["schedule"]["cells"]) == CELLS and
            a["schedule"] == SCHEDULE and tuple(a["raw_columns"]) == COLUMNS,
            "fixed schedule/columns")
    require(tuple(a[k] for k in ("cap", "pairs_per_cell", "warmup_streams",
            "timed_streams", "requests_per_stream", "budget_seconds", "max_child_seconds"))
            == (4096, 12, 8, 32, 8, 120, 20) and
            tuple(b["schedule"][k] for k in ("warmup_streams_per_child",
            "timed_streams_per_child", "fixed_requests_per_stream", "total_timed_requests"))
            == (8, 32, 8, 55296), "fixed budget/denominator")


def expected_streams(logical, record, checks):
    # Use the existing r3 logical archive audit independently of the physical timing data.
    rows = record["rows"]
    require(len(rows) == 72 and sha(r3.canonical(rows)) == ROWS_SHA, "logical row pin")
    results = {}
    for cell in CELLS:
        series, mode = cell.split("/")
        selected = [r for r in rows if (r["series"], r["mode"]) == (series, mode)]
        require(len(selected) == 8 and [r["position"] for r in selected] == list(range(1, 9))
                and [r["case"] for r in selected] == logical["sequences"][series]
                and all(r["exact_outcome"] and 0 <= r["baseline"]["used"] <= 4096 and
                        0 <= r["trial_total_used"] <= 4096 for r in selected), "logical rows")
        decided = sum(r["expected"] != "UNKNOWN" for r in selected)
        crc = CRC[CELLS.index(cell) // 3]
        results[cell] = {"A": [crc, sum(r["baseline"]["used"] for r in selected), decided],
                         "B": [crc, sum(r["trial_total_used"] for r in selected), decided]}
    grade = checks["before_repeat_separate_grade"]
    require(grade["rows"] == 72 and grade["canonical_rows_sha256"] == ROWS_SHA
            and grade["counts"] == {"ALLOW": 54, "DENY": 12, "UNKNOWN": 6}
            and (grade["initial"], grade["rechecks"], grade["fallbacks"]) == (15, 57, 33)
            and grade["source_hashes_independently_recomputed"] == 6
            and grade["source_payload_sha256"] == SOURCE_PACKET_SHA
            and grade["published_plan_raw_sha256"] == r3.ARTIFACT_SHA["plan.json"]
            and grade["preregister_sha256"] == ARTIFACT_SHA["repeat-plan.json"]
            and grade["ticks_and_decided"] == {
                c: [[v["A"][1], v["B"][1]], v["A"][2]] for c, v in results.items()},
            "independent preflight record")
    pins = checks["github_fixed_ref_bytes"]
    require(len(pins) == 7 and [x["path"] for x in pins[:-1]] == list(logical["source_sha"])
            and all(x["ref"] == FIXED_MAIN and x["byte_exact"] is True and
                    x["returned_error"] is False and
                    x["expect_blob"] == x["returned_sha"] == logical["source_sha"][x["path"]]["blob"]
                    for x in pins[:-1]) and pins[-1]["expect_blob"] == pins[-1]["returned_sha"]
            == "2ab8b93c39d3be4e40e6ca119ae7c510cf0cef9f"
            and pins[-1]["ref"] == "c2e66e2c528a73f243c54d7cd88c32712cffe788"
            and pins[-1]["byte_exact"] is True and pins[-1]["returned_error"] is False,
            "source identity record")
    # These are recorded attestations and exact byte comparisons, not a live Git object read.
    return results


def audit_raw(data, expected):
    require(type(data["raw"]) is list and len(data["raw"]) == data["planned_pairs"] == 108
            and data["stop"] is None and type(data["elapsed_ns"]) is int
            and 0 < data["elapsed_ns"] <= 120_000_000_000, "complete fixed denominator")
    require(data["environment"] == ENV, "recorded environment/units")
    pf = data["preflight"]
    require((pf["verified"], pf["decided"], pf["unknown"]) == (72, 66, 6)
            and pf["canonical_rows_sha256"] == ROWS_SHA and pf["expected"] == expected,
            "recorded preflight")
    parents = 0
    counts = [0, 0]
    for order, row in zip(SCHEDULE, data["raw"]):
        require({k: row[k] for k in order} == order and row["status"] == "COMPLETE"
                and set(row) == {"round", "cell", "order", "status", "A", "B"},
                "pair schedule/completion")
        for i, arm in enumerate("AB"):
            v = row[arm]
            require(type(v) is list and len(v) == len(COLUMNS)
                    and all(type(n) is int and n > 0 for n in v), "telemetry shape")
            require(v[14:17] == expected[row["cell"]][arm] and v[11] >= v[10]
                    and sum(v[j] for j in (0, 2, 4, 6, 8, 12)) <= v[17] <= 20_000_000_000,
                    "telemetry/stream check")
            parents += v[17]
            counts[i] += v[16] * 32
    preflight = data["preflight_parent_wall_ns"]
    require(type(preflight) is int and 0 < preflight <= 20_000_000_000 and
            parents + preflight <= data["elapsed_ns"] and counts == [25344, 25344],
            "elapsed/coverage accounting")
    return dict(paired_blocks=108, benchmark_fresh_children=216, preflight_fresh_child=1,
                timed_requests=55296, timed_decided_AB=counts, timed_unknown_AB=[2304, 2304],
                cold_requests=1728, warmup_requests=13824, noop_consumptions=55296,
                elapsed_total_ns=data["elapsed_ns"], parent_child_sum_ns=parents,
                preflight_total_ns=preflight,
                parent_residual_ns=data["elapsed_ns"] - preflight - parents,
                environment=data["environment"])


def describe(v):
    # n=12: nearest-rank 95th percentile is the maximum block, not request-level latency.
    return dict(total=sum(v), median=st.median(v), min=min(v), max=max(v),
                p95_nearest_rank=max(v))


def compare_dict(got, want):
    """Compare exact structure, with the independently reported 1e-13 float tolerance."""
    if type(got) is dict:
        require(type(want) is dict and set(got) == set(want), "summary fields")
        return sum(compare_dict(got[k], want[k]) for k in got)
    if type(got) is list:
        require(type(want) is list and len(got) == len(want), "summary length")
        return sum(compare_dict(a, b) for a, b in zip(got, want))
    if type(got) in (int, float) and type(want) in (int, float):
        require(math.isclose(got, want, rel_tol=1e-13, abs_tol=1e-13), "summary value")
    else:
        require(type(got) is type(want) and got == want, "summary value")
    return 1


def recompute(data, original=None):
    """Recompute paired block stats from raw, never execute the archived workers."""
    full = []
    compact = []
    scalars = 0
    for j, cell in enumerate(CELLS):
        rows = [r for r in data["raw"] if r["cell"] == cell]
        require(len(rows) == 12 and sum(r["order"] == "AB" for r in rows) == 6,
                "per-cell denominator")
        rng = random.Random(20261226 + j)
        draws = [tuple(rng.randrange(12) for _ in range(12)) for _ in range(10000)]
        metrics, short = {}, {}
        for name, idx in METRICS.items():
            a = [r["A"][idx] for r in rows]
            b = [r["B"][idx] for r in rows]
            q = [v / u for u, v in zip(a, b)]
            # Exact fixed-seed small-sample descriptive bootstrap, not noninferiority.
            bootstrap = [st.median([q[k] for k in sample]) for sample in draws]
            quantiles = st.quantiles(bootstrap, n=40, method="inclusive")
            ci = [quantiles[0], quantiles[-1]]
            ratio = describe(q)
            ratio["paired_bootstrap_median_percentile_95"] = ci
            metric = dict(A=describe(a), B=describe(b), B_over_A_pair_ratio=ratio)
            metrics[name] = metric
            short[name] = dict(median_A=st.median(a), median_B=st.median(b),
                               B_A=st.median(q), CI=ci, range=[min(q), max(q)],
                               below_one=sum(x < 1 for x in q), above_one=sum(x > 1 for x in q),
                               per_order=[st.median([x for r, x in zip(rows, q)
                                           if r["order"] == k]) for k in ("AB", "BA")],
                               p95_A=max(a), p95_B=max(b))
            if original is not None:
                scalars += compare_dict(metric, original[j]["metrics"][name])
        full.append(dict(cell=cell, pairs=12, planned=12, AB=6, BA=6, metrics=metrics,
                         expected_crc_ticks_decided=data["preflight"]["expected"][cell]))
        compact.append(dict(cell=cell, order_count=[6, 6], metrics=short))
    if original is not None:
        compare_dict(full, original)
        require(scalars == 2295, "initial summary scalar count")
    return compact, scalars


def comparison_markdown(initial, repeat):
    def fmt(metric):
        lo, hi = metric["CI"]
        return f'{metric["B_A"]:.3f} [{lo:.3f}, {hi:.3f}]'
    lines = ["| 系列・mode | 初回 warm wall | 再測定 warm wall | 初回 warm CPU | 再測定 warm CPU |",
             "|---|---:|---:|---:|---:|"]
    for a, b in zip(initial, repeat):
        cell = a["cell"]
        require(cell == b["cell"], "comparison cell")
        label = cell[0] + " " + cell.split("/")[1]
        vals = [fmt(x["metrics"][m]) for m in ("wall", "cpu") for x in (a, b)]
        lines.append("| " + " | ".join([label] + vals) + " |")
    return "\n".join(lines)


def check_index(index):
    records = index["records"]
    fixed = lambda n, base: dict(id=f"LSA-0-candidate-001-r{n}", kind="candidate",
        status="PROPOSED", parent="LSA-0", base_sha=base, implementation_sha=None,
        path=f"candidates/LSA-0-candidate-001-r{n}.md", promotion=None)
    base = "681049f80675d35981bb84bcc69e2118929225ac"
    require(records[:5] == [
        dict(id="LSA-0", kind="baseline", status="BASELINE", parent=None,
             base_sha=base, implementation_sha=base, path="versions/LSA-0.md", promotion=None),
        fixed(1, base), fixed(2, base), fixed(3, FIXED_MAIN), fixed(4, FIXED_MAIN)]
        and sum(r["id"] == CANDIDATE for r in records) == 1
        and index["current"] != CANDIDATE, "append-only proposal")
    # Later genuine promotion through the separate architecture gate is allowed.


def check_table(doc, table):
    start, end = "<!-- physical-history table:start -->", "<!-- physical-history table:end -->"
    require(doc.count(start) == 1 and doc.count(end) == 1 and
            doc.split(start)[1].split(end)[0].strip() == table, "comparison table")


def audit(root=ROOT):
    blobs = read_artifact_bytes(root)
    d = load_artifacts(blobs)
    logical, record, independent = r3.load_artifact_bytes(r3.read_artifacts(root))
    r3.validate_record(logical, record, independent)
    check_plans(d["physical-plan.json"], d["repeat-plan.json"], logical)
    expected = expected_streams(logical, record, d["input-checks.json"])
    original = [r for series in "ABC" for r in d[f"initial-summary-{series}.json"]["records"]]
    outputs = []
    for label in ("initial", "repeat"):
        raw = d[f"{label}-raw.json"]
        result = audit_raw(raw, expected)
        metrics, nmatch = recompute(raw, original if label == "initial" else None)
        result.update(summary_scalar_count_matched=nmatch, per_cell=metrics)
        compare_dict(result, d[f"{label}-recalculation.json"])
        outputs.append(metrics)
    table = comparison_markdown(*outputs)
    check_index(json.loads((root / "research/architecture_versions/index.json").read_bytes()))
    check_table((root / "research/architecture_versions/candidates" /
                 (CANDIDATE + ".md")).read_text(encoding="utf-8"), table)
    return dict(fixed_main=FIXED_MAIN, raw_pairs=[108, 108], timed_requests=[55296, 55296],
                cells=9, initial_original_scalars=2295, comparison=table,
                scope="frozen record audit only; no CI timing, historical replay or promotion")


if __name__ == "__main__":
    print(json.dumps(audit(), ensure_ascii=False, indent=2))
