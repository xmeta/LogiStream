"""Bounded explicit case splits for the isolated unary benchmark."""
from itertools import product
from math import prod
import re

from logistream.core.semantic_core import Snapshot
from logistream.experiments.unary_transfer import Unsupported, properties


def _terms(text, plural=False):
    """Return connective and signed literals. No mixed scope or implied negation."""
    if " and " in text and " or " in text:
        raise Unsupported("mixed scope")
    op = "or" if " or " in text else "and"
    if "," in text and f" {op} " not in text:
        raise Unsupported("missing connective")
    raw = text.replace(f", {op} ", f" {op} ").replace(", ", f" {op} ").split(f" {op} ")
    if len(raw) > 8:
        raise Unsupported("width")
    literals = []
    for item in raw:
        negative = item.startswith("not ")
        term = item.removeprefix("not ")
        if not re.fullmatch(r"(?:an? )?[a-z]+", term):
            raise Unsupported("term")
        name, = properties(term, plural)
        literals.append(("neg_" if negative else "pos_") + name)
    return op, literals


def compile_branches(question, query):
    if (type(question) is not str or type(query) is not str or not question.endswith(".")
            or len(question.encode()) + len(query.encode()) > 8192):
        raise Unsupported("frame")
    match = re.fullmatch(r"Prove: ([A-Z][a-z]+) is ([a-z ,]+)\.", query)
    if not match or match[1] in {"Everything", "Every", "Each", "Someone", "Something", "Nothing"}:
        raise Unsupported("goal")
    who = match[1]

    def clauses(text, plural=False):
        op, names = _terms(text, plural)
        atoms = tuple(("likes", who.lower(), name) for name in names)
        return [(a,) for a in atoms] if op == "or" else [atoms]

    def conjunction(text, plural=False):
        groups = clauses(text, plural)
        if len(groups) != 1:
            raise Unsupported("disjunctive conclusion")
        return groups[0]

    targets = conjunction(match[2])
    sentences = question[:-1].split(". ")
    if len(sentences) > 64:
        raise Unsupported("sentences")
    choices, rules = [], []
    for sentence in sentences:
        if sentence.startswith(who + " is "):
            choices.append(clauses(sentence[len(who)+4:]))
            continue
        if rule := re.fullmatch(r"Everything that is (.+) is (.+)", sentence):
            bodies, heads = clauses(rule[1]), conjunction(rule[2])
        elif rule := re.fullmatch(r"(?:Each|Every) ([a-z]+) is (.+)", sentence):
            bodies, heads = clauses(rule[1]), conjunction(rule[2])
        elif rule := re.fullmatch(r"([A-Z][a-z]+puses) are (.+)", sentence):
            bodies, heads = clauses(rule[1].lower(), True), conjunction(rule[2], True)
        else:
            raise Unsupported("sentence")
        rules.extend(product(heads, bodies))
        if len(rules) > 128:
            raise Unsupported("rules")
    if prod(map(len, choices)) > 16:
        raise Unsupported("branches")
    snapshots = []
    for branch in product(*choices):
        facts = frozenset(atom for group in branch for atom in group)
        if len(facts) > 64:
            raise Unsupported("facts")
        snapshots.append(Snapshot(0, facts, tuple(rules)))
    return snapshots, targets
