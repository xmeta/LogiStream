"""Resume IncrementalAudit from a saved live-record body (#520, refs #358).

Synthetic, single writer, opt-in. The body file is untrusted storage. A small
register (tip, record count, body digest) stands for a trusted store and is
not authenticated here. A restore succeeds only if the body matches the
register digest exactly; otherwise the caller rebuilds from genesis. After a
restore, ``advance`` still compares the final hash-chain tip with the trusted
tip, so a register that names another ledger cannot certify answers.

Only live records are saved. Checked rows and last-change marks are dropped:
every change before the restore point is at or below the restored version, so
a rebuilt row never reuses a pre-restore answer by mistake.

IncrementalAudit accepts only the answer equal to its own ``ask``. Among equally
short routes, that answer depends on the insertion and deletion history of
Python sets, which a restored index cannot reproduce. ``verify`` here therefore
accepts exactly the content-determined set: the canonical objection, a route
of canonical (smallest live) support records whose length equals the shortest
distance, and an empty route only for an unreachable target. It never accepts
an answer that IncrementalAudit would reject for an invalid witness, a stale
tip or a missing objection, but it may accept another shortest route.
"""
from collections import OrderedDict
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from logistream.experiments.incremental_audit import IncrementalAudit
from logistream.experiments.revision_forest import Evidence

FORMAT = "logistream-audit-checkpoint-v1"
# Only these names are managed in the checkpoint directory; nothing else is removed.
BODY_NAME = re.compile(r"[0-9a-f]{64}\.json")
TEMP_NAME = re.compile(r"\.tmp-[0-9a-f]{64}\.json")


def durable_rename_supported():
    """Directory fsync after rename is only implemented for POSIX here."""
    return os.name == "posix"
REGISTER_KEYS = ("digest", "length", "tip")
BODY_KEYS = ("format", "length", "live", "policy", "tip")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def _strict(pairs):
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate key")
    return dict(pairs)


def _load(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=_strict)


def _is_int(v):
    return type(v) is int


def _write_atomic(path, data, hook=None, name=None):
    tmp = path.with_name(".tmp-" + path.name)
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if hook and name:
        hook(name)
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class _SparseHistory:
    """History length plus the raw bytes of records that may still be read.

    Records that were no longer live at the restore point are never read again:
    evidence checks look up raw bytes only for live record numbers.
    """

    def __init__(self, length, raws):
        self._length = length
        self._raws = dict(raws)

    def __len__(self):
        return self._length

    def append(self, raw):
        self._length += 1
        self._raws[self._length] = raw

    def __getitem__(self, index):
        if type(index) is not int:
            raise TypeError("index")
        n = self._length + 1 + index if index < 0 else index + 1
        if not 1 <= n <= self._length or n not in self._raws:
            raise IndexError(index)
        return self._raws[n]


class CheckpointedAudit(IncrementalAudit):
    """IncrementalAudit plus save and restore of its verifier state."""

    LIMIT = 256

    def __init__(self, *, retain=False):
        super().__init__(retain=retain)
        self.retain = retain
        self._rows = OrderedDict()
        self.builds = self.reused = 0

    @property
    def counts(self):
        return self.builds, self.reused

    def _distances(self, root):
        ref = self._reference
        version = len(ref.history)
        row = self._rows.get(root)
        if row is not None:
            checked, dist = row
            if checked == version:
                self.reused += 1
                return dist
            if self.retain and not (ref._changed.get(root, 0) > checked or any(
                    ref._changed.get(v, 0) > checked for v in dist)):
                self._rows[root] = version, dist
                self.reused += 1
                return dist
            del self._rows[root]
        # Breadth-first levels do not depend on the order of the edge tables.
        dist, frontier, level = {}, [root], 0
        while frontier:
            level += 1
            nxt = []
            for x in frontier:
                for y in ref._edges.get(x, ()):
                    if y not in dist:
                        dist[y] = level
                        if y != root:
                            nxt.append(y)
            frontier = nxt
        self.builds += 1
        if len(self._rows) == self.LIMIT:
            self._rows.popitem(last=False)
        self._rows[root] = version, dist
        return dist

    def verify(self, trusted_tip, claims):
        ref = self._reference
        if not self._ready or type(trusted_tip) is not bytes or ref.tip != trusted_tip:
            return False
        for query, answer in claims:
            if (type(query) is not tuple or len(query) != 2
                    or any(type(v) is not int for v in query)
                    or type(answer) is not Evidence or type(answer.tip) is not bytes
                    or answer.tip != ref.tip or type(answer.query) is not tuple
                    or answer.query != query or type(answer.path) is not tuple
                    or any(type(n) is not int for n in answer.path)
                    or (answer.objection is not None and type(answer.objection) is not int)
                    or answer.objection != ref._objections.get(query)):
                return False
            root, target = query
            dist = self._distances(root)
            if target not in dist:
                if answer.path:
                    return False
                continue
            if len(answer.path) != dist[target]:
                return False
            x = root
            for n in answer.path:
                fact = ref._fact(n)
                if (not fact or fact[0] or fact[1] != x
                        or ref._edges.get(x, {}).get(fact[2]) != n):
                    return False
                x = fact[2]
            if x != target:
                return False
        return True

    @property
    def ready(self):
        return self._ready

    @property
    def tip(self):
        return self._reference.tip

    @property
    def length(self):
        return len(self._reference.history)

    def body(self):
        ref = self._reference
        live = [[n, slot, list(fact)] for n, (_, slot, fact) in sorted(ref.live.items())]
        return _canon({"format": FORMAT, "length": len(ref.history), "live": live,
                       "policy": ref.policy, "tip": ref.tip.hex()})

    def checkpoint(self, directory, register, hooks=None):
        """Write the body, then the register. Refuse an unready verifier.

        On a platform without the POSIX directory fsync used here, raise
        NotImplementedError before writing anything.
        """
        if not self._ready:
            return None
        if not durable_rename_supported():
            raise NotImplementedError("checkpoint writes need POSIX directory fsync")
        directory, register = Path(directory), Path(register)
        hook = (lambda name: hooks[name]() if hooks and name in hooks else None)
        body = self.body()
        digest = sha256(body).hexdigest()
        target = directory / f"{digest}.json"
        _write_atomic(target, body, hook, "body-temp")
        hook("body-renamed")
        record = _canon({"digest": digest, "length": self.length, "tip": self.tip.hex()})
        _write_atomic(register, record, hook, "register-temp")
        hook("register-written")
        # Bodies and body temporaries left by an earlier crash; never the
        # register, its own temporary (overwritten above) or unrelated files.
        for old in directory.iterdir():
            managed = BODY_NAME.fullmatch(old.name) or TEMP_NAME.fullmatch(old.name)
            if (managed and old != target and old.is_file()
                    and old.resolve() != register.resolve()):
                old.unlink()
        hook("pruned")
        return digest

    @classmethod
    def restore(cls, directory, register, *, retain=False):
        """Return a ready verifier at the register's tip, or None."""
        try:
            entry = _load(Path(register).read_bytes())
            if type(entry) is not dict or tuple(sorted(entry)) != REGISTER_KEYS:
                return None
            digest, length, tip = entry["digest"], entry["length"], entry["tip"]
            if (type(digest) is not str or len(digest) != 64 or not _is_int(length)
                    or length < 0 or type(tip) is not str or len(tip) != 64):
                return None
            body = (Path(directory) / f"{digest}.json").read_bytes()
            if sha256(body).hexdigest() != digest:
                return None
            data = _load(body)
            if (type(data) is not dict or tuple(sorted(data)) != BODY_KEYS
                    or _canon(data) != body or data["format"] != FORMAT
                    or data["policy"] != ("fifo" if retain else "flush")
                    or data["length"] != length or data["tip"] != tip):
                return None
            audit = cls(retain=retain)
            ref = audit._reference
            ref.tip = bytes.fromhex(tip)
            records, slots, last = [], set(), 0
            for item in data["live"]:
                if type(item) is not list or len(item) != 3:
                    return None
                n, slot, fact = item
                if (not _is_int(n) or not last < n <= length or not _is_int(slot)
                        or slot in slots or type(fact) is not list or len(fact) != 3
                        or type(fact[0]) is not bool
                        or not _is_int(fact[1]) or not _is_int(fact[2])):
                    return None
                last = n
                slots.add(slot)
                fact = tuple(fact)
                raw = json.dumps((slot, fact), separators=(",", ":")).encode()
                records.append((n, slot, fact, raw))
            ref.history = _SparseHistory(length, ((n, raw) for n, _, _, raw in records))
            for n, slot, fact, raw in records:
                negative, x, y = fact
                if not negative and fact not in ref.support:
                    ref.out[x].add(y)
                ref.active[slot] = fact, n
                ref.support[fact][n] = slot
                ref.live[n] = raw, slot, fact
                ref._index(fact, n, True)
            # Marks from the restore pass are not real changes after any row.
            ref._changed.clear()
            audit._ready = True
            return audit
        except (OSError, ValueError, TypeError, KeyError, UnicodeDecodeError, RecursionError):
            return None


def state(audit):
    """Comparable verifier state for tests (not a public format)."""
    ref = audit._reference
    return {
        "tip": ref.tip, "length": len(ref.history), "active": dict(ref.active),
        "support": {k: list(v.items()) for k, v in ref.support.items()},
        "out": {k: sorted(v) for k, v in ref.out.items() if v},
        "live": dict(ref.live),
        "records": {k: list(v) for k, v in ref._records.items()},
        "edges": {k: dict(v) for k, v in ref._edges.items()},
        "objections": dict(ref._objections),
    }
