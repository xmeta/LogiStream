"""Public synthetic #208 replay across processes, not a performance trial."""
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import sys

from logistream.core.gkr import Context, Query
from reproduction import gkr_cold_rebuild_dev as cold, gkr_correction_routes_dev as routes


def _batches(raw, rows, cut):
    if cut is None:  # Original fixture: one commit per knowledge day.
        return [tuple(group) for _, group in groupby(rows, key=lambda row: row.known_at)]
    # The fixture owner supplies the boundaries, not the archive or the route.
    if type(cut) is not tuple or len(cut) != 3:
        raise ValueError("expected digest, commit ends and selected end")
    digest, ends, selected = cut
    if type(digest) is not str or sha256(raw).hexdigest() != digest:
        raise ValueError("archive bytes differ from pinned source")
    if (type(ends) is not tuple or not ends or any(type(n) is not int for n in ends)
            or ends[-1] != len(rows) or type(selected) is not int or selected not in ends):
        raise ValueError("expected a committed archive cut")
    batches = []
    for start, end in zip((0,) + ends[:-1], ends, strict=True):
        if end <= start or len({row.known_at for row in rows[start:end]}) != 1:
            raise ValueError("invalid archive commit boundaries")
        if end <= selected:
            batches.append(rows[start:end])
    return batches


def replay_archive(arm, path, expected_ids, *, cut=None):
    raw = Path(path).read_bytes()
    rows = tuple(cold._decode(line) for line in raw.splitlines())
    ids = tuple(expected_ids)
    if any(type(rid) is not str for rid in ids) or tuple(row.rid for row in rows) != ids:
        raise ValueError("archive rows do not match expected ordered ids")
    replay = routes._Replay(arm)
    version, store, cells = replay.state
    if version or store.log or store._ids or cells:
        raise RuntimeError("derived state already present before archive replay")
    restored = []
    for batch in _batches(raw, rows, cut):
        staged = routes._stage(replay.state[1], batch)
        replay._commit(staged, batch, cold.VALID)
        restored.append(len(replay.state[1].log))
    if cut is not None:
        _, ends, selected = cut
        if (tuple(restored) != ends[:ends.index(selected) + 1]
                or tuple(replay.state[1].log) != rows[:selected]):
            raise RuntimeError("restored commit boundaries differ")
    return replay


def _read(replay, known):
    q = Query("A", "age", cold.VALID, known, Context("UTC"))
    return replay._read(q, cold.VALID)


def main(arm, path, mode, *expected_ids):
    cut = None
    if mode == "restore-cut":
        digest, ends, selected, *expected_ids = expected_ids
        if type(ends) is not str or type(selected) is not str:
            raise ValueError("expected row numbers as CLI arguments")
        cut = digest, tuple(map(int, ends.split(","))), int(selected)
    replay = replay_archive(arm, path, expected_ids, cut=cut)
    generation, store, _ = replay.state
    current = store.log[-1].known_at
    if mode == "warm":
        _read(replay, current)
        # Derived state stays inside this process. Only the source archive
        # outlives it; do not serialize the cache or derived ID index.
        return dict(cells=sorted(replay.state[2]))
    if mode not in ("restore", "restore-cut"):
        raise ValueError("unknown replay mode")
    old, now, reread = (_read(replay, k)
                        for k in (cold.OLD_KNOWN, current, current))
    result = dict(old=old, current=now, reread=reread, reads=replay.trace[-1]["reads"])
    if cut is not None:
        result.update(raw_sha256=digest, commit_ends=cut[1], generation=generation,
                      restored_ids=[row.rid for row in store.log])
    return result


if __name__ == "__main__":
    print(json.dumps(main(*sys.argv[1:]), default=str, sort_keys=True))
