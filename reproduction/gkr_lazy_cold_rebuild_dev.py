"""#208: compare cold direct and lazy reads on #252's two synthetic cuts."""
import json
from unittest.mock import patch

from logistream.core.gkr import Context, Query
from reproduction import gkr_cold_rebuild_dev as cold, gkr_correction_routes_dev as routes

ARMS = ("direct", "lazy")
CUTS = (("old", cold.OLD_KNOWN, cold.OLD_IDS, 1),
        ("current", cold.CURRENT_KNOWN, cold.CURRENT_IDS, 2))


def _run_cut(arm, known, ids, requests):
    if arm not in ARMS:
        raise ValueError("only cold direct and lazy are exercised")
    replay = routes._Replay(arm)
    seq, empty, cells = replay.state
    if seq != 0 or empty.log or empty._ids or cells:
        raise RuntimeError("route did not start without an existing view")
    staged, build_work = cold._rebuild(len(ids))
    if tuple(r.rid for r in staged.log) != ids:
        raise RuntimeError("restored prefix differs")
    if any(r.known_at > known for r in staged.log):
        raise RuntimeError("future record in restored prefix")
    # Initialize the existing direct/lazy arm with a freshly rebuilt Store
    # and the last batch at this cut. Route commit is not counted as raw replay.
    last = tuple(r for r in staged.log if r.known_at == known)
    if not last:
        raise RuntimeError("missing final batch at cut")
    query = Query("A", "age", cold.VALID, known, Context("UTC"))

    observed = []
    answers, cell_counts, paths = [], [], []
    observe = routes.observe

    def checked_observe(store, q):
        if store is not staged:
            raise RuntimeError("route reused another Store")
        result = observe(store, q)
        observed.append(q)
        return result

    with patch.object(routes, "observe", checked_observe):
        replay._commit(staged, last, cold.VALID)
        if replay.state[1] is not staged or replay.state[2] or observed:
            raise RuntimeError("cold initialization populated or reused a view")
        for _ in range(requests):
            before = len(replay.state[2])
            answers.append(replay._read(query, cold.VALID))
            cell_counts.append((before, len(replay.state[2])))
            paths.append(replay.trace[-1]["reads"][-1][1])
    if any(q != query for q in observed):
        raise RuntimeError("route observed a different request")
    return dict(prefix_ids=ids, known=known.isoformat(), valid=cold.VALID.isoformat(),
                answers=answers, paths=paths, view_cell_counts=cell_counts,
                observe_calls=len(observed), rebuild_work=build_work,
                empty_route_stores_created=1)


def report():
    return dict(scope="synthetic cold direct/lazy view only", performance="not_measured",
                routes={arm: {key: _run_cut(arm, known, ids, n)
                              for key, known, ids, n in CUTS} for arm in ARMS})


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True))
