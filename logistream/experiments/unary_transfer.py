"""Isolated positive unary fragment for the pinned synthetic benchmark.

A unary membership is encoded as likes(entity, property) solely to reuse
the binary ground checker. These snapshots never enter the live ledger.
"""
import re

from logistream.core.demand_core import Index
from logistream.core.semantic_core import Snapshot, derive, verify


class Unsupported(ValueError):
    """Unsupported input is an abstention, never a negative label."""


def properties(text, plural=False):
    parts = text.replace(", and ", " and ").replace(", ", " and ").split(" and ")
    if not 1 <= len(parts) <= 8:
        raise Unsupported("width")
    result = []
    for part in parts:
        match = re.fullmatch(r"(?:an? )?([a-z]+)", part)
        if not match or match[1] in {"a", "an", "not", "or", "no", "and", "every", "only"}:
            raise Unsupported("property")
        name = match[1]
        if plural and name.endswith("puses"):
            name = name[:-2]
        elif name.endswith("puses"):
            raise Unsupported("number")
        result.append(name)
    return tuple(result)


def compile_case(question, query):
    if (type(question) is not str or type(query) is not str or not question.endswith(".")
            or len(question.encode()) + len(query.encode()) > 8192):
        raise Unsupported("frame")
    goal = re.fullmatch(r"Prove: ([A-Z][a-z]+) is ([a-z ,]+)\.", query)
    if not goal:
        raise Unsupported("goal")
    who = goal[1]
    if who in {"Everything", "Every", "Each", "Nothing", "Someone", "Something"}:
        raise Unsupported("entity")

    def ground(attributes):
        return tuple(("likes", who.lower(), p) for p in attributes)

    targets = ground(properties(goal[2]))
    sentences = question[:-1].split(". ")
    if len(sentences) > 64:
        raise Unsupported("sentences")
    facts, rules = set(), []
    for sentence in sentences:
        if sentence.startswith(who + " is "):
            facts.update(ground(properties(sentence[len(who) + 4:])))
            continue
        if match := re.fullmatch(r"Everything that is (.+) is (.+)", sentence):
            body = ground(properties(match[1]))
            heads = ground(properties(match[2]))
        elif match := re.fullmatch(r"(?:Each|Every) ([a-z]+) is (.+)", sentence):
            body = ground(properties(match[1]))
            heads = ground(properties(match[2]))
        elif match := re.fullmatch(r"([A-Z][a-z]+puses) are (.+)", sentence):
            body = ground(properties(match[1].lower(), plural=True))
            heads = ground(properties(match[2], plural=True))
        else:
            raise Unsupported("sentence")
        rules.extend((head, body) for head in heads)
    if len(facts) > 64 or len(rules) > 128:
        raise Unsupported("capacity")
    return Snapshot(0, frozenset(facts), tuple(rules)), targets


def prove(snapshot, targets, mode):
    """A conjunction requires every root to verify against this exact snapshot."""
    if not targets or mode not in ("scan", "demand"):
        raise ValueError("empty goal or unknown strategy")
    if mode == "scan":
        nodes, seen = derive(snapshot)
    else:
        index = Index(snapshot)
    proofs = []
    for target in targets:
        if mode == "scan":
            if target not in seen:
                return "NONDERIVED", ()
            proof = nodes[:seen[target]+1]
        else:
            status, proof, _ = index.evaluate(target, max_rules=128)
            if status != "PROVED":
                return status, ()
        if not verify(snapshot, snapshot.identity, target, proof, max_nodes=192):
            return "UNKNOWN", ()
        proofs.append(proof)
    return "VERIFIED", tuple(proofs)
