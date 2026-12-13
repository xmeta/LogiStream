"""No downloads, extraction, or execution of benchmark code. See docs/external-transfer.md."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import platform
import sys
from time import perf_counter_ns
from zipfile import ZipFile

from logistream.core.semantic_core import Snapshot, verify
from logistream.experiments.unary_transfer import Unsupported, compile_case, prove
from reproduction.learning_pilot import git

DIGEST = "0becba04e1e1eb80593709c6a3db2a46badd5587a29587ffaeb68ed5068c9de9"
FILES = ("3hop_AndElim", "3hop_AndIntro", "2hop_AndIntro_4shot_5testhops",
         "1hop_ProofsOnly_5testhops", "3hop_Composed", "1hop_OrElim_3proofwidth")
MODES = ("scan", "demand")


def evaluate(question, query):
    start = perf_counter_ns()
    try:
        snap, targets = compile_case(question, query)
    except Unsupported as error:
        return dict(reason=str(error), compile_ns=perf_counter_ns()-start)
    row = dict(compile_ns=perf_counter_ns()-start, facts=len(snap.facts), rules=len(snap.rules),
               goals=len(targets), reason=None)
    for mode in MODES:
        # Recreate the snapshot to avoid charging identity construction to only one mode.
        start = perf_counter_ns()
        current = Snapshot(0, snap.facts, snap.rules)
        status, proofs = prove(current, targets, mode)
        elapsed = perf_counter_ns()-start
        after = Snapshot(1, frozenset(), snap.rules)
        withdrawn, _ = prove(after, targets, mode)
        stale = sum(verify(after, current.identity, q, proof, 192) for q, proof in zip(targets, proofs))
        row[mode] = dict(status=status, ns=elapsed, nodes=sum(map(len, proofs)),
                         checked=len(proofs), withdrawn=withdrawn, stale=stale)
    return row


def summary(rows):
    if [(r["file"], r["index"]) for r in rows] != [(p, i) for p in FILES for i in range(100)]:
        raise ValueError("incomplete panel")
    results = {}
    for name in FILES:
        group = [r for r in rows if r["file"] == name]
        metrics = Counter(n=len(group))
        for r in group:
            if r["reason"] is not None:
                metrics["unsupported"] += 1
                continue
            a, b = r["scan"], r["demand"]
            if a["status"] != b["status"]:
                raise ValueError("strategy disagreement")
            for mode in MODES:
                result = r[mode]
                if result["status"] not in ("VERIFIED", "NONDERIVED", "UNKNOWN"):
                    raise ValueError("invalid status")
                if result["withdrawn"] != "NONDERIVED" or result["stale"]:
                    raise ValueError("withdrawal violation")
                if result["status"] == "VERIFIED":
                    if not 0 < r["goals"] == result["checked"] or result["nodes"] < r["goals"]:
                        raise ValueError("unchecked root")
                    metrics[mode + "_nodes"] += result["nodes"]
            if a["status"] == "VERIFIED":
                metrics["verified"] += 1
            else:
                metrics["unproved"] += 1
        results[name] = dict(metrics)
    return results


def run(source, path):
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    if source.stat().st_size != 5431791 or sha256(source.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("wrong benchmark")
    rows = []
    with ZipFile(source) as archive:
        for name in FILES:
            records = json.loads(archive.read(name + "_random_noadj.json"))
            for i, item in enumerate(records.values()):
                test = item["test_example"]
                query = test["query"]
                row = evaluate(test["question"], query)
                # Only the scorer sees the reference proof. Require a positive target.
                chain = test.get("chain_of_thought")
                if not (chain and query.startswith("Prove: ") and chain[-1] == query[7:]):
                    row = dict(reason="unscorable reference", compile_ns=row["compile_ns"])
                rows.append(dict(file=name, index=i, **row))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as f:
        json.dump(dict(head=git("rev-parse", "HEAD"), python=sys.version, cpu=platform.processor(),
                       digest=DIGEST, rows=rows), f, allow_nan=False)
    print(summary(rows))
    print(Counter(r["reason"] for r in rows))


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
