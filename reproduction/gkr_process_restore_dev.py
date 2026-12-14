"""Public synthetic #208 replay across processes, not a performance trial."""
import json
from pathlib import Path
import sys

from logistream.core.gkr import Context, Query
from reproduction import gkr_cold_rebuild_dev as cold, gkr_correction_routes_dev as routes


def replay_archive(arm, path, expected_ids):
    rows = tuple(cold._decode(raw) for raw in Path(path).read_bytes().splitlines())
    if tuple(row.rid for row in rows) != tuple(expected_ids):
        raise ValueError("archive rows do not match expected ordered ids")
    replay = routes._Replay(arm)
    version, store, cells = replay.state
    if version or store.log or store._ids or cells:
        raise RuntimeError("derived state already present before archive replay")
    pending = list(rows)
    while pending:
        known = pending[0].known_at
        size = next((i for i, row in enumerate(pending) if row.known_at != known),
                    len(pending))
        batch = tuple(pending[:size])
        del pending[:size]
        staged = routes._stage(replay.state[1], batch)
        replay._commit(staged, batch, cold.VALID)
    return replay


def _read(replay, known):
    q = Query("A", "age", cold.VALID, known, Context("UTC"))
    return replay._read(q, cold.VALID)


def main(arm, path, mode, *expected_ids):
    replay = replay_archive(arm, path, expected_ids)
    current = replay.state[1].log[-1].known_at
    if mode == "warm":
        _read(replay, current)
        # Derived state stays inside this process. Only the source archive
        # outlives it; do not serialize the cache or derived ID index.
        return dict(cells=sorted(replay.state[2]))
    if mode != "restore":
        raise ValueError("unknown replay mode")
    old, now, reread = (_read(replay, k)
                        for k in (cold.OLD_KNOWN, current, current))
    return dict(old=old, current=now, reread=reread,
                reads=replay.trace[-1]["reads"])


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:]), default=str, sort_keys=True))
