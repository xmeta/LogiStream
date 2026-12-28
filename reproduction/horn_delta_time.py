"""Local timing companion to horn_delta. No oracle or stream generation in timed runs."""
import json
import platform
from time import perf_counter_ns

from reproduction.horn_delta import MODES, Session, datasets


def run(cases, mode):
    total = 0
    for rules, goal, initial, steps in cases:
        session = Session(rules, goal, initial, mode)
        for edits, _ in steps:
            status, _, ticks, _ = session.ask(edits, 2048)
            if status == "UNKNOWN":
                raise ValueError("timings require full coverage")
            total += ticks
    return total


def measure(cases):
    totals = {mode: run(cases, mode) for mode in MODES}
    elapsed = {mode: [] for mode in MODES}
    # Rotate the first mode and then reverse each order for a second round.
    for reverse in (False, True):
        for i in range(len(MODES)):
            order = MODES[i:] + MODES[:i]
            for mode in reversed(order) if reverse else order:
                start = perf_counter_ns()
                result = run(cases, mode)
                elapsed[mode].append(perf_counter_ns() - start)
                if result != totals[mode]:
                    raise ValueError("inconsistent work")
    return dict(cap=2048, python=platform.python_version(), machine=platform.machine(),
                ticks=totals, elapsed_ns=elapsed)


if __name__ == "__main__":
    for name, cases in datasets():
        print(json.dumps(dict(case=name, **measure(cases))))
