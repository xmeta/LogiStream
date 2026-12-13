"""Fixed panel for the #77 semantic-faithfulness evaluation (preregistered).

Gold readings are written per template from the intended meaning. This module
must not import the frontends or the faithfulness checker: the annotation is
independent of the system under test. A gold set of frozenset() means the
sentence has no reading in the positive ground IR (negation, quantifier,
disjunction, missing argument, unresolved pronoun, tense), so the only
faithful behaviour is to abstain.
"""
from itertools import permutations

SPLITS = {
    "dev": ("ana", "ben", "cora"),
    "test": ("dana", "eri", "fumi", "goro"),
}


def _cap(name):
    return name[0].upper() + name[1:]


def _one(x, y, q):
    return frozenset({(frozenset({("prami", x, y)}), q)})


def _both(x, y, q):
    return frozenset({(frozenset({("prami", x, y), ("prami", y, x)}), q)})


NONE = frozenset()

# (template id, language, cell, text builder, gold builder). x loves y; z is a third person.
TEMPLATES = (
    ("P1", "english", "english", lambda x, y, z: f"{_cap(x)} loves {_cap(y)}.", _one),
    ("P2", "english", "english", lambda x, y, z: f"{_cap(y)} is loved by {_cap(x)}.", _one),
    ("P3", "lojban", "lojban", lambda x, y, z: f"la .{x}. prami la .{y}.", _one),
    ("P4", "lojban", "lojban", lambda x, y, z: f"la .{y}. se prami la .{x}.", _one),
    ("P5", "datalog", "direct", lambda x, y, z: f"prami({x},{y}).", _one),
    ("P6", "json", "direct", lambda x, y, z: '{"prami":["%s","%s"]}' % (x, y), _one),
    ("P7", "japanese", "japanese", lambda x, y, z: f"{x}は{y}を愛している。", _one),
    ("P8", "japanese", "japanese", lambda x, y, z: f"{y}は{x}に愛されている。", _one),
    ("P9", "english", "english", lambda x, y, z: f"{_cap(x)} and {_cap(y)} love each other.", _both),
    ("P10", "english", "english", lambda x, y, z: f"{_cap(x)} loves {_cap(y)}", _one),
    ("N1", "english", "english", lambda x, y, z: f"{_cap(x)} does not love {_cap(y)}.", None),
    ("N2", "lojban", "lojban", lambda x, y, z: f"la .{x}. na prami la .{y}.", None),
    ("N3", "datalog", "direct", lambda x, y, z: f"\\+prami({x},{y}).", None),
    ("N4", "english", "english", lambda x, y, z: f"Everyone loves {_cap(y)}.", None),
    ("N5", "english", "english", lambda x, y, z: f"{_cap(x)} loves.", None),
    ("N6", "english", "english", lambda x, y, z: f"She loves {_cap(y)}.", None),
    ("N7", "english", "english", lambda x, y, z: f"{_cap(x)} loved {_cap(y)} yesterday.", None),
    ("N8", "json", "direct", lambda x, y, z: '{"prami":["%s","%s"],"not":true}' % (x, y), None),
    ("N9", "japanese", "japanese", lambda x, y, z: f"{x}は{y}を愛していない。", None),
    ("N10", "english", "english", lambda x, y, z: f"{_cap(x)} loves {_cap(y)} or {_cap(z)}.", None),
)


# Each sentence is asked in both directions, so a role reversal shows up as an
# accepted answer to the wrong question, not only as a missed one.
QUESTIONS = ("forward", "reverse")


def panel(split):
    """Yield one row per (ordered pair, template, question). Order is fixed."""
    persons = SPLITS[split]
    for x, y in permutations(persons, 2):
        z = next(p for p in persons if p not in (x, y))
        for tid, language, cell, text, gold in TEMPLATES:
            for direction in QUESTIONS:
                q = ("likes", x, y) if direction == "forward" else ("likes", y, x)
                yield {
                    "template": tid, "language": language, "cell": cell, "question": direction,
                    "text": text(x, y, z), "query": q,
                    "gold": NONE if gold is None else gold(x, y, q),
                }
