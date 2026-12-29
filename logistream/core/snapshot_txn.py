"""#99 transactional snapshots for memory consolidation (synthetic parent profile).

Raw records stay in the #35 hash-chained ledger (`ledger.Ledger`), in the same
SQLite file, so raw appends continue independently of consolidation. Derived
candidates are immutable, content-addressed files plus a manifest. Publishing a
candidate is a compare-and-swap of one "current" pointer inside one SQLite
transaction. Only single-store atomicity is provided; see docs/amc-transactions.md.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path

from logistream.core.ledger import GENESIS, Ledger, Record, parse

OPERATOR = "ancestor-closure-v1"
POLICY_KINDS = ("ACL", "RETENTION", "DELETE")
CANDIDATE_LIMIT = 1 << 20


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _digest(data):
    return sha256(data).hexdigest()


def closure(active, budget):
    """Ancestor closure with one recorded support set per atom; None if over budget."""
    derived = {}
    for ref, fact in sorted(active.items()):
        key = ("ancestor", fact[1], fact[2])
        derived.setdefault(key, frozenset((ref,)))
    steps = 0
    changed = True
    while changed:
        changed = False
        for (_, x, y), s1 in sorted(derived.items()):
            for (_, y2, z), s2 in sorted(derived.items()):
                steps += 1
                if steps > budget:
                    return None
                if y2 == y and ("ancestor", x, z) not in derived:
                    derived[("ancestor", x, z)] = s1 | s2
                    changed = True
    return sorted([list(a), sorted(s)] for a, s in derived.items())


@dataclass(frozen=True)
class Outcome:
    status: str
    detail: str = ""
    snapshot: str = ""


class SnapshotStore:
    """Single-writer-safe store. `hooks` maps interruption points to callables (tests only)."""

    def __init__(self, path, hooks=None):
        self.path = Path(path)
        self.bodies = self.path.with_name(self.path.name + ".bodies")
        self.bodies.mkdir(exist_ok=True)
        self.ledger = Ledger(self.path)
        self.db = self.ledger.db
        self.hooks = hooks or {}
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        with self.db:
            for ddl in (
                "CREATE TABLE IF NOT EXISTS policy (seq INTEGER PRIMARY KEY, kind TEXT, raw INTEGER, value TEXT)",
                "CREATE TABLE IF NOT EXISTS verifier (seq INTEGER PRIMARY KEY, version TEXT)",
                "CREATE TABLE IF NOT EXISTS staged (job TEXT PRIMARY KEY, manifest TEXT, snapshot TEXT)",
                "CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, manifest TEXT, epoch INTEGER)",
                "CREATE TABLE IF NOT EXISTS pointer (k INTEGER PRIMARY KEY CHECK (k = 1), current TEXT, epoch INTEGER)",
                "CREATE TABLE IF NOT EXISTS pointer_log (epoch INTEGER PRIMARY KEY, previous TEXT, current TEXT, cause TEXT)",
            ):
                self.db.execute(ddl)
            self.db.execute("INSERT OR IGNORE INTO pointer VALUES (1, '', 0)")
            self.db.execute("INSERT OR IGNORE INTO verifier VALUES (1, 'replay-v1')")

    def close(self):
        self.ledger.close()

    def _hook(self, name):
        if name in self.hooks:
            self.hooks[name]()

    # Raw appends share the SQLite writer lock; rollback never undoes them.
    def append(self, tip, batch):
        return self.ledger.append(tip, batch)

    def policy(self, kind, raw, value=""):
        if kind not in POLICY_KINDS or type(raw) is not int or raw < 1 or type(value) is not str:
            raise ValueError("bad policy event")
        with self.db:
            self.db.execute("INSERT INTO policy (kind, raw, value) VALUES (?,?,?)", (kind, raw, value))

    def set_verifier(self, version):
        with self.db:
            self.db.execute("INSERT INTO verifier (version) VALUES (?)", (version,))

    def _verifier(self):
        return self.db.execute("SELECT version FROM verifier ORDER BY seq DESC LIMIT 1").fetchone()[0]

    def _policy_seq(self):
        return self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM policy").fetchone()[0]

    def current(self):
        """Return (snapshot id or '' for none, epoch). Readers pin this id."""
        return self.db.execute("SELECT current, epoch FROM pointer").fetchone()

    def _replay(self, tip, watermark):
        events, active, digest = self.ledger._load(tip, watermark)
        return events, active, digest

    def _staged(self, job):
        """Read and verify the local job binding without SQLite TEXT auto-decoding."""
        row = self.db.execute(
            "SELECT typeof(manifest), CAST(manifest AS BLOB), "
            "typeof(snapshot), CAST(snapshot AS BLOB) FROM staged WHERE job=?",
            (job,)).fetchone()
        if row is None:
            return None, None, None, None
        kind, payload, id_kind, id_payload = row
        if (kind != "text" or type(payload) is not bytes
                or id_kind != "text" or type(id_payload) is not bytes):
            return None, None, None, "manifest tampered"
        encoding = self.db.execute("PRAGMA encoding").fetchone()[0]
        codec = {"UTF-8": "utf-8", "UTF-16le": "utf-16-le", "UTF-16be": "utf-16-be"}[encoding]
        try:
            manifest_text = payload.decode(codec, "strict")
            snapshot = id_payload.decode(codec, "strict")
            manifest = json.loads(manifest_text)
            if type(manifest) is not dict or _digest(_canon(manifest).encode()) != snapshot:
                return None, None, None, "manifest tampered"
        except (ValueError, RecursionError):
            return None, None, None, "manifest tampered"
        if manifest.get("job") != job:
            return None, None, None, "staged manifest belongs to another job"
        return manifest, snapshot, manifest_text, None

    def _resume_staged(self, job):
        _, snapshot, _, reason = self._staged(job)
        if reason is not None:
            return Outcome("REJECTED", reason)
        if snapshot is not None:
            return Outcome("STAGED", "resumed", snapshot)
        return None

    # candidate side
    def stage(self, job, tip, budget=10_000):
        """Build and stage an immutable candidate from a pinned base and watermark.

        Idempotent per job id: a re-run returns the already staged candidate.
        Over budget returns UNKNOWN and stages nothing.
        """
        if type(job) is not str or not job or len(job) > 64:
            raise ValueError("bad job id")
        resumed = self._resume_staged(job)
        if resumed is not None:
            return resumed
        base, _ = self.current()
        events, active, digest = self.ledger._load(tip)
        payload = closure(active, budget)
        if payload is None:
            return Outcome("UNKNOWN", "budget exhausted")
        body = _canon({"operator": OPERATOR, "facts": payload}).encode()
        body_digest = _digest(body)
        raw_ids = sorted({r for _, s in payload for r in s} | set(active))
        manifest = {
            "job": job, "base": base, "watermark": len(events), "raw_tip": digest,
            "policy_watermark": self._policy_seq(), "raw_ids": raw_ids,
            "body": body_digest, "operator": OPERATOR, "verifier": self._verifier(),
        }
        manifest["checks"] = {"replay": self._check(manifest, tip, body)}
        if not manifest["checks"]["replay"]:
            return Outcome("REJECTED", "replay check failed")
        snapshot = _digest(_canon(manifest).encode())
        with self.db:
            # The body file shares the SQLite writer lock: its temporary name is
            # fixed per digest, so concurrent writers must not interleave (#586).
            self.db.execute("BEGIN IMMEDIATE")
            resumed = self._resume_staged(job)
            if resumed is not None:
                return resumed
            self._write_body(body_digest, body)
            self.db.execute("INSERT INTO staged VALUES (?,?,?)", (job, _canon(manifest), snapshot))
        return Outcome("STAGED", "", snapshot)

    def _check(self, manifest, tip, body):
        """Independent replay: rebuild from raw log at the watermark and compare bytes."""
        _, active, digest = self._replay(tip, manifest["watermark"])
        payload = closure(active, 1 << 30)
        expected = _canon({"operator": manifest["operator"], "facts": payload}).encode()
        return digest == manifest["raw_tip"] and expected == body

    def _write_body(self, body_digest, body):
        final = self.bodies / body_digest
        if final.exists() and _digest(final.read_bytes()) == body_digest:
            return
        tmp = self.bodies / (body_digest + ".tmp")
        with open(tmp, "wb") as f:
            f.write(body)
            self._hook("after_tmp_write")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, final)
        if hasattr(os, "O_DIRECTORY"):
            fd = os.open(self.bodies, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def _body(self, body_digest):
        try:
            # Read one extra byte to distinguish an exact fit from over-limit data.
            with (self.bodies / body_digest).open("rb") as file:
                data = file.read(CANDIDATE_LIMIT + 1)
        except OSError:
            return None
        if len(data) > CANDIDATE_LIMIT or _digest(data) != body_digest:
            return None
        return data

    def publish(self, job, tip):
        """CAS the current pointer to a staged candidate after all publish checks."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._hook("after_begin")
            manifest, snapshot, manifest_text, reason = self._staged(job)
            if manifest is None:
                return Outcome("REJECTED", reason or "not staged")
            if self.db.execute("SELECT 1 FROM snapshots WHERE id=?", (snapshot,)).fetchone():
                return Outcome("COMMITTED", "already published", snapshot)
            current, epoch = self.db.execute("SELECT current, epoch FROM pointer").fetchone()
            if current != manifest["base"]:
                return Outcome("REBASE_REQUIRED", "base version changed")
            if manifest["verifier"] != self._verifier():
                return Outcome("REJECTED", "verifier changed; revalidate")
            body = self._body(manifest["body"])
            if body is None:
                return Outcome("REJECTED", "candidate body missing or corrupt")
            try:
                events, _, _ = self.ledger._load(tip)
            except ValueError:
                return Outcome("REBASE_REQUIRED", "raw tip moved; re-pin and recheck")
            ids = set(manifest["raw_ids"])
            later = events[manifest["watermark"]:]
            if any(e.status in ("RETRACT", "EXPIRE") and e.ref in ids for e in later):
                return Outcome("REBASE_REQUIRED", "retraction after watermark")
            changed = self.db.execute(
                "SELECT raw FROM policy WHERE seq > ?", (manifest["policy_watermark"],)).fetchall()
            if any(r in ids for (r,) in changed):
                return Outcome("REBASE_REQUIRED", "policy change after watermark")
            if not self._check(manifest, tip, body):
                return Outcome("REJECTED", "replay check failed at publish")
            self._hook("after_checks")
            self.db.execute("INSERT INTO snapshots VALUES (?,?,?)", (snapshot, manifest_text, epoch + 1))
            self._hook("after_snapshot_insert")
            self._swap(current, snapshot, epoch, "publish " + job)
            self._hook("before_commit")
        self._hook("after_commit")
        return Outcome("COMMITTED", "", snapshot)

    def _swap(self, expected, target, epoch, cause):
        cur = self.db.execute("UPDATE pointer SET current=?, epoch=? WHERE k=1 AND current=? AND epoch=?",
                              (target, epoch + 1, expected, epoch))
        if cur.rowcount != 1:
            raise RuntimeError("pointer CAS failed")
        self.db.execute("INSERT INTO pointer_log VALUES (?,?,?,?)", (epoch + 1, expected, target, cause))

    def _committed_manifest(self, snapshot):
        """Check that a retained manifest actually belongs to the requested ID."""
        # Fetch raw bytes so SQLite's automatic TEXT decoding cannot raise
        # before we can classify malformed committed metadata.
        row = self.db.execute(
            "SELECT typeof(manifest), CAST(manifest AS BLOB) FROM snapshots WHERE id=?",
            (snapshot,)).fetchone()
        if row is None:
            return None, None  # absent, distinct from inconsistent committed metadata
        mismatch = "committed manifest does not match snapshot"
        kind, payload = row
        if kind != "text" or type(payload) is not bytes:
            return None, mismatch
        encoding = self.db.execute("PRAGMA encoding").fetchone()[0]
        codec = {"UTF-8": "utf-8", "UTF-16le": "utf-16-le", "UTF-16be": "utf-16-be"}[encoding]
        try:
            manifest = json.loads(payload.decode(codec, "strict"))
            if type(manifest) is not dict or _digest(_canon(manifest).encode()) != snapshot:
                return None, mismatch
        except (ValueError, RecursionError):
            return None, mismatch
        return manifest, None

    def rollback(self, expected, target):
        """Move the pointer back to a retained snapshot. Raw records are untouched."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            current, epoch = self.db.execute("SELECT current, epoch FROM pointer").fetchone()
            if current != expected:
                return Outcome("REBASE_REQUIRED", "pointer moved")
            if target:
                manifest, reason = self._committed_manifest(target)
                if manifest is None:
                    return Outcome("REJECTED", reason or "unknown rollback target")
            self._swap(current, target, epoch, "rollback")
        return Outcome("COMMITTED", "rollback", target)

    def rebuild(self, snapshot, tip):
        """Recover a corrupt derived body from the canonical raw log (never the reverse)."""
        manifest, reason = self._committed_manifest(snapshot)
        if manifest is None:
            return Outcome("REJECTED", reason or "unknown snapshot")
        _, active, digest = self._replay(tip, manifest["watermark"])
        body = _canon({"operator": manifest["operator"], "facts": closure(active, 1 << 30)}).encode()
        if digest != manifest["raw_tip"] or _digest(body) != manifest["body"]:
            return Outcome("REJECTED", "raw history does not reproduce snapshot")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")  # same body-file lock as stage (#586)
            self._write_body(manifest["body"], body)
        return Outcome("COMMITTED", "rebuilt", snapshot)

    def answer(self, snapshot, text, tip, principal="public"):
        """Answer from a pinned snapshot, filtered by the *current* raw/policy state.

        A derived atom whose recorded support was retracted, expired, deleted or is
        hidden from the principal is UNKNOWN, never VERIFIED, also after rollback.
        """
        query = parse(text, "ancestor")
        # Pin the derived ID, not an old view of current withdrawals and policy.
        # Never end the caller's transaction on their behalf.
        if self.db.in_transaction:
            return Outcome("UNKNOWN", "active transaction; retry on a fresh reader")
        if not snapshot:
            return Outcome("UNKNOWN", "no published snapshot")
        # The first read fixes one committed view for the manifest, raw log
        # and access policy. A caller's transaction is never adopted or ended.
        self.db.execute("BEGIN")
        try:
            return self._answer_in_view(snapshot, query, tip, principal)
        finally:
            self.db.rollback()

    def _answer_in_view(self, snapshot, query, tip, principal):
        manifest, reason = self._committed_manifest(snapshot)
        if manifest is None:
            return Outcome("UNKNOWN", reason or "unpublished version", snapshot if reason else "")
        body = self._body(manifest["body"])
        if body is None:
            return Outcome("UNKNOWN", "corrupt derived body; rebuild from raw", snapshot)
        try:
            events, active, _ = self.ledger._load(tip)
        except ValueError:
            return Outcome("UNKNOWN", "raw tip or history unavailable; retry on a fresh reader", snapshot)
        # The same read view pins every digest just checked by Ledger._load.
        # A valid current history may not extend the retained version after mixed recovery.
        watermark = manifest["watermark"]
        prefix = (GENESIS,) if watermark == 0 else self.db.execute(
            "SELECT digest FROM events WHERE n=?", (watermark,)).fetchone()
        if prefix != (manifest["raw_tip"],):
            return Outcome("UNKNOWN", "raw history does not extend snapshot", snapshot)
        withdrawn = {e.ref for e in events if e.status in ("RETRACT", "EXPIRE")} - set(active)
        deleted, acl = set(), {}
        for kind, raw, value in self.db.execute("SELECT kind, raw, value FROM policy ORDER BY seq"):
            if kind == "DELETE":
                deleted.add(raw)
            elif kind == "ACL":
                acl[raw] = value.split(",")
        hidden = deleted | {r for r, allowed in acl.items() if principal not in allowed}
        for fact, support in json.loads(body)["facts"]:
            if tuple(fact) == query:
                if set(support) & (withdrawn | hidden):
                    return Outcome("UNKNOWN", "support withdrawn or not visible", snapshot)
                return Outcome("VERIFIED", ",".join(map(str, support)), snapshot)
        return Outcome("NOT_IN_SNAPSHOT", "absent at watermark %d" % manifest["watermark"], snapshot)


def raw(fact, source="sensor", t=1):
    """Synthetic helper for tests and docs."""
    return Record("parent(%s,%s)" % fact, source, t)


def admit(fact, ref, t=2):
    return Record("parent(%s,%s)" % fact, "operator", t, "ADMIT", ref)


def retract(fact, ref, t=3):
    return Record("parent(%s,%s)" % fact, "operator", t, "RETRACT", ref)

