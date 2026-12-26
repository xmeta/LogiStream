"""Offline historical replay and structural audit of candidate r3's finite tick record.

Default validates the frozen artifacts; --replay reads *only* the recorded Git
commit from an available non-partial local checkout, never fetches objects, and
runs both original in-memory workers in isolated Python subprocesses. New
working-tree kernels are intentionally not compared to old tick counts.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path("research/architecture_versions/evidence/LSA-0-candidate-001-r3")
FIXED_MAIN = "f06caa62b418f3c6d280a46b4362709b1b485c9c"
PLAN_CANONICAL_SHA = "621494c1d370a4b80d0e4456a5c448124424afdc7b908932cb29a923174c8ce6"
ROWS_SHA = "d19fd467f40c4b67751977f1d4daacd1a743d65adbfe63ffe766e93ad6469218"
ARTIFACT_SHA = {
    "plan.json": "ea2451f9a929395e7f5b761d465f4eaa5dc10a88d8e0270c3a89a62a22e8a7e6",
    "result.json": "0d2f87cbcdbd972147a5239fb78d96ebfd58a6782ca8f118eebbba0d60aff413",
    "independent.json": "70fbd473f19974d1d068dd1cd59e0e99a7b2d53259b9c3cb19f761bfef170da8",
    "producer_runner.py": "c1158bf3afc9480f0f8bc8c5703edcd949ae74ee66151061122b7432a604108a",
    "independent_runner.py": "807060fa3f0526dbcb17227d6ef516973dde9f22cf3e76a39d5ebd7eb17050b1"
}
EXPECTED_SOURCES = [
    [
        "5.2.0",
        [
            "chanzuckerberg/single-cell-curation",
            "c843f93e8c93b36ae22374cbf950524ad0031c99",
            "8944cf14eeadf8cf85d70674870644a8e347b91f",
            "schema/5.2.0/schema.md",
            [
                [
                    207,
                    223
                ],
                [
                    831,
                    847
                ],
                [
                    982,
                    997
                ]
            ]
        ],
        [
            "pato-ontology/pato",
            "aaa3e95b84def3d852234dd770af35752423d745",
            "d4517c745a48a754b2a27cf87f41958a7d79503c",
            "pato.obo",
            [
                [
                    2282,
                    2297
                ]
            ]
        ]
    ],
    [
        "7.1.0",
        [
            "chanzuckerberg/single-cell-curation",
            "c843f93e8c93b36ae22374cbf950524ad0031c99",
            "9e8394c505b1fc884e0687e3325130434b1b6b88",
            "schema/7.1.0/schema.md",
            [
                [
                    219,
                    240
                ],
                [
                    1003,
                    1024
                ],
                [
                    1225,
                    1246
                ]
            ]
        ],
        [
            "pato-ontology/pato",
            "3c8f76d30e446a621932c84260d0a3887e73dc54",
            "2f19ce44686d6a3cb957acdea9c8dbf25c63274e",
            "pato.obo",
            [
                [
                    2287,
                    2302
                ]
            ]
        ]
    ]
]
EXPECTED_ATOMS = [
    [
        1,
        "schema_5_2_0"
    ],
    [
        2,
        "schema_7_1_0"
    ],
    [
        3,
        "tissue"
    ],
    [
        4,
        "taxon_6239"
    ],
    [
        5,
        "taxon_9606"
    ],
    [
        6,
        "pato_0000383"
    ],
    [
        7,
        "pato_0000384"
    ],
    [
        8,
        "literal_unknown"
    ],
    [
        9,
        "available"
    ],
    [
        10,
        "unavailable"
    ],
    [
        11,
        "observed_field_absent"
    ],
    [
        12,
        "source_5"
    ],
    [
        13,
        "source_7"
    ],
    [
        14,
        "pato_2023_female_descendant"
    ],
    [
        15,
        "pato_2023_male_descendant"
    ],
    [
        16,
        "pato_2025_female_nonobsolete"
    ],
    [
        17,
        "pato_2025_male_nonobsolete"
    ],
    [
        18,
        "declared_profile_complete"
    ],
    [
        20,
        "field_allow"
    ],
    [
        21,
        "field_deny"
    ]
]
ATOM_IDS = set(range(1, 19)) | {20, 21}
STATE = {"PRESENT": "present", "ABSENT": "observed_absent",
         "UNOBSERVED": "unobserved", "AVAILABLE": "available",
         "UNAVAILABLE": "unavailable", "UNASSESSED": "unassessed"}
RECORD_KEYS = {"status", "reason", "used", "binding_sha256", "allow", "deny"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def content_blob(raw):
    return hashlib.sha1(("blob " + str(len(raw)) + "\0").encode("ascii") + raw).hexdigest()


def exact_int(x, low, high):
    return type(x) is int and low <= x <= high


def quality(outcome):
    return {k: v for k, v in outcome.items() if k != "used"}


def binding_digest(plan, case):
    ver, tissue, organism, presence, value, availability, complete = case["input"]
    source = EXPECTED_SOURCES[0 if ver == "5.2.0" else 1]
    binding = ["cellxgene-sex-tissue-hand-grounded/1", source, EXPECTED_ATOMS,
               plan["rules"], [ver, tissue, organism, STATE[presence], value,
                               STATE[availability], complete],
               sorted(case["facts"]), [20, 21]]
    return sha(json.dumps(binding, separators=(",", ":"), ensure_ascii=True).encode("ascii"))


def semantic_label(case, rules):
    ver, tissue, organism, presence, value, availability, complete = case["input"]
    require(tissue == "tissue" and complete is True
            and ver in ("5.2.0", "7.1.0"), "fixed profile")
    facts = {1, 3, 12, 14, 15, 18} if ver == "5.2.0" else {2, 3, 13, 16, 17, 18}
    if organism is None:
        pass
    else:
        require(organism in ("NCBITaxon:6239", "NCBITaxon:9606"), "organism")
        facts.add(4 if organism == "NCBITaxon:6239" else 5)
    if presence == "ABSENT":
        require(value is None and availability == "UNASSESSED", "absence")
        facts.add(11)
        expected = "DENY"
    elif presence == "UNOBSERVED":
        require(value is None and availability == "UNASSESSED", "unobserved")
        expected = "UNKNOWN"
    else:
        require(presence == "PRESENT", "presence")
        if value == "unknown":
            require(availability == "UNAVAILABLE", "unknown availability")
            facts |= {8, 10}
            expected = "ALLOW"
        else:
            require(value == "PATO:0000383" and availability == "AVAILABLE",
                    "fixed female input")
            facts |= {6, 9}
            expected = ("ALLOW" if ver == "5.2.0" or organism == "NCBITaxon:9606"
                        else "DENY" if organism == "NCBITaxon:6239" else "UNKNOWN")
    require(facts == set(case["facts"]) and expected == case["expect"], "manual facts/label")
    reached = set(facts)
    while True:
        new = {head for head, body in rules if set(body) <= reached} - reached
        if not new:
            break
        reached |= new
    require((20 in reached, 21 in reached) ==
            {"ALLOW": (True, False), "DENY": (False, True), "UNKNOWN": (False, False)}[expected],
            "closure label")
    return expected, facts


def validate_outcome(outcome, case, expected, facts, plan):
    require(type(outcome) is dict and set(outcome) == RECORD_KEYS
            and outcome["status"] == expected, "outcome shape/label")
    require(exact_int(outcome["used"], 0, plan["cap"])
            and type(outcome["reason"]) is str
            and outcome["binding_sha256"] == binding_digest(plan, case), "cost/binding")
    if expected == "UNKNOWN":
        require(outcome["allow"] is None and outcome["deny"] is None, "partial evidence")
        return
    require(outcome["reason"] == "", "decided reason")
    rules = plan["rules"]
    for name, goal in (("allow", 20), ("deny", 21)):
        ev = outcome[name]
        require(type(ev) is dict and set(ev) == {"kind", "status", "ids"}
                and type(ev["ids"]) is list, "evidence shape")
        ids = ev["ids"]
        if name == expected.lower():
            require(ev["kind"] == "proof" and ev["status"] == "VERIFIED"
                    and ids == [case["positive_rule"]]
                    and all(exact_int(i, 0, len(rules) - 1) for i in ids), "positive ID")
            reached = set(facts)
            for i in ids:
                h, b = rules[i]
                require(set(b) <= reached, "proof premise")
                reached.add(h)
            require(goal in reached, "proof goal")
        else:
            require(ev["kind"] == "cut" and ev["status"] == "NONDERIVED"
                    and all(type(i) is int and i in ATOM_IDS for i in ids), "cut IDs")
            cut = set(ids)
            require(ids == sorted(cut) and goal in cut and cut.isdisjoint(facts)
                    and all(h not in cut or bool(set(b) & cut) for h, b in rules), "cut completeness")


def validate_record(plan, record, independent):
    """Audit this historical record without importing or running current kernels."""
    require(sha(canonical(plan)) == PLAN_CANONICAL_SHA
            and plan["fixed_main"] == independent["fixed_main"] == FIXED_MAIN
            and record["plan_sha256"] == PLAN_CANONICAL_SHA and plan["cap"] == 4096, "plan pin")
    require(record["source_checks"] == independent["source_checks"]
            and set(record["source_checks"]) == set(plan["source_sha"]), "source set")
    for path, expected in plan["source_sha"].items():
        s = record["source_checks"][path]
        require(s["blob"] == expected["blob"] and s["sha256"] == expected["sha256"]
                and type(s["bytes"]) is int and s["bytes"] > 0, "source pin")
    require(len(record["rows"]) == 72, "row count")
    summaries = []
    pos_global = 0
    deltas = []
    for series, seq in plan["sequences"].items():
        for mode in plan["modes"]:
            previous = None
            previous_name = None
            stats = dict(series=series, mode=mode, requests=0, decisions=0, unknown=0,
                         exact_output_matches=0, baseline_ticks=0, trial_ticks=0,
                         delta_ticks=0, initial_count=0, initial_ticks=0,
                         recheck_count=0, recheck_ticks=0, recheck_ok=0, recheck_unknown=0,
                         fallback_count=0, fallback_ticks=0)
            for pos, case_name in enumerate(seq, 1):
                row = record["rows"][pos_global]
                pos_global += 1
                require([row["series"], row["mode"], row["position"], row["case"],
                         row["previous_valid_case"]] ==
                        [series, mode, pos, case_name, previous_name], "row/receipt order")
                case = plan["cases"][case_name]
                expected, facts = semantic_label(case, plan["rules"])
                require(row["expected"] == expected, "expected label")
                a, b = row["baseline"], row["trial"]
                validate_outcome(a, case, expected, facts, plan)
                validate_outcome(b, case, expected, facts, plan)
                require(quality(a) == quality(b) and row["exact_outcome"] is True, "quality")
                if previous is None:
                    require(row["initial"] == b and row["recheck"] is None
                            and row["fallback"] is None, "initial branch")
                    used = b["used"]
                    stats["initial_count"] += 1
                    stats["initial_ticks"] += used
                else:
                    rc = row["recheck"]
                    require(row["initial"] is None and type(rc) is dict
                            and set(rc) == RECORD_KEYS and exact_int(rc["used"], 0, plan["cap"]),
                            "recheck branch")
                    stats["recheck_count"] += 1
                    stats["recheck_ticks"] += rc["used"]
                    if rc["status"] == "UNKNOWN":
                        # All failures in this fixed record are zero-metered binding refusals.
                        # This does not require future failures or changed kernels to have zero cost.
                        require(rc["reason"] == "receipt binding or shape"
                                and rc["allow"] is None and rc["deny"] is None
                                and rc["binding_sha256"] == a["binding_sha256"]
                                and rc["binding_sha256"] != previous["binding_sha256"]
                                and rc["used"] == 0, "fixed binding refusal")
                        require(row["fallback"] == b and b["used"] <= plan["cap"] - rc["used"],
                                "fallback residual")
                        stats["recheck_unknown"] += 1
                        stats["fallback_count"] += 1
                        stats["fallback_ticks"] += b["used"]
                        used = rc["used"] + b["used"]
                    else:
                        require(rc == b and row["fallback"] is None
                                and rc["binding_sha256"] == previous["binding_sha256"], "reused receipt")
                        stats["recheck_ok"] += 1
                        used = rc["used"]
                require(exact_int(used, 0, plan["cap"])
                        and type(row["trial_total_used"]) is int
                        and row["trial_total_used"] == used, "combined budget")
                stats["requests"] += 1
                stats["decisions"] += int(expected != "UNKNOWN")
                stats["unknown"] += int(expected == "UNKNOWN")
                stats["exact_output_matches"] += 1
                stats["baseline_ticks"] += a["used"]
                stats["trial_ticks"] += used
                deltas.append(a["used"] - used)
                previous, previous_name = ((None, None) if expected == "UNKNOWN" else (b, case_name))
            stats["delta_ticks"] = stats["baseline_ticks"] - stats["trial_ticks"]
            require(stats["trial_ticks"] == stats["initial_ticks"] + stats["recheck_ticks"] +
                    stats["fallback_ticks"] and stats["initial_count"] + stats["recheck_count"] == 8
                    and stats["recheck_ok"] + stats["recheck_unknown"] == stats["recheck_count"]
                    and stats["recheck_unknown"] == stats["fallback_count"], "sum identity")
            summaries.append(stats)
    require(pos_global == len(record["rows"]) and summaries == record["summaries"] ==
            independent["summaries"], "summary comparison")
    v = independent["verification"]
    require(v["pairs"] == v["exact_rows"] == pos_global and v["outcomes"] == 2 * pos_global
            and v["expected_decided_each"] == sum(s["decisions"] for s in summaries)
            and v["expected_unknown_each"] == sum(s["unknown"] for s in summaries)
            and v["quality_mismatch"] == 0 and v["pair_regressions"] == sum(d < 0 for d in deltas)
            and v["per_request_tick_delta_min_max"] == [min(deltas), max(deltas)], "independent record")
    require(sha(canonical(record["rows"])) == independent["canonical_rows_sha256"] == ROWS_SHA,
            "canonical rows pin")
    return summaries


def load_artifact_bytes(blobs):
    require(set(blobs) == set(ARTIFACT_SHA), "artifact set")
    for name, wanted in ARTIFACT_SHA.items():
        require(type(blobs[name]) is bytes and sha(blobs[name]) == wanted, name + " digest")
    plan, record, independent = (json.loads(blobs[name]) for name in
                                  ("plan.json", "result.json", "independent.json"))
    require(independent["producer_raw_sha256"] == ARTIFACT_SHA["result.json"]
            and independent["producer_runner_sha256"] == ARTIFACT_SHA["producer_runner.py"]
            and independent["independent_runner_sha256"] == ARTIFACT_SHA["independent_runner.py"],
            "runner/record pins")
    validate_record(plan, record, independent)
    return plan, record, independent


def read_artifacts(root):
    return {name: (root / EVIDENCE / name).read_bytes() for name in ARTIFACT_SHA}


def git_bytes(root, args, allow_no_match=False):
    # Only local-object/config queries. No optional locks or replace refs.
    env = dict(os.environ)
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1",
               GIT_TERMINAL_PROMPT="0")
    p = subprocess.run(["git", "--no-replace-objects", "-C", str(root), *args],
                       env=env, capture_output=True, timeout=30, check=False)
    if allow_no_match and p.returncode == 1 and not p.stderr:
        return b""
    require(p.returncode == 0, "local Git object/config unavailable: " + args[0])
    return p.stdout


def source_database(root, plan):
    # Validate the fixed plan even when this helper is called directly.
    require(type(plan) is dict, "plan shape")
    plan_bytes = canonical(plan)
    require(sha(plan_bytes) == PLAN_CANONICAL_SHA, "plan pin")
    plan = json.loads(plan_bytes)
    require(plan["fixed_main"] == FIXED_MAIN, "fixed plan commit")
    # Fail closed on partial/promisor repos instead of permitting lazy network fetch.
    partial = git_bytes(root, ["config", "--get-regexp",
                              r"^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$"],
                        allow_no_match=True)
    require(not partial, "partial/promisor repository not supported")
    require(git_bytes(root, ["rev-parse", "--verify", FIXED_MAIN + "^{commit}"]).strip()
            == FIXED_MAIN.encode("ascii"), "fixed local commit unavailable")
    data = {}
    for path, pin in plan["source_sha"].items():
        # Exact fixed plan has already been validated before this function is called.
        require(re.fullmatch(r"[a-z0-9_/]+\.py", path) is not None, "source path")
        listing = git_bytes(root, ["ls-tree", "-z", FIXED_MAIN, "--", path])
        expected_listing = ("100644 blob " + pin["blob"] + "\t" + path + "\0").encode("ascii")
        require(listing == expected_listing, "fixed tree/path/blob")
        raw = git_bytes(root, ["cat-file", "blob", pin["blob"]])
        require(content_blob(raw) == pin["blob"] and sha(raw) == pin["sha256"], "source bytes")
        data[path] = {"source": raw.decode("utf-8"), **pin}
    return data


def execute_pinned(plan, record, independent, blobs, database):
    """Execute only the historical workers, never current imported kernels."""
    # Do not rely on the caller having traversed main(): hash all artifacts
    # before any child-process dispatch and use only the parsed fixed record.
    require(type(blobs) is dict, "artifact mapping")
    blobs = dict(blobs)
    fixed_plan, fixed_record, fixed_independent = load_artifact_bytes(blobs)
    require((plan, record, independent) == (fixed_plan, fixed_record, fixed_independent),
            "parsed artifact mismatch")
    plan, record, independent = fixed_plan, fixed_record, fixed_independent
    require(type(database) is dict and set(database) == set(plan["source_sha"]),
            "source database")
    database = dict(database)
    payload = {}
    for path, item in database.items():
        require(type(item) is dict, "source item")
        item = dict(item)
        text = item.get("source")
        require(type(text) is str and type(item.get("blob")) is str, "source item type")
        raw = text.encode("utf-8")
        pin = plan["source_sha"][path]
        require(item["blob"] == content_blob(raw) == pin["blob"]
                and sha(raw) == pin["sha256"], "source bytes")
        # Serialize the exact checked immutable source strings and pins only.
        payload[path] = {"source": text, "blob": pin["blob"], "sha256": pin["sha256"]}
    data_text = json.dumps(payload, ensure_ascii=True)
    plan_text = blobs["plan.json"].decode("utf-8")
    producer = ("import json\nDATA=json.loads(" + repr(data_text) +
                ")\nPLAN=json.loads(" + repr(plan_text) + ")\n" +
                blobs["producer_runner.py"].decode("utf-8"))
    a = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", producer],
                       capture_output=True, timeout=30, check=True)
    b = subprocess.run([sys.executable, "-I", "-S", "-B", "-c",
                        blobs["independent_runner.py"].decode("utf-8"), data_text, plan_text],
                       capture_output=True, timeout=30, check=True)
    first, second = json.loads(a.stdout), json.loads(b.stdout)
    # Runtime version/metadata can differ; only the exact fixed-row results and
    # source identity must agree, not unmeasured physical compute or elapsed time.
    validate_record(plan, first, independent)
    require(first["rows"] == second["rows"] == record["rows"]
            and first["summaries"] == record["summaries"]
            and first["source_checks"] == second["source_checks"] == record["source_checks"],
            "historical exact replay")
    return {"pairs": len(first["rows"]), "canonical_rows_sha256": sha(canonical(first["rows"])),
            "producer_python": first["python"], "independent_python": second["environment"]["python"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo-root", type=Path, default=ROOT)
    ap.add_argument("--replay", action="store_true", help="require fixed historical Git objects locally")
    args = ap.parse_args(argv)
    root = args.repo_root.resolve()
    blobs = read_artifacts(root)
    plan, record, independent = load_artifact_bytes(blobs)
    output = {"fixed_main": FIXED_MAIN, "record": "verified", "replayed": False,
              "pairs": len(record["rows"]), "summaries": record["summaries"]}
    if args.replay:
        replay = execute_pinned(plan, record, independent, blobs, source_database(root, plan))
        output.update(replayed=True, replay=replay)
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
