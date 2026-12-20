"""#118 finite synthetic post-collation preflight; no learner or corpus."""
from copy import deepcopy
import json

# Independent hand-authored fixture: positional grid, roster and payload.
# Each slot is an un-packed two-position sequence. Weight values are
# exact IEEE-754 binary32 bit patterns, not values converted from floats.
_GRID = {
    "versions": ["fixture-tokenizer", "fixture-formatter", "fixture-collator", "fixture-objective"],
    "weight_dtype": "f32",
    "slots": [
        {"id": "s0", "input": [11, 12], "teacher": [21, 90],
         "position": [0, 1], "loss_from_input": [0, 1], "aux": [1],
         "attention": [[True, False], [True, True]], "ignore": [False, False],
         "loss_bits": [0x3f800000, 0x3f800000]},
        {"id": "s1", "input": [31, 0], "teacher": [41, 0],
         "position": [0, 1], "loss_from_input": [0, -1], "aux": [],
         "attention": [[True, False], [False, False]], "ignore": [False, True],
         "loss_bits": [0x3f800000, 0]},
    ],
}
# Only the one C1 teacher position accepts either a typed label or UNKNOWN.
_C1_LABELS = (91, 92)


def _wire(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _without_label(arm):
    other = deepcopy(arm)
    # Find by fixture id, never by received aux designation or received index.
    for row in other["slots"]:
        if row["id"] == "s0":
            row["teacher"][1] = 90
    return other


def compare(c0, c1):
    """Return (accept, boundary) for JSON-shaped synthetic snapshots."""
    try:
        if _wire(_without_label(c0)) != _wire(_without_label(c1)):
            return False, "arms"
        if _wire(c0) != _wire(_GRID):
            return False, "fixture"
        labels = c1["slots"][0]["teacher"]
        if type(labels[1]) is not int or labels[1] not in _C1_LABELS:
            return False, "label"
        if _wire(_without_label(c1)) != _wire(_GRID):
            return False, "fixture"
    except (IndexError, KeyError, TypeError, ValueError, RecursionError):
        return False, "invalid"
    return True, "matched"


def _fixture():
    """Hand-authored observations, separate from the expectation constant."""
    c0 = dict(versions=["fixture-tokenizer", "fixture-formatter", "fixture-collator", "fixture-objective"],
              weight_dtype="f32", slots=[
        dict(id="s0", input=[11, 12], teacher=[21, 90], position=[0, 1], loss_from_input=[0, 1],
             aux=[1], attention=[[True, False], [True, True]], ignore=[False, False],
             loss_bits=[1065353216, 1065353216]),
        dict(id="s1", input=[31, 0], teacher=[41, 0], position=[0, 1], loss_from_input=[0, -1],
             aux=[], attention=[[True, False], [False, False]], ignore=[False, True],
             loss_bits=[1065353216, 0]),
    ])
    c1 = deepcopy(c0)
    c1["slots"][0]["teacher"][1] = 91
    return c0, c1


def run():
    cases = {}
    def check(name, expected, mutate=lambda _a, _b: None):
        c0, c1 = _fixture()
        mutate(c0, c1)
        result = compare(c0, c1)
        if result != expected:
            raise AssertionError((name, result, expected))
        cases[name] = result[1]

    check("typed_aux_only", (True, "matched"))
    check("unknown_aux_only", (True, "matched"),
          lambda _, b: b["slots"][0]["teacher"].__setitem__(1, 92))
    for field, pos, value in (("input", 0, 999), ("teacher", 0, 999),
                               ("ignore", 1, True), ("loss_bits", 1, 0)):
        check("one_arm_" + field, (False, "arms"),
              lambda _, b: b["slots"][0][field].__setitem__(pos, value))
    check("common_reorder", (False, "fixture"), lambda a, b: [x["slots"].reverse() for x in (a, b)])
    check("common_drop", (False, "fixture"), lambda a, b: [x["slots"].pop() for x in (a, b)])
    check("common_ignore", (False, "fixture"),
          lambda a, b: [x["slots"][0]["ignore"].__setitem__(1, True) for x in (a, b)])
    return cases


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
