"""#208 calibration only; no labels or evaluation split.

mixed (1/4): focus vs coverage diagnostic, not a density contrast.
matched (4/8): one or two identical four-query rounds per update, measuring
repeat demand, not distinct-key growth. Each round is three current subjects
and one previous focus. On day one the fourth is a current focus reread in
both arms. No partial rounds; no history before the first published batch.
"""
from datetime import date, timedelta
from hashlib import sha256

from logistream.core.gkr import Context, Fact, Query, Retraction, Rule

SEED = 208
START = date(2026, 6, 1)


def manifest(length=6, density=1, scope="local", *, mode="mixed"):
    if mode not in ("mixed", "matched"):
        raise ValueError("unknown calibration mode")
    sizes = (1, 4) if mode == "mixed" else (4, 8)
    if (type(length) is not int or length not in (6, 8)
            or type(density) is not int or density not in sizes
            or scope not in ("local", "global")):
        raise ValueError("unsupported calibration cell")
    return dict(schema="gkr-cal-v2", seed=SEED, mode=mode, length=length,
                density=density, scope=scope)


def stream(length=6, density=1, scope="local", *, mode="mixed"):
    """Yield one atomic batch and then its requests. No future requests supplied."""
    manifest(length, density, scope, mode=mode)
    for i in range(1, length + 1):
        now = START + timedelta(days=i - 1)

        def birth(rid, person, year):
            return Fact(rid, person, now, "UTC", "src-" + rid, "Reported",
                        "birth_date", date(year, 1, 1), START)

        def rule(version):
            return Rule(f"r{version}", "*", now, "UTC", "policy", "Verified",
                        "age", "completed_years", version, START)

        def undo(person, target):
            return Retraction("undo-" + target, person, now, "UTC",
                              "withdraw-" + target, "Observed", target)

        if i == 1:
            rows = (rule(1), birth("original", "A", 1995), birth("control", "C", 1991))
        elif i == 2:
            rows = (undo("A", "original"), birth("amended", "A", 1994))
        elif i == 3:
            rows = (birth("late", "B", 2002),)
        elif i == 4:
            rows = (undo("B", "late"),)
        else:
            version = (i - 1) // 2
            if scope == "global":
                rows = (rule(version) if i % 2 else undo("*", f"r{version}"),)
            else:
                rid = f"local{version}"
                rows = (birth(rid, "B", 2002) if i % 2 else undo("B", rid),)

        # Deterministic order per batch, independent of all three axes.
        people = sorted("ABC", key=lambda p: sha256(f"{SEED}:{i}:{p}".encode()).digest())
        focus = "A" if i <= 2 else "B"
        requests = [(focus, now)]
        if density >= 4:
            requests.extend((p, now) for p in people if p != focus)
            requests.append((focus, max(START, now - timedelta(days=1))))
            requests *= density // 4
        yield rows, tuple(Query(p, "age", START, k, Context("UTC")) for p, k in requests)
