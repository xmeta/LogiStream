"""True/false answers for the isolated unary benchmark, with no closed-world negation.

An answer is given only when a proof of the queried literal (TRUE) or of its
explicit complement (FALSE) verifies on every case split. Otherwise the result
is an abstention. Nothing here enters the live ledger.
"""
import re

from logistream.core.semantic_core import Snapshot
from logistream.experiments.branch_transfer import compile_branches
from logistream.experiments.unary_transfer import Unsupported, prove

STOP = {"a", "an", "not", "or", "no", "and", "every", "each", "only", "is", "are", "some", "all",
        "most", "many", "few", "none", "nothing", "everything", "something", "if", "then"}


def _query(query):
    match = re.fullmatch(r"True or false: ([A-Z][a-z]+|[0-9]+) is (not )?((?:an? )?[A-Za-z][A-Za-z -]*)\.", query)
    if not match:
        raise Unsupported("goal")
    return match[1], bool(match[2]), match[3]


def _token(phrase):
    """One lower-case token per noun phrase or adjective: hyphens and spaces are joined."""
    words = phrase.lower().split(" ")
    token = "".join(words).replace("-", "")
    if not re.fullmatch(r"[a-z]+", token) or STOP.intersection(words):
        raise Unsupported("term")
    return token


def _entity(who):
    """Numerals become a letters-only name so the G2 entity pattern still applies."""
    return who if who.isalpha() else "Num" + "".join("abcdefghij"[int(d)] for d in who)


def _plural_rule(word):
    """G4 fallback: -ies -> -y, sibilant or -us + es -> drop es, other -s -> drop s."""
    if word.endswith("ies"):
        return word[:-3] + "y"
    if re.search(r"(?:ch|sh|x|ss|z|us)es$", word):
        return word[:-2]
    return word[:-1] if word.endswith("s") else word


def _singular(word, vocabulary, subject):
    """Map a plural to a singular seen in the same question; subjects fall back to a rule."""
    if word in vocabulary:
        return word
    if word.endswith("puses"):
        return word[:-2]
    candidates = []
    if word.endswith("ies"):
        candidates.append(word[:-3] + "y")
    if word.endswith("es"):
        candidates.append(word[:-2])
    if word.endswith("s"):
        candidates.append(word[:-1])
    for candidate in candidates:
        if candidate in vocabulary:
            return candidate
    if subject:
        return candidates[0] if candidates else word
    return word


SINGULAR = re.compile(r"(?:Every|Each) (.+?) is (not )?(an? )?(.+)")
PLURAL = re.compile(r"(.+?) are (not )?(an? )?(.+)")


def normalize(question, who, version="g3", goal=None):
    """G3: rewrite the question into G2 surface forms.

    Each noun phrase or adjective becomes one token (spaces and hyphens joined),
    numerals as the entity get a letters-only name, and "Xs are [not] Y" becomes
    "Every x is [not] [a] y". A plural predicate is singularised, and then
    treated as a noun, only when that singular occurs as a noun elsewhere in the
    same question. No external lexicon is used.

    G4 (added after the first trial, see docs/external-truth.md) also adds the
    singularised plural subjects and the queried noun to that vocabulary, and
    singularises subjects with `_plural_rule` instead of the first candidate.
    """
    if version not in ("g3", "g4"):
        raise ValueError("unknown grammar")
    if not question.endswith("."):
        raise Unsupported("frame")
    sentences = question[:-1].split(". ")
    name = _entity(who)
    parsed, vocabulary = [], set()
    for s in sentences:
        if s.startswith(who + " is "):
            rest = s[len(who) + 4:]
            m = re.fullmatch(r"(not )?(an? )?(.+)", rest)
            parsed.append(("fact", None, m[1], m[2], _token(m[3])))
            if m[2]:
                vocabulary.add(parsed[-1][4])
        elif m := SINGULAR.fullmatch(s):
            subject = _token(m[1])
            vocabulary.add(subject)
            parsed.append(("every", subject, m[2], m[3], _token(m[4])))
            if m[3]:
                vocabulary.add(parsed[-1][4])
        elif (m := PLURAL.fullmatch(s)) and m[1] != who:
            parsed.append(("plural", _token(m[1]), m[2], m[3], _token(m[4])))
        else:
            raise Unsupported("sentence")
    if version == "g4":
        for i, (kind, subject, negative, article, word) in enumerate(parsed):
            if kind == "plural" and subject not in vocabulary:
                known = _singular(subject, vocabulary, False)
                singular = known if known != subject else _plural_rule(subject)
                parsed[i] = (kind, singular, negative, article, word)
                vocabulary.add(singular)
        if goal is not None:
            vocabulary.add(goal)
    out = []
    for kind, subject, negative, article, word in parsed:
        if kind == "plural":
            subject = _singular(subject, vocabulary, True)
            noun = _singular(word, vocabulary, False)
            article = "a " if article or noun != word or word in vocabulary else ""
            word = noun
        phrase = f"{negative or ''}{article or ''}{word}"
        out.append(f"{name} is {phrase}" if kind == "fact" else f"Every {subject} is {phrase}")
    return ". ".join(out) + "."


def compile_truth(question, query, expanded):
    """Return (branches, positive targets, complement targets).

    expanded is False (G2), True or "g3" (G3), or "g4" (G4).
    """
    who, negative, prop = _query(query)
    if expanded:
        article = re.match(r"an? ", prop)
        token = _token(prop[article.end() if article else 0:])
        version = "g4" if expanded == "g4" else "g3"
        question = normalize(question, who, version, token if article else None)
        prop = (article[0] if article else "") + token
        who = _entity(who)
    elif not re.fullmatch(r"(?:an? )?[a-z]+", prop) or not who.isalpha():
        raise Unsupported("term")
    literal = ("not " if negative else "") + prop
    complement = ("" if negative else "not ") + prop
    branches, yes = compile_branches(question, f"Prove: {who} is {literal}.")
    again, no = compile_branches(question, f"Prove: {who} is {complement}.")
    if [b.facts for b in again] != [b.facts for b in branches]:
        raise ValueError("unstable compilation")
    return branches, yes, no


def answer(branches, yes, no, mode):
    """TRUE / FALSE only with verified proofs on every branch; CONFLICT if both verify."""
    verdicts, nodes = [], 0
    for snap in branches:
        current = Snapshot(0, snap.facts, snap.rules)
        a, pa = prove(current, yes, mode)
        b, pb = prove(current, no, mode)
        nodes += sum(map(len, pa)) + sum(map(len, pb))
        verdicts.append((a == "VERIFIED", b == "VERIFIED"))
    if any(a and b for a, b in verdicts):
        return "CONFLICT", nodes
    if all(a for a, _ in verdicts):
        return "TRUE", nodes
    if all(b for _, b in verdicts):
        return "FALSE", nodes
    return "ABSTAIN", nodes
