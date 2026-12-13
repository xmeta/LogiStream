"""PrOntoQA v1 true/false trial (#46). See docs/external-truth.md.

Reads the pinned model_outputs_v1.zip without extracting it and without running
benchmark code. Only the final test question and its query reach the solver.
The few-shot block, the expected chain of thought and the logged model output
are parsed separately for scoring and the published-baseline comparison.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import sys
from time import perf_counter_ns
from zipfile import ZipFile

from logistream.core.semantic_core import Snapshot, verify
from logistream.experiments.truth_transfer import answer, compile_truth
from logistream.experiments.unary_transfer import Unsupported, prove
from reproduction.external_transfer import MODES
from reproduction.learning_pilot import git

DIGEST = "a008e2ae8cade925e01adfe1d3a9b6ed59e2ca887689f37ea25e0fd8e85601dd"
SIZE = 11729361
PANELS = tuple(f"gpt_textdavinci002_{h}hop{o}" for o in ("", "_falseontology", "_trueontology")
               for h in (1, 3, 5))
# Trial 2 (G4): unused preorder logs of the same model, fixed before they were read.
FOLLOWUP = tuple(f"gpt_textdavinci002_{h}hop_preorder{o}" for o in ("", "_falseontology", "_trueontology")
                 for h in (3, 5))
DEV = tuple(f"gpt_textada001_1hop_preorder{o}" for o in ("", "_trueontology", "_falseontology"))
GRAMMARS = ("g2", "g3")
FOLLOWUP_GRAMMARS = ("g2", "g3", "g4")
TEST = re.compile(r"\nA:\n\nPredicted answer: ?(.*?)\n\nExpected answer: ([^\n]*)\n", re.S)


def label(text):
    match = re.search(r"(True|False)\s*$", text)
    return match[1] if match else None


def trials(archive, name):
    """Yield (question, query, gold, logged prediction) for each test trial in order."""
    # Some logs mix CRLF and LF line ends; normalise before parsing.
    text = archive.read(name + ".log").decode("utf-8").replace("\r\n", "\n")
    start = count = 0
    for match in TEST.finditer(text):
        count += 1
        # The test question is the last "Q: " line before the empty answer slot.
        block = text[start:match.start()]
        start = match.end()
        question = block[block.rindex("\nQ: ") + 4:] if "\nQ: " in block else block.removeprefix("Q: ")
        if "\n" in question:
            raise ValueError("unexpected question frame")
        context, sep, query = question.partition(" True or false: ")
        if not sep:
            raise ValueError("unexpected query frame")
        gold = label(match[2])
        if gold is None:
            raise ValueError("missing gold label")
        yield context, "True or false: " + query, gold, label(match[1])
    if count != text.count("\nExpected answer: "):
        raise ValueError("unparsed trial")


def evaluate(question, query, expanded):
    start = perf_counter_ns()
    try:
        branches, yes, no = compile_truth(question, query, expanded)
    except Unsupported as error:
        return dict(reason=str(error), compile_ns=perf_counter_ns() - start)
    row = dict(compile_ns=perf_counter_ns() - start, branches=len(branches),
               rules=len(branches[0].rules), reason=None)
    for mode in MODES:
        start = perf_counter_ns()
        verdict, nodes = answer(branches, yes, no, mode)
        row[mode] = dict(answer=verdict, nodes=nodes, ns=perf_counter_ns() - start)
    if row["scan"]["answer"] != row["demand"]["answer"]:
        raise ValueError("strategy disagreement")
    stale = 0
    for snap in branches:
        current = Snapshot(0, snap.facts, snap.rules)
        after = Snapshot(1, frozenset(), snap.rules)
        for targets in (yes, no):
            status, proofs = prove(current, targets, "scan")
            if prove(after, targets, "scan")[0] != "NONDERIVED":
                raise ValueError("withdrawal violation")
            stale += sum(verify(after, current.identity, q, p, 192) for q, p in zip(targets, proofs))
    row["stale"] = stale
    return row


def outcome(row, gold):
    if row["reason"] is not None:
        return "unsupported"
    verdict = row["scan"]["answer"]
    if verdict in ("ABSTAIN", "CONFLICT"):
        return verdict.lower()
    return "correct" if verdict == gold.upper() else "wrong"


def summarize(rows, panels=PANELS, grammars=GRAMMARS):
    keys = [(r["panel"], r["index"]) for r in rows]
    if len(set(keys)) != len(keys) or {k[0] for k in keys} != set(panels):
        raise ValueError("incomplete panel")
    table = {}
    for panel in panels + ("all",):
        group = [r for r in rows if panel in ("all", r["panel"])]
        entry = dict(n=len(group), gold_false=sum(r["gold"] == "False" for r in group),
                     overlap=sum(r["overlap"] for r in group),
                     overlap_unordered=sum(r.get("overlap_unordered", False) for r in group))
        for grammar in grammars:
            counts = Counter(outcome(r[grammar], r["gold"]) for r in group)
            if any(r[grammar].get("stale") for r in group):
                raise ValueError("stale proof accepted")
            entry[grammar] = dict(counts)
            entry[grammar]["wrong_on_gold_false"] = sum(
                outcome(r[grammar], r["gold"]) == "wrong" and r["gold"] == "False" for r in group)
            if not counts["wrong"]:
                # Exact one-sided 95% upper bound for a binomial rate with zero events.
                entry[grammar]["wrong_rate_upper95"] = 1 - 0.05 ** (1 / len(group))
        entry["logged_model"] = dict(Counter(
            "correct" if r["logged"] == r["gold"] else "wrong" if r["logged"] else "no label"
            for r in group))
        table[panel] = entry
    return table


def unordered(question, query):
    """Same sentences in any order: catches preorder/random reorderings of one problem."""
    return frozenset(question[:-1].split(". ")), query


def run(source, path, followup=False):
    panels, grammars = (FOLLOWUP, FOLLOWUP_GRAMMARS) if followup else (PANELS, GRAMMARS)
    if git("status", "--porcelain"):
        raise ValueError("clean checkout required")
    raw = source.read_bytes()
    if len(raw) != SIZE or sha256(raw).hexdigest() != DIGEST:
        raise ValueError("wrong benchmark")
    rows = []
    with ZipFile(source) as archive:
        earlier = DEV + (PANELS if followup else ())
        seen = {(q, k) for name in earlier for q, k, _, _ in trials(archive, name)}
        loose = {unordered(q, k) for name in earlier for q, k, _, _ in trials(archive, name)}
        for panel in panels:
            for i, (question, query, gold, logged) in enumerate(trials(archive, panel)):
                row = dict(panel=panel, index=i, gold=gold, logged=logged,
                           overlap=(question, query) in seen,
                           overlap_unordered=unordered(question, query) in loose)
                for grammar in grammars:
                    row[grammar] = evaluate(question, query, {"g2": False, "g3": True, "g4": "g4"}[grammar])
                rows.append(row)
    table = summarize(rows, panels, grammars)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as f:
        json.dump(dict(head=git("rev-parse", "HEAD"), python=sys.version, cpu=platform.processor(),
                       digest=DIGEST, summary=table, rows=rows), f, allow_nan=False)
    print(json.dumps(table, indent=1))


def develop(source):
    """Dev-only report on the three ada-001 preorder logs; never reads PANELS."""
    with ZipFile(source) as archive:
        for name in DEV:
            counts = {g: Counter() for g in FOLLOWUP_GRAMMARS}
            reasons = Counter()
            for question, query, gold, _ in trials(archive, name):
                for grammar in FOLLOWUP_GRAMMARS:
                    row = evaluate(question, query, {"g2": False, "g3": True, "g4": "g4"}[grammar])
                    counts[grammar][outcome(row, gold)] += 1
                    if grammar == "g4" and row["reason"]:
                        reasons[row["reason"]] += 1
            print(name, {g: dict(c) for g, c in counts.items()}, dict(reasons))


if __name__ == "__main__":
    if sys.argv[1] == "--dev":
        develop(Path(sys.argv[2]))
    elif sys.argv[1] == "--followup":
        run(Path(sys.argv[2]), Path(sys.argv[3]), followup=True)
    else:
        run(Path(sys.argv[1]), Path(sys.argv[2]))
