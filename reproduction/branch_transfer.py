"""Paired external trial. Never call a model with reference proofs."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import platform
import sys
from time import perf_counter_ns
from zipfile import ZipFile

from logistream.core.semantic_core import Snapshot, verify
from logistream.experiments.branch_transfer import compile_branches
from logistream.experiments.unary_transfer import Unsupported, compile_case, prove
from reproduction.external_transfer import DIGEST, FILES, MODES
from reproduction.learning_pilot import git

PANELS = ("4hop_ProofsOnly", "2hop_ProofsOnly_4shot_5testhops", "1hop_OrElim_4proofwidth",
          "1hop_OOD_OrElim_3proofwidth", "2hop_OOD_Composed", "4hop_OOD_Composed")
DEV = ("1hop_AndElim", "2hop_AndIntro", "2hop_AndElim")


def evaluate(question, query, expanded):
    start = perf_counter_ns()
    try:
        if expanded:
            branches, targets = compile_branches(question, query)
        else:
            snap, targets = compile_case(question, query)
            branches = [snap]
    except Unsupported as error:
        return dict(reason=str(error), compile_ns=perf_counter_ns()-start)
    row = dict(compile_ns=perf_counter_ns()-start, branches=len(branches), goals=len(targets),
               rules=len(branches[0].rules), reason=None)
    scan_status = []
    for mode in MODES:
        elapsed = nodes = verified = stale = 0
        for index, snap in enumerate(branches):
            start = perf_counter_ns()
            current = Snapshot(0, snap.facts, snap.rules)
            status, proofs = prove(current, targets, mode)
            elapsed += perf_counter_ns() - start
            if mode == "scan":
                scan_status.append(status)
            elif status != scan_status[index]:
                raise ValueError("branch status disagreement")
            if status == "VERIFIED":
                verified += 1
                nodes += sum(map(len, proofs))
            after = Snapshot(1, frozenset(), snap.rules)
            if prove(after, targets, mode)[0] != "NONDERIVED":
                raise ValueError("withdrawal violation")
            stale += sum(verify(after, current.identity, q, proof, 192)
                         for q, proof in zip(targets, proofs))
        row[mode] = dict(verified=verified, nodes=nodes, stale=stale, ns=elapsed)
    return row


def accepted(row):
    if row["reason"] is not None:
        return False
    if not 1 <= row["branches"] <= 16 or not 1 <= row["goals"] <= 8:
        raise ValueError("invalid size")
    if row["scan"]["verified"] != row["demand"]["verified"]:
        raise ValueError("strategy disagreement")
    for mode in MODES:
        r = row[mode]
        if (r["stale"] or type(r["verified"]) is not int or not 0 <= r["verified"] <= row["branches"]
                or r["nodes"] < r["verified"] * row["goals"]):
            raise ValueError("invalid proof result")
    return row["scan"]["verified"] == row["branches"]


def summarize(rows):
    if [(r["panel"], r["index"]) for r in rows] != [(p, i) for p in PANELS for i in range(100)]:
        raise ValueError("incomplete panel")
    totals = Counter()
    for row in rows:
        if type(row["reference"]) is not bool or type(row["overlap"]) is not bool:
            raise ValueError("invalid scoring flags")
        base, expanded = (accepted(row[key]) for key in ("base", "expanded"))
        totals["total"] += 1
        totals["overlap"] += row["overlap"]
        totals["unscorable"] += not row["reference"]
        totals["base"] += base and row["reference"]
        totals["expanded"] += expanded and row["reference"]
        totals["lost"] += base and not expanded and row["reference"]
        totals["unconfirmed"] += expanded and not row["reference"]
    return dict(totals)


def cases(archive, name):
    data = json.loads(archive.read(name + "_random_noadj.json"))
    for record in data.values():
        yield record["test_example"]


def run(source, path):
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    if source.stat().st_size != 5431791 or sha256(source.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("wrong benchmark")
    rows = []
    with ZipFile(source) as archive:
        seen = {(t["question"], t["query"]) for p in FILES + DEV for t in cases(archive, p)}
        for panel in PANELS:
            for i, test in enumerate(cases(archive, panel)):
                question, query = test["question"], test["query"]
                base = evaluate(question, query, False)
                expanded = evaluate(question, query, True)
                last = test["chain_of_thought"][-1]
                reference = query.startswith("Prove: ") and (last == query[7:] or
                            (last.startswith("Since ") and last.endswith(", " + query[7:])))
                rows.append(dict(panel=panel, index=i, reference=reference,
                                 overlap=(question, query) in seen, base=base, expanded=expanded))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as f:
        json.dump(dict(head=git("rev-parse", "HEAD"), python=sys.version, cpu=platform.processor(),
                       digest=DIGEST, rows=rows), f, allow_nan=False)
    print(summarize(rows))
    for panel in PANELS:
        print(panel, Counter((accepted(r["base"]), accepted(r["expanded"]), r["reference"])
                             for r in rows if r["panel"] == panel))


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
