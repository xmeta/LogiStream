"""#208: eager cold initialization by replaying a real first population."""
import json
from unittest.mock import patch

from logistream.core.gkr import Context, Query
from reproduction import gkr_cold_rebuild_dev as cold, gkr_correction_routes_dev as routes

ARMS = ("full", "limited")
STEPS = ((cold.OLD_KNOWN, cold.OLD_IDS), (cold.CURRENT_KNOWN, cold.CURRENT_IDS))


def _replay_cut(arm, cutoff, people):
    if arm not in ARMS:
        raise ValueError("only cold eager arms are exercised")
    replay = routes._Replay(arm)
    epoch, empty, cells = replay.state
    if epoch or empty.log or empty._ids or cells:
        raise RuntimeError("route did not start without an existing view")
    stages, calls, answers = [], [], []
    observe = routes.observe

    def counted(store, query):
        calls.append((store, query))
        return observe(store, query)

    with patch.object(routes, "observe", counted):
        for known, ids in STEPS[:cutoff]:
            staged, work = cold._rebuild(len(ids))
            if tuple(r.rid for r in staged.log) != ids or any(
                r.known_at > known for r in staged.log
            ):
                raise RuntimeError("restored prefix differs")
            batch = tuple(r for r in staged.log if r.known_at == known)
            if not batch:
                raise RuntimeError("missing batch at cut")
            before = tuple(sorted(replay.state[2]))
            calls.clear()
            replay._commit(staged, batch, cold.VALID)
            if replay.state[1] is not staged or any(
                s is not staged or q.t_known != known or q.t_valid != cold.VALID
                for s, q in calls
            ):
                raise RuntimeError("eager population used the wrong cut")
            stages.append(dict(known=known.isoformat(), prefix_ids=ids, rebuild_work=work,
                               cells_before=before, cells_after=tuple(sorted(replay.state[2])),
                               refreshed=tuple(q.entity for _, q in calls)))
        calls.clear()
        for person in people:
            q = Query(person, "age", cold.VALID, known, Context("UTC"))
            answers.append(replay._read(q, cold.VALID))
    return dict(stages=stages, people=people, answers=answers,
                read_paths=tuple(path for _, path in replay.trace[-1]["reads"]),
                read_observe_calls=len(calls), empty_route_stores_created=1)


def report():
    return dict(scope="synthetic eager initialization only", performance="not_measured",
                routes={arm: dict(old=_replay_cut(arm, 1, ("A",)),
                                  current=_replay_cut(arm, 2, ("A", "A", "B")))
                        for arm in ARMS})


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True))
