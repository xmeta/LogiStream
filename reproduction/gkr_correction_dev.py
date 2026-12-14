"""#208 UTC synthetic correctness gate only. No timing, inference or adoption."""
from dataclasses import asdict
from datetime import date
import json

from logistream.core.gkr import Context, Fact, Query, Retraction, Rule, Store, evaluate


def day(i):
    return date(2025, 1, i)


BATCHES = (
    (Rule("r", "*", day(1), "UTC", "spec", "Verified",
          "age", "completed_years", 1, day(1)),
     Fact("a", "A", day(1), "UTC", "initial", "Reported",
          "birth_date", date(2000, 1, 2), day(1)),
     Fact("c", "C", day(1), "UTC", "control", "Observed",
          "birth_date", date(1990, 1, 2), day(1))),
    (Retraction("ua", "A", day(2), "UTC", "audit-A", "Observed", "a"),
     Fact("fixed", "A", day(2), "UTC", "amended", "Observed",
          "birth_date", date(1999, 1, 2), day(1))),
    (Fact("late", "B", day(3), "UTC", "delayed", "Reported",
          "birth_date", date(2000, 1, 2), day(2), day(3)),),
    (Retraction("ub", "B", day(4), "UTC", "audit-B", "Observed", "late"),),
    (Retraction("ur", "*", day(5), "UTC", "audit-rule", "Observed", "r"),),
)
# (prefix length, person, valid day, known day, audit label). Labels are
# fixture explanations, not GKR reasons or additional derived evidence.
CASES = tuple((i, p, 2, i, label) for i, labels in enumerate((
    ("original", "missing", "control"),
    ("corrected", "missing", "control"),
    ("corrected", "late", "control"),
    ("corrected", "withdrawn", "control"),
    ("rule-out", "rule-out", "rule-out"),
), 1) for p, label in zip("ABC", labels)) + (
    (2, "A", 2, 1, "original"),
    (5, "A", 2, 2, "corrected"),
    (5, "B", 2, 3, "late"),
    (3, "B", 1, 3, "before"),
    (3, "B", 3, 3, "end"),
)


def observe(store, query):
    result = evaluate(store, query)
    evidence = {r.rid: r.evidence for r in store.log if r.known_at <= query.t_known}
    return dict(asdict(result), sources=tuple(evidence[r] for r in result.deps))


def run():
    live = Store()
    views, ledger, refreshed = {}, [], []
    for i, batch in enumerate(BATCHES, 1):
        for row in batch:
            live.append(row)
        # Only in this fixed UTC fixture: current date advances in knowledge
        # only. No scheduled changes or exceptions outside these batches.
        dirty = set("ABC") if any(r.entity == "*" for r in batch) else {
            r.entity for r in batch}
        current = views.get(i - 1, {}).copy()
        for p in sorted(dirty):
            current[p] = observe(live, Query(p, "age", day(2), day(i), Context("UTC")))
        views[i] = current
        refreshed.append("".join(sorted(dirty)))
        for prefix, p, v, k, label in CASES:
            if prefix != i:
                continue
            q = Query(p, "age", day(v), day(k), Context("UTC"))
            rebuilt = Store()
            for group in BATCHES[:i]:
                for record in group:
                    rebuilt.append(record)
            expected = observe(rebuilt, q)
            # Boundary reads are uncached; report separately from view hits.
            actual = views[k][p] if v == 2 else observe(live, q)
            ledger.append(dict(prefix=i, entity=p, valid=v, known=k, audit=label,
                               path="view" if v == 2 else "direct",
                               expected=expected, actual=actual, match=expected == actual))
    return dict(refreshed=refreshed, ledger=ledger)


if __name__ == "__main__":
    report = run()
    print(json.dumps(report, sort_keys=True))
    if len(report["ledger"]) != 20 or not all(r["match"] for r in report["ledger"]):
        raise SystemExit(1)
