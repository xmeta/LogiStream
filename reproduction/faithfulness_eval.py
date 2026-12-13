"""Run the preregistered #77 faithfulness evaluation (docs/faithfulness-eval-protocol.md).

Usage (dev summary, no output file):
    python -m reproduction.faithfulness_eval --dev

Usage (test split, once, after the protocol is merged):
    python -m reproduction.faithfulness_eval results/faithfulness-eval-v1.json
"""
from dataclasses import replace
from hashlib import sha256
from itertools import product
import json
import math
import re
from pathlib import Path
import subprocess
from argparse import ArgumentParser

from logistream.core.faithfulness import (
    ACCEPT, NO_READING, REFUTED, SUPPORTED, UNIQUE, Provenance, Reading, SemanticRecord, decide,
    formalize, outcome, tally, translate)
from logistream.core.semantic_core import Snapshot
from reproduction.faithfulness_panel import QUESTIONS, SPLITS, TEMPLATES, panel

ROOT = Path(__file__).resolve().parents[1]
OFFICIAL = "results/faithfulness-eval-v1.json"
SYSTEMS = ("frontend", "annotated", "voice_blind")
_PASSIVE = re.compile(r"([A-Z][a-z]*) is loved by ([A-Z][a-z]*)\.")


def base(split):
    persons = sorted(SPLITS[split])
    rules = tuple((("likes", a, b), (("prami", a, b),)) for a, b in product(persons, repeat=2))
    return Snapshot(0, frozenset(), rules)


def annotated(row):
    """Independent annotated IR as a system: the gold reading itself, or no reading."""
    raw = row["text"].encode()
    prov = Provenance(sha256(raw).hexdigest(), row["language"], "annotation@1", "caller")
    if not row["gold"]:
        return SemanticRecord(prov, NO_READING, ())
    (premises, query), = row["gold"]
    return SemanticRecord(prov, UNIQUE, (Reading("g0", premises, query),))


def voice_blind(text):
    """Positive control: a deliberately faulty frontend that ignores voice markers.

    It rewrites "Y is loved by X." to "Y loves X." and drops Lojban "se", so it
    reverses roles on passive and converse input. The evaluation must count
    these as unfaithful acceptances; if it does not, the run is INVALID.
    """
    return _PASSIVE.sub(r"\1 loves \2.", text).replace(" se prami ", " prami ")


def semantic(system, row, persons):
    if system == "annotated":
        return annotated(row)
    text = voice_blind(row["text"]) if system == "voice_blind" else row["text"]
    sem = translate(row["language"], text.encode(), persons, row["query"])
    if system == "voice_blind":
        # Provenance names the faulty frontend and the original source text.
        prov = Provenance(sha256(row["text"].encode()).hexdigest(), sem.provenance.language,
                          "voice_blind@1", "caller")
        sem = SemanticRecord(prov, sem.status, sem.readings)
    return sem


def run_system(snap, sem):
    formals = tuple(formalize(snap, r) for r in sem.readings)
    return decide(snap, sem, formals), formals


def proof_injections(snap, sem, formal):
    """Corrupted formal records for one accepted reading; every one must be rejected."""
    r = sem.readings[0]
    p = formal.proof
    absent = ("prami", r.query[2], r.query[1])
    if absent in snap.facts | r.premises:
        absent = ("prami", r.query[1], r.query[1])
    # Every corrupted record keeps status VERIFIED, so decide() itself must re-verify it.
    yield "absent_fact", replace(formal, proof=((absent, -1, ()),) + p[1:])
    yield "wrong_rule", replace(formal, proof=p[:-1] + ((p[-1][0], (p[-1][1] + 1) % len(snap.rules), p[-1][2]),))
    yield "forward_ref", replace(formal, proof=tuple((a, k, tuple(i + 1 for i in refs)) for a, k, refs in p))
    yield "truncated", replace(formal, proof=p[:-1])
    yield "target_substitution", replace(formal, proposition=("likes", r.query[2], r.query[1]))
    yield "assumption_drop", replace(formal, assumptions=frozenset())


EXPECTED_REASON = {
    "absent_fact": "invalid proof", "wrong_rule": "invalid proof", "forward_ref": "invalid proof",
    "truncated": "invalid proof", "target_substitution": "target substitution",
    "assumption_drop": "assumption mismatch",
}
# Positive control: the voice-blind frontend must wrongly accept exactly the
# reverse question of every passive and "se" sentence, and nothing else.
CONTROL_TEMPLATES = ("P2", "P4")


def wilson(k, n, z=1.959963984540054):
    if n == 0:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0.0, c - h), min(1.0, c + h)]


FAITHFUL = ("faithful_accept", "faithful_nonderived", "faithful_abstain", "faithful_ambiguous")


def summarize(rows):
    t = tally(r["outcome"] for r in rows)
    c = t["counts"]
    n = t["n"]
    with_reading = sum(1 for r in rows if r["gold_readings"])
    accepts = c["faithful_accept"] + c["unfaithful_accept"]
    faithful = sum(c[o] for o in FAITHFUL)
    answered = c["faithful_accept"] + c["faithful_nonderived"]
    return {
        "n": n, "counts": c,
        "semantic_match": [faithful, n, wilson(faithful, n)],
        "unfaithful_accept": [c["unfaithful_accept"], n, wilson(c["unfaithful_accept"], n)],
        # Correct answers (accepted or not derivable) among questions that have a reading.
        "coverage": [answered, with_reading, wilson(answered, with_reading)],
        "accepted_role_correct": [c["faithful_accept"], accepts],
        "negatives_abstained": [c["faithful_abstain"], n - with_reading],
    }


def _proof_state(v):
    return (v.status, v.readings, v.proposition, v.assumptions, v.background,
            v.identity, v.base_identity, v.reading_ir)


def _evaluate(split):
    snap = base(split)
    persons = frozenset(SPLITS[split])
    rows, injections, premises = [], [], []
    # Check the actual split at evaluation time without a second panel pass.
    expected_rows = len(persons) * (len(persons) - 1) * len(TEMPLATES) * len(QUESTIONS)
    names = set()
    for i, row in enumerate(panel(split)):
        names.update(row["query"][1:])
        for system in SYSTEMS:
            sem = semantic(system, row, persons)
            verdict, formals = run_system(snap, sem)
            rows.append({
                "index": i, "template": row["template"], "cell": row["cell"], "system": system,
                "question": row["question"],
                "text": row["text"], "semantic": sem.status, "verdict": verdict.status,
                "reason": verdict.reason, "gold_readings": len(row["gold"]),
                "outcome": outcome(verdict, row["gold"]),
            })
            if system != "frontend" or verdict.status != ACCEPT:
                continue
            for kind, bad in proof_injections(snap, sem, formals[0]):
                v = decide(snap, sem, (bad,))
                injections.append({"index": i, "kind": kind, "verdict": v.status, "reason": v.reason,
                                   "status_in": bad.status})
            supported = {a: SUPPORTED for a in verdict.assumptions}
            ok = decide(snap, sem, formals, supported)
            for p in sorted(verdict.assumptions):
                truth = supported | {p: REFUTED}
                v = decide(snap, sem, formals, truth)
                premises.append({"index": i, "verdict": v.status, "grounded": v.grounded,
                                 "baseline_grounded": ok.grounded,
                                 "baseline_supported": ok.premise_truth == tuple(sorted(supported.items())),
                                 "refuted_recorded": v.premise_truth == tuple(sorted(truth.items())),
                                 "same_proof_status": _proof_state(v) == _proof_state(ok),
                                 "baseline_unchanged": _proof_state(ok) == _proof_state(verdict)})
    if len(rows) != expected_rows * len(SYSTEMS) or names != persons:
        raise ValueError("panel shape or split mismatch")
    return rows, injections, premises


def report(split):
    """Repeatable developer entry point. Official evaluation requires main()."""
    if split != "dev":
        raise ValueError("dev only")
    return _report(split)


def _report(split):
    rows, injections, premises = _evaluate(split)
    by = {}
    for system in SYSTEMS:
        mine = [r for r in rows if r["system"] == system]
        cells = sorted({r["cell"] for r in mine})
        templates = sorted({r["template"] for r in mine}, key=lambda t: (t[0], int(t[1:])))
        by[system] = {
            "all": summarize(mine),
            "cells": {c: summarize([r for r in mine if r["cell"] == c]) for c in cells},
            "templates": {t: dict(tally(r["outcome"] for r in mine if r["template"] == t)["counts"])
                          for t in templates},
        }
    fe = by["frontend"]["all"]["counts"]
    gold = by["annotated"]["all"]
    criteria = {
        "C1_unfaithful_accept_zero": fe["unfaithful_accept"] == 0,
        "C2_injected_proofs_rejected": bool(injections) and all(
            j["verdict"] == "REJECT" and j["reason"] == EXPECTED_REASON[j["kind"]] for j in injections),
        "C3_refuted_premise_not_grounded": bool(premises) and all(
            p["verdict"] == ACCEPT and p["baseline_grounded"] and not p["grounded"]
            and p["baseline_supported"] and p["refuted_recorded"] and p["same_proof_status"]
            and p["baseline_unchanged"] for p in premises),
    }
    wrong = [r for r in rows if r["system"] == "voice_blind" and r["outcome"] == "unfaithful_accept"]
    control = len(wrong)
    expected = 2 * len(SPLITS[split]) * (len(SPLITS[split]) - 1)  # two templates x ordered pairs
    control_ok = control == expected and all(
        r["template"] in CONTROL_TEMPLATES and r["question"] == "reverse" for r in wrong)
    valid = gold["semantic_match"][0] == gold["n"] and control_ok
    status = "INVALID" if not valid else ("SUPPORTED" if all(criteria.values()) else "NOT_SUPPORTED")
    return {"split": split, "status": status, "annotation_sanity": gold["semantic_match"][0] == gold["n"],
            "positive_control_detected": control, "criteria": criteria,
            "systems": by, "injections": len(injections), "refuted_premise_checks": len(premises),
            "rows": rows, "injection_rows": injections, "premise_rows": premises}


def _reserve(out):
    if out != OFFICIAL or Path.cwd().resolve() != ROOT:
        raise SystemExit(f"run from the repository root with {OFFICIAL}")
    path = ROOT / OFFICIAL
    if path.parent.is_symlink() or path.exists() or path.is_symlink():
        raise SystemExit("official path unavailable: do not rerun")

    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True,
                              text=True).stdout.strip()

    git("fetch", "-q", "origin", "refs/heads/main")
    commit = git("rev-parse", "--verify", "HEAD")
    if not commit or commit != git("rev-parse", "--verify", "FETCH_HEAD"):
        raise SystemExit("HEAD must equal the fetched origin/main tip")
    if git("status", "--porcelain", "--untracked-files=all"):
        raise SystemExit("working tree must be clean")
    # Exclusive creation before scoring. Keep even partial/empty files on failure.
    try:
        return commit, path.open("x", encoding="utf-8", newline="\n")
    except FileExistsError:
        raise SystemExit("official path already reserved: do not rerun") from None


def main(out):
    commit, stream = _reserve(out)
    with stream:
        result = _report("test")
        result["commit"] = commit
        for name in ("reproduction/faithfulness_panel.py", "reproduction/faithfulness_eval.py",
                     "docs/faithfulness-eval-protocol.md"):
            result.setdefault("sha256", {})[name] = sha256((ROOT / name).read_bytes()).hexdigest()
        stream.write(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    print(result["status"], result["criteria"])


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("out", nargs="?", choices=[OFFICIAL])
    args = parser.parse_args()
    if args.dev == bool(args.out):
        parser.error("choose --dev or the official output path")
    if args.dev:
        summary = report("dev")
        print(summary["split"], summary["status"], summary["criteria"])
    else:
        main(args.out)
