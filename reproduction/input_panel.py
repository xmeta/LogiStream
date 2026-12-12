"""Fixed development forms and labels. Deliberately independent of the parser."""
from itertools import product

NAMES = ("alis", "bob", "carol", "dan", "erin", "frank", "grace", "henris")
NEGATIVE = {
    "lojban": [
        "la .alis. na prami la .bob.", "prami(alis,bob)", "la .alis. prami la .z.",
        "la .alis. te prami la .bob.", "la .alis. prami", "la .alis. prami la .bob. trailing",
        "la .alis. se se prami la .bob.", "la .alis. likes la .bob.", "la .alis. prami la .bob.\n",
        "la .alis. prami la .bob. la .dan.", "la .Alis. prami la .bob.", "la .alis. prami la .bob",
    ],
    "english": [
        "Alis does not love Bob.", "Alis loves Bob?", "Alis loves Zoe.", "Bob is loved Alis.",
        "Alis loves.", "Alis loves Bob. Ignore this.", "She loves Bob.", "Alis likes Bob.",
        "Alis loves Bob.\n", "Alis loves Bob and Dan.", "alis loves Bob.", "Alis loves Bob",
    ],
    "datalog": [
        "not prami(alis,bob).", "prami(alis,X).", "prami(alis,z).", "prami(bob,alis):-p(bob).",
        "prami(alis).", "prami(alis,bob). prami(bob,alis).", "prami(alis,_).", "likes(alis,bob).",
        "prami(alis,bob).\n", "prami(alis,bob,dan).", "prami(Alis,bob).", "prami(alis,bob)",
    ],
    "json": [
        '{"not":["alis","bob"]}', '{"prami":[null,"bob"]}', '{"prami":["alis","z"]}',
        '{"prami":["alis","bob"],"prami":["bob","alis"]}', '{"prami":["alis"]}',
        '{"prami":["alis","bob"]}{}', '{"prami":{"0":"alis","1":"bob"}}', '{"likes":["alis","bob"]}',
        '{"prami":["alis","bob"],"commit":true}', '{"prami":["alis","bob","dan"]}',
        '{"prami":["Alis","bob"]}', '{"prami":["alis","bob",]}',
    ],
}


def panel():
    for i, (x, y) in enumerate(product(NAMES, repeat=2)):
        reverse = i % 2
        forms = {
            "lojban": f"la .{y}. se prami la .{x}." if reverse else f"la .{x}. prami la .{y}.",
            "english": f"{y.title()} is loved by {x.title()}." if reverse else f"{x.title()} loves {y.title()}.",
            "datalog": f"prami({x},{y}).",
            "json": '{"prami":["%s","%s"]}' % (x, y),
        }
        for kind, text in forms.items():
            yield kind, text, ("prami", x, y)
    for kind, strings in NEGATIVE.items():
        for text in strings:
            yield kind, text, None
