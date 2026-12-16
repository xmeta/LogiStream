"""Controlled-Japanese discourses with gaps for S3 (#127).

Gold readings are computed here from the structured template (which person
fills each gap, which negative constraints the ledger holds), never by parsing
the surface text. The checker in logistream/experiments/s3_context.py parses
the text instead, so agreement between the two is evidence, not a tautology of
shared code.

Sentence forms (tokens separated by spaces, sentence ends with 。):
  full     "X は Y を 愛している"   (or が for a non-topic subject)
  zsubj    "Y を 愛している"        zero subject
  zobj     "X は 愛している"        zero object
  anaobj   "X は その人 を 愛している"
  anasubj  "その人 は Y を 愛している"
  scope    "全員 が Y を 愛さなかった"  (scope cell only)
"""
from itertools import product
from random import Random

PERSONS = tuple(f"u{i}" for i in range(36))
VERB = "愛している"
# Disjoint person pools: a test discourse never names a train/dev person.
_POOL = list(PERSONS)
Random(12701).shuffle(_POOL)
GROUPS = {"train": tuple(_POOL[:16]), "dev": tuple(_POOL[16:24]), "test": tuple(_POOL[24:])}
# (split, cell) -> (discourse count, sentence counts, generator seed)
CELLS = {
    ("train", "id"): (1000, (2, 3), 12711),
    ("dev", "id"): (200, (2, 3), 12712),
    ("test", "id"): (600, (2, 3), 12713),
    ("test", "length"): (400, (4,), 12714),
    # Stress cell outside the 2-4 sentence scope of #127: three overt context
    # sentences with fresh people, then three gap sentences, so the reading
    # space can exceed the checker budget.
    ("dev", "load"): (100, (6,), 12717),
    ("test", "load"): (400, (6,), 12718),
    # Minimal pairs: the same final gap sentence after two contexts that each
    # leave one different antecedent; and the same sentence with the context
    # removed (no antecedent) or replaced by one that leaves two.
    ("dev", "pair"): (60, (2,), 12719),
    ("test", "pair"): (240, (2,), 12720),
    ("dev", "scope"): (100, (2, 3), 12715),
    ("test", "scope"): (300, (2, 3), 12716),
}
LEAD = {"id": 1, "length": 1, "load": 3}
# Probability that the ledger blocks a gap candidate. Candidates preferred by
# the topic/recency heuristic are blocked less often: a fixed synthetic
# assumption that the context usually supports the continuous reading.
P_BLOCK_PREFERRED, P_BLOCK_OTHER = 0.2, 0.6


def _preferred(kind, history):
    """The heuristic's first choice, from structured history (not text)."""
    if kind == "zsubj":
        return history[-1]["osubj"]  # previous overt subject (topic continuity)
    if kind == "zobj":
        return history[-1]["oobj"]   # previous overt object
    return history[-1]["mentions"][-1]  # その人: most recent overt mention


def _candidates(kind, history, co_arg):
    """Grammar: an earlier-mentioned person, never the same clause's other argument."""
    seen = []
    for s in history:
        for p in s["mentions"]:
            if p not in seen:
                seen.append(p)
    return tuple(p for p in seen if p != co_arg)


def discourse(rng, people, sentences, lead=1):
    """One gap discourse. Returns the structured history and gaps.

    The first `lead` sentences are overt with fresh people (the first one
    topic-marked). With lead > 1 every later sentence has a gap.
    """
    fresh = rng.sample(people, 2 * lead)
    history = []
    for i in range(lead):
        a, b = fresh[2 * i], fresh[2 * i + 1]
        history.append(dict(kind="full", osubj=a, oobj=b, mentions=[a, b],
                            text=f"{a} {'は' if i == 0 else 'が'} {b} を {VERB}"))
    gaps = []
    kinds = ("zsubj", "zobj", "anaobj", "anasubj") + (("full",) if lead == 1 else ())
    for _ in range(sentences - lead):
        kind = rng.choice(kinds)
        mentioned = {p for s in history for p in s["mentions"]}
        fresh = [p for p in people if p not in mentioned]
        other = rng.choice(fresh) if fresh and rng.random() < 0.5 else rng.choice(sorted(mentioned))
        if kind == "full":
            subj = rng.choice(sorted(mentioned))
            obj = rng.choice([p for p in people if p != subj])
            history.append(dict(kind=kind, osubj=subj, oobj=obj, mentions=[subj, obj],
                                text=f"{subj} が {obj} を {VERB}"))
            continue
        slot = "subj" if kind in ("zsubj", "anasubj") else "obj"
        cands = _candidates(kind, history, other)
        if not cands:  # nothing reachable: fall back to a full sentence
            obj = rng.choice([p for p in people if p != other])
            history.append(dict(kind="full", osubj=other, oobj=obj, mentions=[other, obj],
                                text=f"{other} が {obj} を {VERB}"))
            continue
        pref = _preferred(kind, history)
        gaps.append(dict(sentence=len(history), kind=kind, slot=slot, co_arg=other,
                         candidates=cands, preferred=pref if pref in cands else None))
        text = {"zsubj": f"{other} を {VERB}", "zobj": f"{other} は {VERB}",
                "anaobj": f"{other} は その人 を {VERB}",
                "anasubj": f"その人 は {other} を {VERB}"}[kind]
        # A gap sentence adds only its overt argument to the mention record.
        history.append(dict(kind=kind, osubj=None if slot == "subj" else other,
                            oobj=None if slot == "obj" else other, mentions=[other], text=text))
    return history, gaps


def _atom(gap, person):
    return ("prami", person, gap["co_arg"]) if gap["slot"] == "subj" else ("prami", gap["co_arg"], person)


def gold(history, gaps, constraints, query):
    """Allowed readings by definition: every gap filled by a grammatical candidate,
    no asserted atom contradicting a trusted negative constraint."""
    overt = frozenset(("prami", s["osubj"], s["oobj"]) for s in history if s["kind"] == "full")
    out = set()
    for choice in product(*(g["candidates"] for g in gaps)):
        atoms = overt | {_atom(g, p) for g, p in zip(gaps, choice)}
        if not atoms & constraints:
            out.add((frozenset(atoms), query))
    return frozenset(out)


def item(rng, people, sentences, lead=1):
    while True:
        history, gaps = discourse(rng, people, sentences, lead)
        if gaps:
            break
    constraints = set()
    for g in gaps:
        for p in g["candidates"]:
            if rng.random() < (P_BLOCK_PREFERRED if p == g["preferred"] else P_BLOCK_OTHER):
                constraints.add(_atom(g, p))
    overt = {("prami", s["osubj"], s["oobj"]) for s in history if s["kind"] == "full"}
    constraints -= overt  # the ledger never contradicts an overt statement
    last = gaps[-1]
    q = _atom(last, rng.choice(last["candidates"]))
    query = ("likes", q[1], q[2])
    constraints = frozenset(constraints)
    return dict(text=" 。 ".join(s["text"] for s in history) + " 。",
                constraints=constraints, query=query,
                gold=gold(history, gaps, constraints, query),
                space=len(list(product(*(g["candidates"] for g in gaps)))),
                gaps=len(gaps), sentences=sentences)


def scope_item(rng, people, sentences):
    """「全員 が Y を 愛さなかった」 after a context that fixes the domain.

    Readings: ALL_NOT (nobody in the domain loves Y) and NOT_ALL (someone does
    not). The ledger holds positive facts about the domain; gold keeps a reading
    unless those facts contradict it. Negation is outside the positive Horn
    contract, so this cell is checked at the semantic layer only.
    """
    domain = rng.sample(people, sentences)
    target = rng.choice([p for p in people if p not in domain])
    text = " 。 ".join(f"{p} は 来た" for p in domain) + f" 。 全員 が {target} を 愛さなかった 。"
    lovers = frozenset(p for p in domain if rng.random() < 0.3)
    facts = frozenset(("prami", p, target) for p in lovers)
    readings = set()
    if not lovers:
        readings.add("ALL_NOT")
    if len(lovers) < len(domain):
        readings.add("NOT_ALL")
    return dict(text=text, facts=facts, domain=tuple(domain), target=target,
                gold=frozenset(readings), space=2, sentences=sentences + 1)


PAIR_VARIANTS = ("context_a", "context_b", "no_context", "two_antecedents")


def _gap_item(lines, gap_text, co_arg, candidates, query, variant, group):
    """One discourse with a single final zero-subject gap; gold from `candidates`."""
    text = " 。 ".join(lines + [gap_text]) + " 。"
    overt = frozenset(("prami", l.split(" ")[0], l.split(" ")[2]) for l in lines)
    readings = frozenset((overt | {("prami", p, co_arg)}, query) for p in candidates)
    return dict(text=text, constraints=frozenset(), query=query, gold=readings,
                space=len(candidates), gaps=1, sentences=len(lines) + 1,
                variant=variant, group=group)


def pair_group(rng, people, group):
    """Four discourses ending in the same sentence "d を 愛している" (zero subject).

    context_a "a は d を 愛している" leaves only a (d is the clause's other argument);
    context_b "b は d を 愛している" leaves only b; no_context leaves nobody;
    two_antecedents "a は b を 愛している" leaves a and b.
    """
    a, b, d = rng.sample(people, 3)
    gap = f"{d} を {VERB}"
    query = ("likes", a, d)
    return [
        _gap_item([f"{a} は {d} を {VERB}"], gap, d, (a,), query, "context_a", group),
        _gap_item([f"{b} は {d} を {VERB}"], gap, d, (b,), query, "context_b", group),
        _gap_item([], gap, d, (), query, "no_context", group),
        _gap_item([f"{a} は {b} を {VERB}"], gap, d, (a, b), query, "two_antecedents", group),
    ]


def _consumed(right):
    # A guard against generating the test split by accident, not access control:
    # it is duck-typed so the generator imports nothing from the checker side.
    # The one-time guarantee rests on the central tag (reproduction/s3_run_right.py).
    return (type(right).__name__ == "RunRight" and getattr(right, "consumed", False) is True
            and getattr(right, "experiment_id", None) == "s3-context-v1")


def panel(split, cell, right=None):
    """Discourses of one cell. The test split needs the consumed central run right."""
    if split == "test" and not _consumed(right):
        raise ValueError("S3 test cells need the consumed official run right")
    if split not in ("train", "dev", "test"):
        raise ValueError(f"unknown split {split!r}")
    n, lengths, seed = CELLS[(split, cell)]
    rng = Random(seed)
    people = list(GROUPS[split])
    if cell == "pair":
        return [it for g in range(n // len(PAIR_VARIANTS)) for it in pair_group(rng, people, g)]
    if cell == "scope":
        return [scope_item(rng, people, lengths[i % len(lengths)]) for i in range(n)]
    return [item(rng, people, lengths[i % len(lengths)], LEAD[cell]) for i in range(n)]
