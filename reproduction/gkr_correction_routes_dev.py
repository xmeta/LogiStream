"""#208: state and call-site checks on #215's fixed UTC stream, not a benchmark."""
from logistream.core.gkr import Context, Query, Store
from reproduction.gkr_correction_dev import BATCHES, CASES, day, observe

ROUTES = ("direct", "full", "limited", "lazy")
PEOPLE = frozenset("ABC")


def _query(person, valid, known):
    return Query(person, "age", day(valid), day(known), Context("UTC"))


class _Replay:
    """One reader/writer. Only current day-2 answers are cached, including UNKNOWN."""

    def __init__(self, route):
        if route not in ROUTES:
            raise ValueError(route)
        self.route = route
        self.state = (0, Store(), {})
        self.trace = []

    def publish(self, batch):
        version, old, cells = self.state
        staged = Store()
        for row in old.log:
            staged.append(row)
        for row in batch:
            staged.append(row)
        new = version + 1
        if batch != BATCHES[new - 1]:
            raise ValueError("only the fixed stream is supported")
        # Potential reads include missing facts. A global rule affects all
        # three even when there is no birth date or the rule is withdrawn.
        changed = {row.entity for row in batch}
        dirty = PEOPLE if "*" in changed or self.route == "full" else changed
        if self.route == "direct":
            dirty = set()
        kept = {p: answer for p, answer in cells.items() if p not in dirty}
        refresh = sorted(dirty) if self.route in ("limited", "full") else []
        for p in refresh:
            kept[p] = observe(staged, _query(p, 2, new))
        self.state = new, staged, kept
        self.trace.append(dict(copied=len(old.log), appended=len(batch),
                               invalidated=sorted(cells.keys() & dirty),
                               refreshed=refresh, reads=[]))

    def read(self, person, valid, known):
        version, store, cells = self.state
        if person not in PEOPLE or not 1 <= known <= version:
            raise ValueError("outside published history")
        if known != version or valid != 2 or self.route == "direct":
            path = "history" if known != version else "boundary" if valid != 2 else "direct"
            answer = observe(store, _query(person, valid, known))
        elif person in cells:
            path, answer = "hit", cells[person]
        else:
            if self.route != "lazy":
                raise AssertionError("missing eager answer")
            path = "miss"
            answer = cells[person] = observe(store, _query(person, valid, known))
        self.trace[-1]["reads"].append((person, path))
        return answer.copy()


def run(route):
    replay = _Replay(route)
    answers = []
    for i, batch in enumerate(BATCHES, 1):
        replay.publish(batch)
        for prefix, person, valid, known, _ in CASES:
            if i == prefix:
                answers.append(replay.read(person, valid, known))
    return answers, replay.trace
