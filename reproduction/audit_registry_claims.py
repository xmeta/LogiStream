"""Report AUD-10 dimensions for selected registry claims, not all paper claims."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import statistics
import sys

REGISTRY_BLOB = "994becbe14b6b093af668f215424c8fa6ac83b86"
ROOT = Path(__file__).resolve().parents[1]
SCOPES = "research/claim_audit_scopes.json"
SCOPES_SHA256 = "7095ee9877053e36ab22d7d66050190a274df01bcb74b88f36089778836e13b8"
DETAIL = {
    "LS-DELTA": ("E-VROWS", "results/release-delta-v1.json"),
    "LS-ORDER-REP": ("E-BINDREP", "results/binding-replication-v1.json"),
}


def require(ok, error):
    if not ok:
        raise ValueError(error)


def unique(pairs):
    output = {}
    for key, item in pairs:
        require(key not in output, "duplicate key")
        output[key] = item
    return output


def pinned(root, name, pin):
    f = (root / name).resolve()
    require(f.is_relative_to(root.resolve()), "artifact outside root")
    raw = f.read_bytes()
    require(hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == pin,
            "blob mismatch: " + name)
    return json.loads(raw, object_pairs_hook=unique)


def delta(data):
    rows = data["rows"]
    require(len(rows) == 24, "delta row count")
    out = {}
    for mode in ("per_edit", "bulk"):
        panels = {}
        for graph, changes in (("envo", 387), ("pato", 229)):
            panel = [r for r in rows if r["graph"] == graph and r["bulk"] is (mode == "bulk")]
            require([r["seed"] for r in panel] == list(range(811, 817))
                    and all(r["changes"] == changes for r in panel), "delta panel")
            def totals(route):
                results = [r["runs"][route] for r in panel]
                require(all(len(run) == 3 for run in results), "delta repeats")
                # z[0] is already the total; z[1] is included setup time.
                return [statistics.median(z[0] for z in run) for run in results]
            base, sparse = totals("shared"), totals("sparse")
            heap = panel[0]["peaks"]
            wins = sum(b * 3 <= a for a, b in zip(base, sparse))
            slower = sum(b * 4 > a * 5 for a, b in zip(base, sparse))
            panels[graph] = {"n": changes * 32 * len(panel),
                             "positive": sum(r["positive"] for r in panel),
                             "baseline_ms": round(statistics.median(base) / 1e6, 2),
                             "sparse_ms": round(statistics.median(sparse) / 1e6, 2),
                             "at_most_one_third": wins,
                             "time_above_five_fourths": slower,
                             "first_seed_separate_python_heap_ratio": heap["sparse"] / heap["shared"],
                             "first_seed_separate_python_heap_within_cap": heap["sparse"] * 4 <= heap["shared"] * 5}
        out[mode] = panels
    return out


def order_position_withheld(data):
    out = {}
    for cell, denominator in (("H1", 7360), ("H2", 7360), ("N", 14720)):
        out[cell] = {}
        for normalized in (False, True):
            panel = [r for r in data["rows"] if r["method"] == "position" and r["cell"] == cell
                     and r["novel"] is True and r["normalized"] is normalized]
            require([r["seed"] for r in panel] == list(range(11611, 11616)), "order panel")
            n = sum(r["n"] for r in panel)
            require(n == denominator, "order denominator")
            out[cell]["normalized" if normalized else "without_normalization"] = {
                "n": n, "correct": sum(r["correct"] for r in panel),
                "applied": sum(r["applied"] for r in panel)}
    return out


def report_locators(root, locators, links, experiments):
    require(type(locators) is list, "invalid locator list")
    output = []
    for loc in locators:
        require(set(loc) == {"evidence", "first_line", "last_line"}, "invalid locator shape")
        e, lo, hi = (loc[k] for k in ("evidence", "first_line", "last_line"))
        require(e in links, "locator is not a direct claim evidence edge")
        report = experiments[e]
        path = (root / report["path"]).resolve()
        require(path.is_relative_to(root.resolve()), "report outside root")
        raw = path.read_bytes()
        require(hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest() == report["blob_sha"],
                "report blob mismatch")
        require(type(lo) is int and type(hi) is int and 1 <= lo <= hi <= len(raw.decode().splitlines()),
                "report line range")
        output.append({**loc, "path": report["path"], "blob": report["blob_sha"],
                       "snapshot": report["snapshot"], "kind": report["kind"]})
    return output


def detail(root, claim_id, links, experiments):
    evidence, path = DETAIL[claim_id]
    require(evidence in links, "not a direct claim evidence edge")
    report = experiments[evidence]
    require(report["kind"] == "RESULT_REPORT", "plan cannot support numerical result")
    item, = (a for a in report["artifacts"] if a["path"] == path)
    data = pinned(root, path, item["blob_sha"])
    if claim_id == "LS-ORDER-REP":
        require(item["version_source"] == "RESULT_HEAD"
                and data["head"] == item["execution_commit"], "execution identity mismatch")
    return {"state": "LIMITED_SAVED_AGGREGATES", "evidence": evidence, "artifact": path,
            "selector": ({"method": "position", "novel": True, "cells": ["H1", "H2", "N"]}
                         if claim_id == "LS-ORDER-REP" else
                         {"comparison": ["shared", "sparse"], "workloads": ["per_edit", "bulk"]}),
            "summary": (delta if claim_id == "LS-DELTA" else order_position_withheld)(data),
            "limit": "No measured rerun or independent interval recomputation."}


def inspect(root, claim_id=None):
    data = pinned(root, "research/registry.json", REGISTRY_BLOB)
    scope_raw = (root / SCOPES).read_bytes()
    require(hashlib.sha256(scope_raw).hexdigest() == SCOPES_SHA256, "unreviewed claim scopes")
    scopes = json.loads(scope_raw, object_pairs_hook=unique)
    claims = {r["id"]: r for r in data["claims"]}
    experiments = {r["id"]: r for r in data["experiments"]}
    hypotheses = {r["id"]: r for r in data["hypotheses"]}
    decisions = {r["component"]: r for r in data["acceptance"]}
    require(len(claims) == len(data["claims"]) == 33 and claims.keys() == scopes.keys(),
            "claim coverage mismatch")
    require(claim_id is None or claim_id in claims, "unknown claim")
    outputs = {}
    for ls in (sorted(claims) if claim_id is None else [claim_id]):
        c, s = claims[ls], scopes[ls]
        require(set(s) == {"scope", "limit", "locator"} and s["scope"] and s["limit"],
                "scope shape")
        links = c["evidence"]
        evidence = [{key: experiments[e][key] for key in
                     ("id", "kind", "snapshot", "path", "blob_sha", "artifacts")} for e in links]
        choice = decisions[c["component"]]
        outputs[ls] = {
            "theory": {"registered_hypothesis": c["hypothesis"],
                       "registered_assumptions_or_scope": hypotheses[c["hypothesis"]]["scope"]
                       if c["hypothesis"] else None, "scope_note": s["scope"]},
            "numerical": detail(root, ls, links, experiments) if ls in DETAIL else {"state": "UNKNOWN"},
            "version_identity": {"registry_git_blob": REGISTRY_BLOB, "direct_evidence": evidence,
                                 "claim_local_locator": report_locators(root, s["locator"], links, experiments)},
            "external_replication": {"state": "REPORTED_SAME_AUTHOR_NOT_EXTERNAL"
                                     if ls == "LS-ORDER-REP" else "UNKNOWN"},
            "decision": {"claim_status": c["status"], "component": c["component"],
                         "component_status": choice["status"], "component_scope": choice["scope"],
                         "claim_acceptance": "NOT_INFERRED"},
            "unverified": {"scope_limit": s["limit"], "full_paper_coverage": False},
        }
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--claim")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect(args.root, args.claim), ensure_ascii=False, sort_keys=True))
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"claim AUD-10: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
