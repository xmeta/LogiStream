"""#208: state and call-site checks on #215 and #220 UTC fixtures, not a benchmark."""
from logistream.core.gkr import Context, Query, Store
from reproduction.gkr_correction_calibration import START, stream
from reproduction.gkr_correction_dev import BATCHES, CASES, day, observe

ROUTES = ("direct", "full", "limited", "lazy")
PEOPLE = frozenset("ABC")


def _query(person, valid, known):
    return Query(person, "age", day(valid), day(known), Context("UTC"))


def _stage(old, batch):
    staged = Store()
    for row in old.log:
        staged.append(row)
    for row in batch:
        staged.append(row)
    return staged


class _Replay:
    """One reader/writer. Only current fixed-date answers are cached, including UNKNOWN."""

    def __init__(self, route):
        if route not in ROUTES:
            raise ValueError(route)
        self.route = route
        self.state = (0, Store(), {})
        self.trace = []

    def publish(self, batch):
        version, old, _ = self.state
        staged = _stage(old, batch)
        if batch != BATCHES[version]:
            raise ValueError("only the fixed stream is supported")
        self._commit(staged, batch, day(2))

    def _commit(self, staged, batch, valid):
        version, old, cells = self.state
        now = batch[0].known_at
        # Potential reads include missing facts. A global rule affects all
        # three even when there is no birth date or the rule is withdrawn.
        changed = {row.entity for row in batch}
        dirty = PEOPLE if "*" in changed or self.route == "full" else changed
        if self.route == "direct":
            dirty = set()
        kept = {p: answer for p, answer in cells.items() if p not in dirty}
        refresh = sorted(dirty) if self.route in ("limited", "full") else []
        for p in refresh:
            kept[p] = observe(staged, Query(p, "age", valid, now, Context("UTC")))
        self.state = version + 1, staged, kept
        self.trace.append(dict(copied=len(old.log), appended=len(batch),
                               invalidated=sorted(cells.keys() & dirty),
                               refreshed=refresh, reads=[]))

    def read(self, person, valid, known):
        version = self.state[0]
        if person not in PEOPLE or not 1 <= known <= version:
            raise ValueError("outside published history")
        return self._read(_query(person, valid, known), day(2))

    def _read(self, query, valid):
        _, store, cells = self.state
        person = query.entity
        history = query.t_known != store.log[-1].known_at
        boundary = query.t_valid != valid
        if history or boundary or self.route == "direct":
            path = "history" if history else "boundary" if boundary else "direct"
            answer = observe(store, query)
        elif person in cells:
            path, answer = "hit", cells[person]
        else:
            if self.route != "lazy":
                raise AssertionError("missing eager answer")
            path = "miss"
            answer = cells[person] = observe(store, query)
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


def run_calibration(route, **cell):
    """Only #220 inputs. Counts describe transitions, not time or memory."""
    replay = _Replay(route)
    answers = []
    for batch, requests in stream(**cell):
        staged = _stage(replay.state[1], batch)
        replay._commit(staged, batch, START)
        for query in requests:
            answers.append(replay._read(query, START))
    # A missing cache entry isn't a failed request or a required final flush.
    cells = replay.state[2]
    unfilled = sorted(PEOPLE - cells.keys()) if route == "lazy" else []
    return dict(answers=answers, trace=replay.trace, lazy_unfilled=unfilled)
