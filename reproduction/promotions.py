"""Check the reviews that may turn a development finding into a limited claim.

A review records five conditions. Passing them allows an OBSERVED claim about
the recorded conditions. It never decides a hypothesis or adopts a component.
"""
from reproduction.verify_research_registry import (
    blob_sha, fields, indexed, local_file, require, sha, string)

PROMOTIONS = "research/promotions.json"
CONDITIONS = {
    "recompute": "保存結果からの再集計",
    "rerun": "別担当による再実行",
    "counterexamples": "反例の併記",
    "scope": "範囲を限った主張文",
    "paper": "論文の対応箇所",
}
DECISIONS = {"PROMOTED": "限定成果へ昇格", "DEFERRED": "見送り"}


def check_reviews(root, data, findings):
    """Return {finding ID: review}; findings is {ID: record}."""
    fields(data, "schema_version reviews", "promotions")
    require(type(data["schema_version"]) is int and data["schema_version"] == 1, "promotions: unsupported schema")
    require(type(data["reviews"]) is list, "promotions: reviews must be a list")
    reviews = indexed(data["reviews"], "finding", "F-", "promotions") if data["reviews"] else {}
    for k, row in reviews.items():
        label = f"{k} promotion"
        fields(row, "finding pins decision statement claim conditions reason next", label)
        require(k in findings, f"{label}: unknown finding")
        finding = findings[k]
        # Everything the review read or ran; a change to any of it needs a new review.
        reviewed = {finding["report"]["path"]: finding["report"]["blob_sha"], **finding["results"]}
        for name in [*finding["tests"], *finding["implementation"]]:
            reviewed[name] = blob_sha(local_file(root, name))
        require(type(row["pins"]) is dict, f"{label}: pins must be an object")
        stale = sorted(name for name in reviewed.keys() | row["pins"].keys() if reviewed.get(name) != row["pins"].get(name))
        require(not stale, f"{label}: changed after this review; review it again: {', '.join(stale)}")
        require(type(row["decision"]) is str and row["decision"] in DECISIONS, f"{label}: unknown decision")
        for name in ("statement", "reason", "next"):
            string(row[name], f"{label} {name}")
        fields(row["conditions"], " ".join(CONDITIONS), f"{label} conditions")
        for name, item in row["conditions"].items():
            extra = {"recompute": " command test results", "rerun": " author by commit environment"}.get(name, "")
            fields(item, "met note" + extra, f"{label} {name}")
            require(type(item["met"]) is bool, f"{label} {name}: met must be true or false")
            string(item["note"], f"{label} {name}")
        recompute, rerun = row["conditions"]["recompute"], row["conditions"]["rerun"]
        if recompute["met"]:
            string(recompute["command"], f"{label} recompute")
            require(type(recompute["test"]) is str and recompute["test"] in finding["tests"],
                    f"{label} recompute: test must be one of the finding's tests")
            text = local_file(root, recompute["test"]).read_text(encoding="utf-8")
            require(type(recompute["results"]) is list and bool(recompute["results"]),
                    f"{label} recompute: saved results required")
            for name in recompute["results"]:
                require(type(name) is str and name in finding["results"], f"{label} recompute: not a result of this finding: {name}")
                require(name in text, f"{label} recompute: {recompute['test']} does not read {name}")
        if rerun["met"]:
            for name in ("author", "by", "environment"):
                string(rerun[name], f"{label} rerun {name}")
            sha(rerun["commit"], f"{label} rerun")
            require(rerun["by"].strip().casefold() != rerun["author"].strip().casefold(),
                    f"{label} rerun: the author cannot be the second party")
        unmet = [name for name, item in row["conditions"].items() if not item["met"]]
        if row["decision"] == "PROMOTED":
            require(not unmet, f"{label}: conditions not met: {', '.join(unmet)}")
            string(row["claim"], f"{label} claim")
        else:
            require(bool(unmet), f"{label}: a deferral must name an unmet condition")
            require(row["claim"] is None, f"{label}: a deferred finding has no claim")
    return reviews


def check_stages(root, documents, findings, reviews, registry):
    """Refuse registry records that skip a stage; documents is {path: [area, kind]}."""
    # The name and the finding count too, so changing the catalogued kind is not enough.
    development = {path for path, entry in documents.items() if entry[1] == "DEV"}
    development |= {row["report"]["path"] for row in findings.values()}
    owners = {}
    for row in findings.values():
        for name in row["results"]:
            owners.setdefault(name, set()).add(row["report"]["path"])
    promoted = {findings[k]["report"]["path"]: (k, row) for k, row in reviews.items() if row["decision"] == "PROMOTED"}
    claims = {row["id"]: row for row in registry["claims"]}
    limited = {}
    for row in registry["experiments"]:
        path = row["path"]
        for name in [path] + [a["path"] for a in row["artifacts"]]:
            # docs/./x.md and docs//x.md name the same file but would not match below.
            require(local_file(root, name).relative_to(root.resolve()).as_posix() == name,
                    f"{row['id']}: write the path in its plain form: {name}")
        for a in row["artifacts"]:
            require(a["path"] not in owners or path in owners[a["path"]],
                    f"{row['id']}: {a['path']} belongs to a development finding; cite its own reviewed report")
        if path in development or path.endswith("-dev.md"):
            require(path in promoted, f"{row['id']}: {path} is a development report without a promotion review")
            require(row["decision"] is None, f"{row['id']}: a promoted finding cannot decide a hypothesis")
            limited[row["id"]] = path
    for k, row in promoted.values():
        claim = claims.get(row["claim"])
        require(claim is not None, f"{k} promotion: claim {row['claim']} is not in the registry")
        require(claim["statement"] == row["statement"], f"{k} promotion: the claim differs from the reviewed statement")
        require([limited.get(e) for e in claim["evidence"]] == [findings[k]["report"]["path"]],
                f"{k} promotion: the claim must cite only the reviewed report")
        for name, pin in findings[k]["results"].items():
            require(any(a["path"] == name and a["blob_sha"] == pin for e in registry["experiments"]
                        if e["path"] == findings[k]["report"]["path"] for a in e["artifacts"]),
                    f"{k} promotion: the registry evidence omits {name}")
    reviewed = {row["claim"] for _, row in promoted.values()}
    for row in claims.values():
        if limited.keys() & set(row["evidence"]):
            require(row["id"] in reviewed and row["status"] == "OBSERVED" and row["hypothesis"] is None,
                    f"{row['id']}: a development report supports only its reviewed OBSERVED claim")
    for group, name in (("hypotheses", "id"), ("acceptance", "component")):
        for row in registry[group]:
            require(not limited.keys() & set(row["evidence"]),
                    f"{row[name]}: a development report cannot support a hypothesis decision or adoption")
    return set(promoted)
