"""S3 (#127): reading enumeration, an independent checker, and budgeted search.

The checker parses the surface text only. It decides (1) grammar: a gap is
filled by a person overtly mentioned in an earlier sentence and never by the
other argument of the same clause, and (2) consistency: no asserted atom is a
trusted negative constraint. Ranking only orders candidates; every reported
reading passed the checker, and the verdict comes from faithfulness.decide.
"""
from dataclasses import dataclass
from hashlib import sha256
from itertools import product

import numpy as np

from logistream.core.faithfulness import (
    AMBIGUOUS, NO_READING, UNIQUE, Provenance, Reading, SemanticRecord, decide, formalize, outcome)
from logistream.core.semantic_core import Snapshot

VERB = "愛している"
FRONTEND = "s3-context@1"
GAP_KINDS = ("zsubj", "zobj", "anaobj", "anasubj")


def parse(text):
    """Return (overt atoms, gaps, mentions per sentence). Raises ValueError otherwise."""
    if type(text) is not str or not text.endswith(" 。"):
        raise ValueError("text")
    overt, gaps, mentions = [], [], []
    for i, sentence in enumerate(text[:-2].split(" 。 ")):
        w = sentence.split(" ")
        if len(w) == 5 and w[1] in ("は", "が") and w[3] == "を" and w[4] == VERB and "その人" not in (w[0], w[2]):
            overt.append(("prami", w[0], w[2]))
            mentions.append((w[0], w[2]))
        elif len(w) == 3 and w[1] == "を" and w[2] == VERB:
            gaps.append(dict(sentence=i, kind="zsubj", slot="subj", co_arg=w[0]))
            mentions.append((w[0],))
        elif len(w) == 3 and w[1] in ("は", "が") and w[2] == VERB:
            gaps.append(dict(sentence=i, kind="zobj", slot="obj", co_arg=w[0]))
            mentions.append((w[0],))
        elif len(w) == 5 and w[1] in ("は", "が") and w[2] == "その人" and w[3] == "を" and w[4] == VERB:
            gaps.append(dict(sentence=i, kind="anaobj", slot="obj", co_arg=w[0]))
            mentions.append((w[0],))
        elif len(w) == 5 and w[0] == "その人" and w[1] in ("は", "が") and w[3] == "を" and w[4] == VERB:
            gaps.append(dict(sentence=i, kind="anasubj", slot="subj", co_arg=w[2]))
            mentions.append((w[2],))
        else:
            raise ValueError("unsupported sentence")
    for g in gaps:
        seen = []
        for m in mentions[:g["sentence"]]:
            seen.extend(p for p in m if p not in seen)
        g["candidates"] = tuple(p for p in seen if p != g["co_arg"])
        g["features"] = _features(g, mentions)
    return frozenset(overt), gaps, mentions


def _features(gap, mentions):
    """Per-candidate surface features: previous same-role overt argument, recency rank,
    sentence distance, first-sentence topic. Used for ordering only."""
    prev = mentions[gap["sentence"] - 1]
    order = []
    for m in mentions[:gap["sentence"]]:
        for p in m:
            if p in order:
                order.remove(p)
            order.append(p)
    recency = {p: len(order) - 1 - i for i, p in enumerate(order)}
    last = {}
    for i, m in enumerate(mentions[:gap["sentence"]]):
        for p in m:
            last[p] = i
    feats = {}
    for p in gap["candidates"]:
        same_role = (gap["kind"] == "zsubj" and len(prev) == 2 and prev[0] == p) or \
                    (gap["kind"] == "zobj" and len(prev) == 2 and prev[1] == p)
        feats[p] = (1.0, float(same_role), float(recency[p] == 0), float(recency[p]),
                    float(gap["sentence"] - last[p]), float(p == mentions[0][0]))
    return feats


def atom(gap, person):
    return ("prami", person, gap["co_arg"]) if gap["slot"] == "subj" else ("prami", gap["co_arg"], person)


def space(gaps):
    return tuple(product(*(g["candidates"] for g in gaps)))


class Checker:
    """Counts one call per reading checked against the trusted constraints."""
    def __init__(self, overt, gaps, constraints):
        self.overt, self.gaps, self.constraints, self.calls = overt, gaps, constraints, 0

    def premises(self, choice):
        return self.overt | {atom(g, p) for g, p in zip(self.gaps, choice)}

    def __call__(self, choice):
        self.calls += 1
        return not (self.premises(choice) & self.constraints)


# Orderings. Each returns the reading space in the order it will be checked.
def heuristic_rank(gap, p):
    """Rule order: same-role previous argument (zero pronouns), then recency."""
    f = gap["features"][p]
    zero = gap["kind"] in ("zsubj", "zobj")
    return (-(f[1] if zero else 0.0), f[3], p)


def rule_order(gaps):
    ranks = [{p: i for i, p in enumerate(sorted(g["candidates"], key=lambda p, g=g: heuristic_rank(g, p)))}
             for g in gaps]
    return sorted(space(gaps), key=lambda c: (sum(r[p] for r, p in zip(ranks, c)), c))


@dataclass
class Ranker:
    """Logistic model over per-candidate features.

    A reading's score is fixed as the sum of its gaps' logits (not log-probabilities).
    """
    weights: np.ndarray

    def order(self, gaps):
        logit = [{p: float(np.dot(self.weights, g["features"][p])) for p in g["candidates"]} for g in gaps]
        return sorted(space(gaps), key=lambda c: (-sum(l[p] for l, p in zip(logit, c)), c))


# 「その人 は Y を …」: its gaps are left out of the ranker's training labels. The
# features do not encode the gap kind and the sentences still occur in training
# discourses, so this is a held-out label set, not an unseen construction.
HELD_OUT_KIND = "anasubj"


def train_ranker(items, steps=500, lr=0.5, l2=1e-3):
    """Deterministic full-batch gradient descent from zero weights on train items.

    Label of a gap candidate: 1 if no trusted constraint blocks its atom.
    Gaps of HELD_OUT_KIND are left out of the labels (see HELD_OUT_KIND).
    """
    x, y = [], []
    for it in items:
        overt, gaps, _ = parse(it["text"])
        for g in gaps:
            if g["kind"] == HELD_OUT_KIND:
                continue
            for p in g["candidates"]:
                x.append(g["features"][p])
                y.append(0.0 if atom(g, p) in it["constraints"] else 1.0)
    x, y = np.array(x), np.array(y)
    w = np.zeros(x.shape[1])
    scale = np.maximum(np.abs(x).max(axis=0), 1.0)
    xs = x / scale
    for _ in range(steps):
        p = 1.0 / (1.0 + np.exp(-xs @ w))
        w -= lr * (xs.T @ (p - y) / len(y) + l2 * w)
    return Ranker(w / scale)


def base_snapshot(persons):
    rules = tuple((("likes", a, b), (("prami", a, b),)) for a, b in product(sorted(persons), repeat=2))
    return Snapshot(0, frozenset(), rules)


def _record(text, status, readings):
    prov = Provenance(sha256(text.encode()).hexdigest(), "japanese", FRONTEND, "caller")
    return SemanticRecord(prov, status, tuple(readings))


def run(it, method, budget, base, ranker=None):
    """One discourse, one method, one budget (None = unbounded). Returns a row.

    strict:  fill each gap with its first rule choice, check once, accept if it
             passes (does not certify uniqueness; expected to collapse ambiguity).
    rule / learned: check readings in rule or ranker order; stop at two
             survivors (AMBIGUOUS); UNIQUE or NO_READING only after the whole
             space is checked; otherwise abstain for budget.
    full:    check the whole space, no early stop, no budget.
    """
    overt, gaps, _ = parse(it["text"])
    check = Checker(overt, gaps, it["constraints"])
    query = it["query"]
    if method == "strict":
        order = rule_order(gaps)[:1]
    elif method == "rule":
        order = rule_order(gaps)
    elif method == "learned":
        order = ranker.order(gaps)
    elif method == "full":
        order, budget = space(gaps), None
    else:
        raise ValueError("method")
    survivors, complete = [], True
    for i, choice in enumerate(order):
        if budget is not None and check.calls >= budget:
            complete = False
            break
        if check(choice):
            premises = check.premises(choice)
            # Two gap assignments that assert the same atoms are one reading.
            if premises not in survivors:
                survivors.append(premises)
            if method in ("rule", "learned") and len(survivors) == 2:
                complete = i == len(order) - 1
                break
    if method == "strict":
        status = UNIQUE if survivors else NO_READING
    elif len(survivors) >= 2:
        status = AMBIGUOUS
    elif not complete:
        status = "BUDGET"
    else:
        status = UNIQUE if survivors else NO_READING
    row = dict(method=method, budget=budget, calls=check.calls, space=len(space(gaps)),
               held_out=any(g["kind"] == HELD_OUT_KIND for g in gaps),
               gold=len(it["gold"]), status=status)
    if status == "BUDGET":
        row["outcome"] = "budget_abstain"
        row["verdict"] = None
    elif status == AMBIGUOUS and not complete:
        # Early stop: two checked readings prove ambiguity, but they are only a
        # subset of the allowed readings. Not passed to decide/outcome, whose
        # AMBIGUOUS verdict and `common` assume the full set.
        allowed = {prem for prem, _ in it["gold"]}
        ok = len(it["gold"]) >= 2 and all(prem in allowed for prem in survivors)
        row["outcome"] = "ambiguous_partial" if ok else "unfaithful_ambiguous_partial"
        row["verdict"] = AMBIGUOUS
    else:
        readings = [Reading(f"r{i}", prem, query) for i, prem in enumerate(survivors)]
        sem = _record(it["text"], status, readings)
        v = decide(base, sem, tuple(formalize(base, r) for r in readings))
        row["verdict"] = v.status
        row["outcome"] = outcome(v, it["gold"])
    row["ambiguity_detected"] = status == AMBIGUOUS and len(it["gold"]) >= 2
    row["resolved"] = row["outcome"] in ("faithful_accept", "faithful_nonderived", "faithful_abstain",
                                         "faithful_ambiguous", "ambiguous_partial")
    return row


def check_scope(it):
    """Semantic-layer checker for 「全員 が Y を 愛さなかった」. Returns surviving readings."""
    words = it["text"][:-2].split(" 。 ")
    domain = tuple(s.split(" ")[0] for s in words[:-1])
    last = words[-1].split(" ")
    if last[:2] != ["全員", "が"] or last[3:] != ["を", "愛さなかった"] or \
            any(s.split(" ")[1:] != ["は", "来た"] for s in words[:-1]):
        raise ValueError("unsupported scope discourse")
    target = last[2]
    lovers = {p for p in domain if ("prami", p, target) in it["facts"]}
    out = set()
    if not lovers:
        out.add("ALL_NOT")
    if len(lovers) < len(domain):
        out.add("NOT_ALL")
    return frozenset(out)
