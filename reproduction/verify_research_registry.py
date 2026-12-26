"""Offline structural research-registry checks; not scientific or review verification."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

if __package__:
    from .verify_issue_relationships import validate as validate_graph
    from .verify_development_evidence import check as check_development_evidence
else:  # Direct script invocation.
    from verify_issue_relationships import validate as validate_graph
    from verify_development_evidence import check as check_development_evidence

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "research/registry.json"

# Reviewed artifact-level transcription of the execution citations in the
# original reports. Short report IDs were resolved to full commits at
# registration; these pairs must not be inferred from arbitrary report text.
# Adding or changing REPORT evidence requires reviewing this contract.
REPORT_EXECUTIONS = {
    ("E-VROWS", "results/release-delta-v1.json"):
        ("docs/versioned-rows.md", "dd3c5f7d107946163f09b5bd4495df17cdaaff07"),
    ("E-VROWS", "results/versioned-rows-v1.json"):
        ("docs/versioned-rows.md", "09a7839ac77b829c6935fd0b4787e62e18702a0d"),
    ("E-ROWS", "results/checked-rows-v1.json"):
        ("docs/checked-rows.md", "95f25890c43d18e35b220f0163a37d4caf48b32e"),
    ("E-ENVO", "results/envo-revisions-v1.json"):
        ("docs/envo-revisions.md", "46637d0da037397b5f3cd0c056b9b2b67c558e16"),
    ("E-REVISION", "results/revision-forest-v1.json"):
        ("docs/revision-forest.md", "53faad83e9117ff36a8ebe038998140d5f458194"),
    ("E-POINT", "results/point-reachability-v1.json"):
        ("docs/point-reachability.md", "1ab250bc3cd49610a09a68c3780c3b803e0b27f7"),
    ("E-POINT", "results/point-filter-v1.json"):
        ("docs/point-reachability.md", "30bf6b508ab61cf2c7c40c25ee4d7f9f16851ce0"),
    ("E-CUTS", "results/reusable-cuts-v1.json"):
        ("docs/reusable-cuts.md", "9fab239bb27e403b8a7aad24ed51aec7be652e84"),
    ("E-CUTS", "results/reusable-portal-v1.json"):
        ("docs/reusable-cuts.md", "51a31423e462bc918934b39aa8606440c3ed6979"),
}
REQUIRED_DECISIONS = {
    "E-BINDING": {"hypothesis": "H-BINDING", "artifact_path": "results/binding-v1.json"},
    "E-STAGEB": {"hypothesis": "H-CD", "artifact_path": "results/stage-b/decision.json"},
    "E-STAGEC": {"hypothesis": "H-DEPTH", "artifact_path": "results/stage-c/decision.json"},
}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def unique_object(pairs):
    obj = {}
    for key, val in pairs:
        require(key not in obj, f"duplicate JSON key: {key}")
        obj[key] = val
    return obj

def fields(obj, names, label):
    require(type(obj) is dict and set(obj) == set(names.split()), f"{label}: wrong fields")

def string(s, label):
    require(type(s) is str and bool(s.strip()), f"{label}: nonempty string required")

def sha(s, label):
    require(type(s) is str and re.fullmatch(r"[0-9a-f]{40}", s), f"{label}: invalid SHA")

def indexed(rows, key, prefix, label):
    require(type(rows) is list and bool(rows), f"{label}: nonempty list required")
    out = {}
    for row in rows:
        require(type(row) is dict and key in row, f"{label}: missing {key}")
        ident = row[key]
        require(type(ident) is str and re.fullmatch(prefix + r"[A-Z0-9-]+", ident), f"{label}: invalid ID")
        require(ident not in out, f"{label}: duplicate {ident}")
        out[ident] = row
    return out

def refs(values, target, label):
    require(type(values) is list and all(type(v) is str for v in values), f"{label}: invalid reference list")
    require(len(set(values)) == len(values), f"{label}: duplicate reference")
    for val in values:
        require(val in target, f"{label}: unknown reference {val}")

def issues(values, label):
    require(type(values) is list and bool(values) and all(type(v) is int and v > 0 for v in values), f"{label}: invalid Issue numbers")
    require(len(set(values)) == len(values), f"{label}: duplicate Issue")

def local_file(root, path):
    string(path, "path")
    p = Path(path)
    require(not p.is_absolute() and ".." not in p.parts and "\\" not in path and ":" not in path, f"unsafe path: {path}")
    resolved = (root / p).resolve()
    require(resolved.is_relative_to(root.resolve()) and resolved.is_file(), f"missing or external file: {path}")
    return resolved

def blob_sha(path):
    content = path.read_bytes()
    return hashlib.sha1(b"blob " + str(len(content)).encode("ascii") + b"\0" + content).hexdigest()

def check_report_execution(report_text, version, label):
    # A full citation with the same prefix must agree in all 40 digits.
    # Only an actually abbreviated seven-digit citation permits prefix matching.
    tokens = re.findall(r"(?<![0-9a-f])" + version[:7] +
                        r"(?:[0-9a-f]{33})?(?![0-9a-f])", report_text)
    require(bool(tokens) and all(t in (version[:7], version) for t in tokens),
            f"{label}: execution citation missing or conflicting")


HME_ISSUES = {"H-HME": 107, "H-HME-E": 108, "H-HME-ROUTER": 109,
              "H-HME-R": 110, "H-HME-A": 57, "H-HME-W": 56}


def check_hme(plan, hypotheses, claims):
    fields(plan, "source plans", "HME")
    source = plan["source"]
    fields(source, "issue version sha256 status independently_verified author_reports", "MES-MoE")
    require(source["issue"] == 107 and source["version"] == "2026-12"
            and source["sha256"] == "1c27fb3d5ca55771f53524099ad556da7b974e70c5a357d3124d0be38a614775"
            and source["status"] == "ISSUE_TRANSCRIPTION"
            and source["independently_verified"] is False, "MES-MoE: unverified source changed")
    reports = source["author_reports"]
    require(type(reports) is list and reports, "missing author reports")
    for text in reports:
        string(text, "MES-MoE")
    plans = indexed(plan["plans"], "id", "H-", "HME plans")
    require(set(plans) == set(HME_ISSUES), "HME proposal coverage mismatch")
    for key, row in plans.items():
        fields(row, "id issue target counterexample controls data manifest result acceptance", key)
        for field in ("target", "counterexample", "controls", "data"):
            string(row[field], key)
        h = hypotheses.get(key, {})
        claim = claims.get("LS-" + key[2:], {})
        require(type(row["issue"]) is int and row["issue"] == HME_ISSUES[key]
                and row["manifest"] is None and row["result"] is None
                and row["acceptance"] == "PENDING" and h.get("scope") == row["target"]
                and claim.get("hypothesis") == key and claim.get("status") == "PROPOSED"
                and h.get("status") == "UNRESOLVED"
                and all(x.get("component") == "A-HME" and x.get("issues") == [row["issue"]]
                        and x.get("evidence") == ["E-HME"] for x in (claim, h)),
                f"{key}: HME proposal binding mismatch")


def check_decision_claims(claims):
    # Matching status alone does not identify the hypothesis behind a paper claim.
    for label, claim_id, evidence in (
            ("Stage B", "LS-CD", "E-STAGEB"),
            ("Stage C", "LS-DEPTH", "E-STAGEC"),
            ("role-binding", "LS-BINDING", "E-BINDING")):
        claim = claims.get(claim_id, {})
        citations = claim.get("evidence")
        require(claim.get("hypothesis") == REQUIRED_DECISIONS[evidence]["hypothesis"]
                and type(citations) is list and evidence in citations,
                f"{claim_id}: required {label} claim binding mismatch")


def check_stage_d_claim(claims, hypotheses, experiments):
    # Stage D stopped at the dev gate. Its report is not a REQUIRED_DECISIONS
    # record: neither a test verdict nor an execution commit was registered.
    claim = claims.get("LS-DEEPEN", {})
    hypothesis = hypotheses.get("H-DEEPEN", {})
    report = experiments.get("E-STAGED", {})
    pins = {item["path"] for item in report.get("artifacts", [])
            if item["version_source"] == "UNRECORDED"}
    require(claim.get("hypothesis") == "H-DEEPEN"
            and all(row.get("component") == "A-NEURAL" and row["status"] == "REFUTED"
                    and 56 in row["issues"] and "E-STAGED" in row["evidence"]
                    for row in (claim, hypothesis))
            and report.get("path") == "docs/phase6-stage-d.md"
            and report["kind"] == "RESULT_REPORT" and report["decision"] is None
            and {"results/stage-d/selection.json", "results/stage-d/decision.json"} <= pins,
            "LS-DEEPEN: required Stage D claim binding mismatch")


def check_phase5_acceptance(acceptance, claims, experiments):
    # One historical acceptance, not a general rule that a result implies adoption.
    direct = acceptance.get("A-DIRECT", {})
    if direct.get("status") != "ACCEPTED":
        return
    claim = claims.get("LS-DIRECT", {})
    report = experiments.get("E-PHASE5", {})
    require("E-PHASE5" in direct["evidence"] and claim.get("component") == "A-DIRECT"
            and claim.get("status") == "OBSERVED" and "E-PHASE5" in claim["evidence"]
            and report.get("path") == "docs/phase5.md", "Phase 5 acceptance binding mismatch")
    heads = {(r["path"], r["execution_commit"]) for r in report["artifacts"]
             if r["version_source"] == "RESULT_HEAD"}
    require({
        ("results/pilot-v1/integration-first.json", "e41a66ab183716cf35a72dce6461496fd3d80ae2"),
        ("results/pilot-v1/integration-reviewed.json", "ea90aae542383ae6007f49137ab1497742e85310"),
    } <= heads, "Phase 5 acceptance requires initial and reviewed execution heads")


# Reviewed aliases from #123, in R01..R12 order. Existing Issue IDs remain
# canonical. No new claim or hypothesis is implied by a shared Issue number.
ROADMAP_ISSUES = (77, 115, 97, 101, 118, 75, 119, 122, 102, 120, 121, 99)


def check_roadmap(roadmap, registry, graph):
    fields(roadmap, "schema_version source_issue scope proposal decision adoption items", "roadmap")
    require(type(roadmap["schema_version"]) is int and roadmap["schema_version"] == 1
            and type(roadmap["source_issue"]) is int and roadmap["source_issue"] == 123,
            "roadmap: wrong version or source")
    require(roadmap["scope"] == "Full R01-R12 research questions only; context is not decision evidence"
            and roadmap["proposal"] == "PROPOSED" and roadmap["decision"] == "UNRESOLVED"
            and roadmap["adoption"] == "PENDING", "roadmap: scope or decision changed")
    rows = indexed(roadmap["items"], "id", "R", "roadmap")
    expected = {f"R{i:02d}": issue for i, issue in enumerate(ROADMAP_ISSUES, 1)}
    require(rows.keys() == expected.keys(), "roadmap: incomplete or extra aliases")
    for name, issue in expected.items():
        row = rows[name]
        fields(row, "id issue context", name)
        require(type(row["issue"]) is int and row["issue"] == issue, f"{name}: wrong Issue")
        ids = {r["id"] for section in ("architecture", "hypotheses", "claims")
               for r in registry[section] if issue in r["issues"]}
        refs(row["context"], ids, name)
        require(set(row["context"]) == ids, f"{name}: missing context")

    # The graph owns the edges. Check the reviewed #123 subset, not all
    # possible future dependencies or the live GitHub parent hierarchy.
    validate_graph(graph)
    hard = graph["hard_dependencies"]
    for issue, deps in ((115, [77]), (118, [77]), (119, [77]), (121, [77]), (122, [77, 118, 75])):
        require(set(deps) <= set(hard.get(str(issue), [])), f"roadmap: missing dependency #{issue}")
    scoped = {(r["issue"], r["requires"], r["condition"]) for r in graph["scoped_dependencies"]}
    for alias, deps in (("R03", [77, 115, 99]), ("R04", [77, 99]), ("R06", [77]),
                        ("R09", [118, 99]), ("R12", [77])):
        for dep in deps:
            require((expected[alias], dep, alias + " の研究範囲") in scoped,
                    f"{alias}: missing scoped dependency")
    for edge in ((75, 119, "R06: 仮説分岐との統合時のみ"),
                 (120, 115, "R10: 潜在表現との統合時のみ"),
                 (121, 101, "R11: 技能統合時のみ")):
        require(edge in scoped, "roadmap: missing integration condition")


def validate(root, data):
    expected = set("schema_version baseline_commit architecture hypotheses claims experiments acceptance paper_mapping".split())
    if type(data) is not dict:
        raise ValueError("registry: wrong fields; expected a JSON object at the root")
    actual = set(data)
    if actual != expected:
        missing = ", ".join(sorted(expected - actual)) or "none"
        raise ValueError(f"registry: wrong fields; missing required keys: {missing}; "
                         f"unexpected key count: {len(actual - expected)}")
    require(type(data["schema_version"]) is int and data["schema_version"] == 2, "unsupported schema")
    sha(data["baseline_commit"], "baseline_commit")
    a = indexed(data["architecture"], "id", "A-", "architecture")
    h = indexed(data["hypotheses"], "id", "H-", "hypotheses")
    e = indexed(data["experiments"], "id", "E-", "experiments")
    c = indexed(data["claims"], "id", "LS-", "claims")
    acc = indexed(data["acceptance"], "component", "A-", "acceptance")
    maps = indexed(data["paper_mapping"], "claim", "LS-", "paper_mapping")
    require(set(acc) == set(a), "acceptance coverage mismatch")
    require(set(maps) == set(c), "paper mapping coverage mismatch")
    for k, row in a.items():
        fields(row, "id status scope issues depends_on", k)
        require(row["status"] in ("PROPOSED", "EXECUTED", "ACCEPTED"), f"{k}: bad component status")
        string(row["scope"], k)
        issues(row["issues"], k)
        refs(row["depends_on"], a, k)
    visiting, done = set(), set()
    def visit(k):
        require(k not in visiting, f"dependency cycle: {k}")
        if k not in done:
            visiting.add(k)
            for dep in a[k]["depends_on"]:
                visit(dep)
            visiting.remove(k)
            done.add(k)
    for k in a:
        visit(k)
    check_decision_claims(c)
    result_evidence = set()
    seen_reports = set()
    seen_report_versions = set()
    require(set(REQUIRED_DECISIONS) <= set(e), "missing required decision evidence")
    for k, row in e.items():
        fields(row, "id path blob_sha snapshot scope kind artifacts decision", k)
        sha(row["blob_sha"], k)
        sha(row["snapshot"], k)
        string(row["scope"], k)
        report = local_file(root, row["path"])
        require(report.suffix == ".md", f"{k}: expected Markdown evidence")
        require(report not in seen_reports, f"{k}: duplicate evidence report")
        seen_reports.add(report)
        require(blob_sha(report) == row["blob_sha"], f"{k}: evidence blob changed")
        require(row["kind"] in ("RESULT_REPORT", "PLAN"), f"{k}: invalid evidence kind")
        artifacts = row["artifacts"]
        require(type(artifacts) is list, f"{k}: invalid artifacts")
        require(bool(artifacts) == (row["kind"] == "RESULT_REPORT"), f"{k}: plan/result artifact mismatch")
        if row["kind"] == "RESULT_REPORT":
            result_evidence.add(k)
        report_text = report.read_text(encoding="utf-8")
        seen_artifacts = set()
        for item in artifacts:
            fields(item, "path blob_sha execution_commit version_source", k)
            path = local_file(root, item["path"])
            require(path.is_relative_to((root / "results").resolve()), f"{k}: artifact outside results")
            require(path not in seen_artifacts, f"{k}: duplicate artifact")
            seen_artifacts.add(path)
            sha(item["blob_sha"], k)
            require(blob_sha(path) == item["blob_sha"], f"{k}: result artifact blob changed: {item['path']}")
            source = item["version_source"]
            version = item["execution_commit"]
            require(source in ("RESULT_HEAD", "REPORT", "UNRECORDED"), f"{k}: invalid version source")
            if source == "UNRECORDED":
                require(version is None, f"{k}: unrecorded version must be null")
            else:
                sha(version, k)
                if source == "RESULT_HEAD":
                    require(path.suffix == ".json", f"{k}: RESULT_HEAD requires JSON")
                    recorded = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
                    require(type(recorded) is dict and recorded.get("head") == version, f"{k}: result execution head mismatch")
                else:
                    key = (k, item["path"])
                    require(REPORT_EXECUTIONS.get(key) == (row["path"], version),
                            f"{k}: artifact execution contract mismatch: {item['path']}")
                    check_report_execution(report_text, version, k)
                    seen_report_versions.add(key)
        decision = row["decision"]
        if k in REQUIRED_DECISIONS:
            require(decision == REQUIRED_DECISIONS[k], f"{k}: required decision binding mismatch")
        if decision is not None:
            fields(decision, "hypothesis artifact_path", k)
            refs([decision["hypothesis"]], h, k)
            hypothesis = h[decision["hypothesis"]]
            require(k in hypothesis["evidence"], f"{k}: decision not cited by hypothesis")
            require(row["kind"] == "RESULT_REPORT", f"{k}: plan cannot contain an experimental decision")
            require(any(item["path"] == decision["artifact_path"] for item in artifacts), f"{k}: decision artifact is not pinned")
            decision_file = local_file(root, decision["artifact_path"])
            require(decision_file.suffix == ".json", f"{k}: decision must be JSON")
            record = json.loads(decision_file.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
            require(type(record) is dict and record.get("status") in ("SUPPORTED", "REFUTED", "UNRESOLVED"), f"{k}: unknown experimental decision")
            require(record["status"] == hypothesis["status"], f"{k}: experimental decision contradicts hypothesis")
    require(seen_report_versions == set(REPORT_EXECUTIONS), "missing required REPORT execution binding")
    for name in ("VROWS", "ADMIT", "DELTA"):
        claim = c.get("LS-" + name, {})
        hypothesis = h.get("H-" + name, {})
        require(claim.get("hypothesis") == "H-" + name
                and claim.get("evidence") == hypothesis.get("evidence") == ["E-VROWS"]
                and hypothesis.get("component") == "A-VROWS"
                and acc.get("A-VROWS", {}).get("status") == "NOT_ADOPTED"
                and acc["A-VROWS"]["evidence"] == ["E-VROWS"], "versioned rows binding mismatch")
    require(e.get("E-HME", {}).get("kind") == "PLAN"
            and e["E-HME"]["path"] == "docs/hme.md"
            and a.get("A-HME", {}).get("status") == "PROPOSED"
            and {49, 56, 57, 69, 70, 94, 103, 104, 107, 108, 109, 110} <= set(a["A-HME"]["issues"]),
            "missing HME plan or dependencies")
    blocks = re.findall(r"^~~~json\n(.*?)^~~~$", local_file(root, "docs/hme.md").read_text(encoding="utf8"),
                        re.MULTILINE | re.DOTALL)
    require(len(blocks) == 1, "expected one HME plan")
    check_hme(json.loads(blocks[0], object_pairs_hook=unique_object), h, c)
    require(c.get("LS-ROWS", {}).get("hypothesis") == "H-ROWS"
            and c["LS-ROWS"]["evidence"] == ["E-ROWS"]
            and h.get("H-ROWS", {}).get("evidence") == ["E-ROWS"]
            and h["H-ROWS"]["component"] == "A-ROWS"
            and acc.get("A-ROWS", {}).get("status") == "NOT_ADOPTED"
            and acc["A-ROWS"]["evidence"] == ["E-ROWS"], "shared rows binding mismatch")
    for k, row in h.items():
        fields(row, "id component status scope issues evidence", k)
        refs([row["component"]], a, k)
        refs(row["evidence"], e, k)
        issues(row["issues"], k)
        string(row["scope"], k)
        require(row["status"] in ("SUPPORTED", "REFUTED", "UNRESOLVED"), f"{k}: bad hypothesis status")
        require(row["status"] == "UNRESOLVED" or bool(result_evidence.intersection(row["evidence"])), f"{k}: resolved without evidence")
        require(a[row["component"]]["status"] != "PROPOSED" or row["status"] == "UNRESOLVED", f"{k}: proposed component has resolved hypothesis")
    for k, row in c.items():
        fields(row, "id component hypothesis status statement issues evidence", k)
        refs([row["component"]], a, k)
        refs(row["evidence"], e, k)
        issues(row["issues"], k)
        string(row["statement"], k)
        status = row["status"]
        require(status in ("POLICY", "PROPOSED", "OBSERVED", "SUPPORTED", "REFUTED", "UNRESOLVED"), f"{k}: bad claim status")
        require(status not in ("OBSERVED", "SUPPORTED", "REFUTED") or bool(result_evidence.intersection(row["evidence"])), f"{k}: claim lacks evidence")
        require(a[row["component"]]["status"] != "PROPOSED" or status == "PROPOSED", f"{k}: proposed component represented as result")
        hyp = row["hypothesis"]
        if hyp is not None:
            refs([hyp], h, k)
            require(h[hyp]["component"] == row["component"], f"{k}: hypothesis component mismatch")
            expected = "UNRESOLVED" if status == "PROPOSED" else status
            require(expected == h[hyp]["status"], f"{k}: hypothesis status mismatch")
            require(set(h[hyp]["evidence"]) <= set(row["evidence"]), f"{k}: hypothesis evidence omitted")
        else:
            require(status not in ("SUPPORTED", "REFUTED", "UNRESOLVED"), f"{k}: hypothesis required")
    for k, row in acc.items():
        fields(row, "component status evidence scope", k)
        refs(row["evidence"], e, k)
        string(row["scope"], k)
        require(row["status"] in ("PENDING", "NOT_ADOPTED", "ACCEPTED"), f"{k}: bad acceptance status")
        require((row["status"] == "ACCEPTED") == (a[k]["status"] == "ACCEPTED"), f"{k}: acceptance status mismatch")
        require(row["status"] == "PENDING" or bool(result_evidence.intersection(row["evidence"])), f"{k}: decision lacks evidence")
        require(a[k]["status"] != "PROPOSED" or row["status"] == "PENDING", f"{k}: proposed component has adoption decision")
    check_stage_d_claim(c, h, e)
    check_phase5_acceptance(acc, c, e)
    paths = set()
    for k, row in maps.items():
        fields(row, "claim path anchor", k)
        require(row["anchor"] == k, f"{k}: anchor mismatch")
        p = local_file(root, row["path"])
        require(p.suffix == ".md", f"{k}: expected Markdown")
        paths.add(p)
        text = p.read_text(encoding="utf-8")
        marker = f'<a id="{k}"></a>\n### {k} — {c[k]["status"]}\n\n{c[k]["statement"]}\n'
        require(text.count(marker) == 1, f"{k}: missing, stale or duplicate paper mapping")
    for p in paths:
        actual = re.findall(r'<a id="(LS-[A-Z0-9-]+)"></a>', p.read_text(encoding="utf-8"))
        expected = [k for k, row in maps.items() if local_file(root, row["path"]) == p]
        require(sorted(actual) == sorted(expected), f"{p}: unmapped or duplicate claim anchor")

    _check_metadata(root, data)


def _load_json(path, label):
    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
    except json.JSONDecodeError as error:
        raise ValueError(f"{label}: invalid JSON at line {error.lineno}, column {error.colno}") from None


def _check_metadata(root, data):
    def metadata(label):
        return _load_json(local_file(root, label), label)

    check_roadmap(metadata("research/roadmap.json"), data,
                  metadata("research/issue_relationships.json"))


def load(root):
    return _load_json(root / REGISTRY, REGISTRY)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    try:
        data = load(args.root)
        validate(args.root, data)
        check_development_evidence(args.root)
    except (ValueError, TypeError, KeyError, OSError, RecursionError) as error:
        print(f"research registry FAIL: {error}", file=sys.stderr)
        return 1
    count = sum(len(row["artifacts"]) for row in data["experiments"])
    print(f"research registry PASS: {len(data['claims'])} mapped claims, {len(data['experiments'])} pinned evidence documents, {count} pinned result artifacts")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
