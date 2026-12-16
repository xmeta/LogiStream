"""Synthetic #99 receiver journal. Never use for real delivery or authorization."""
import json
from pathlib import Path
import sqlite3

from reproduction.snapshot_hme_receive_dev import CatchupSnapshotHandoff


class ReceiverJournal:
    def __init__(self, path, store, trusted_tip, owner_generation, *, mode):
        if type(mode) is not str or mode not in ("initialize", "resume"):
            raise ValueError("explicit trusted journal lifecycle required")
        # A trusted test controller provisions both paths and the pin. No assignment
        # or recovery authority is obtained from an old request or its payload.
        if not owner_generation or type(owner_generation) is not str:
            raise ValueError("missing synthetic owner generation")
        journal_path, source_path = Path(path), store.path
        if journal_path.is_symlink():
            raise ValueError("expected a controller-assigned regular journal path")
        if (journal_path.resolve() == source_path.resolve()
                or (journal_path.exists() and journal_path.samefile(source_path))):
            raise ValueError("journal must not be the source DB")
        self.store, self.tip, self.owner = store, trusted_tip, owner_generation
        scope = self._scope()
        if scope is None:
            raise ValueError("source scope cannot be established")
        if mode == "initialize":
            # The trusted controller makes this a new assignment. Never touch
            # an existing file, even one that happens to be empty.
            with journal_path.open("xb"):
                pass
        try:
            self.db = sqlite3.connect(journal_path.resolve().as_uri() + "?mode=rw",
                                      uri=True, isolation_level="IMMEDIATE")
        except sqlite3.Error as e:
            raise ValueError("journal is unavailable for the selected lifecycle") from e
        try:
            if mode == "initialize":
                self.db.execute("PRAGMA synchronous=FULL")
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    self.db.execute("CREATE TABLE lifecycle (id INTEGER PRIMARY KEY CHECK (id=1), profile TEXT NOT NULL, scope TEXT NOT NULL)")
                    self.db.execute("""CREATE TABLE journal (
            request TEXT PRIMARY KEY, scope TEXT NOT NULL, allowance INTEGER NOT NULL,
            disposition TEXT, spent INTEGER, handed INTEGER NOT NULL DEFAULT 0,
            CHECK (handed IN (0,1)),
            CHECK ((disposition IS NULL AND spent IS NULL AND handed=0)
                OR (disposition='PROJECTED' AND spent>0 AND spent<=allowance AND handed=1)
                OR (disposition='RETIRED' AND spent>0 AND spent<=allowance AND handed=0))
        )""")
                    self.db.execute("INSERT INTO lifecycle VALUES (1,?,?)",
                                    ("synthetic-receiver-journal/2", scope))
            # Check without DDL/DML. Missing/partial metadata is not fresh.
            info = self.db.execute("SELECT id,profile,scope FROM lifecycle").fetchall()
            if info != [(1, "synthetic-receiver-journal/2", scope)]:
                raise ValueError("journal lifecycle or trusted scope mismatch")
            self._lifecycle_scope = scope
            self.db.execute("SELECT request,scope,allowance,disposition,spent,handed FROM journal LIMIT 0")
            self.db.execute("PRAGMA synchronous=FULL")
        except (sqlite3.Error, ValueError) as e:
            self.db.close()
            raise ValueError("journal not initialized for this trusted scope") from e

    def close(self):
        self.db.close()

    def _scope(self):
        try:
            _, _, tip = self.store.ledger.read(self.tip)
            publication = self.store.current()
            if tip != self.tip or not publication[0]:
                return None
            answer = self.store.answer(publication[0], "ancestor(a,b)", tip, principal="public")
            if (answer.status, answer.detail, answer.snapshot) != ("VERIFIED", "1", publication[0]):
                return None
            return json.dumps((self.owner, tip, publication, "public",
                               "ancestor(a,b)", "hme"), separators=(",", ":"))
        except ValueError:
            return None

    def observe(self, request):
        if type(request) is not str or not request:
            return "UNBOUND", None, 0, 0
        row = self.db.execute(
            "SELECT scope, allowance, disposition, spent, handed FROM journal WHERE request=?",
            (request,)).fetchone()
        if row is None:
            return "ABSENT", None, 0, 0
        scope, allowance, status, spent, handed = row
        if scope != self._lifecycle_scope or scope != self._scope():
            return "UNBOUND", None, allowance if status is None else 0, 0
        return (status, spent, 0, handed) if status else ("HELD", None, allowance, 0)

    def attempt(self, request, *, stop=lambda _phase: None, deliver=True):
        if type(request) is not str or not request:
            raise ValueError("expected explicit synthetic request ID")
        # Reserve durably before calling any native route. The unique ID stays
        # occupied even if current source or owner later cannot be reconciled.
        scope = self._scope()
        if scope != self._lifecycle_scope:
            return "UNBOUND"
        allowance = 4
        # This fixed synthetic receiver has a total journal ceiling of 8.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT 1 FROM journal WHERE request=?", (request,)).fetchone():
                return "DUPLICATE"
            rows = self.db.execute("SELECT scope, COALESCE(spent, allowance) FROM journal").fetchall()
            if any(old != scope for old, _ in rows) or sum(cost for _, cost in rows) + allowance > 8:
                return "HELD"
            self.db.execute("INSERT INTO journal(request,scope,allowance) VALUES (?,?,?)",
                            (request, scope, allowance))
        stop("reserved")
        if self._scope() != scope:
            return "HELD"  # The durable reservation exists; no native cost was observed.
        native = CatchupSnapshotHandoff(self.store, self.tip, 8)
        if deliver:
            _, rows, tip = self.store.ledger.read(self.tip)
            if tip != self.tip:
                return "HELD"
            for pos, row in enumerate(rows, 1):
                if native.deliver(pos, row) != "applied":
                    return "HELD"
        key = native.offer(request, allowance, route="hme")
        if key is None:
            return "HELD"
        reply = native.call(key)
        if reply.status != "PUBLISHED" or dict(reply.used).get("rule_visits") != 2:
            return "HELD"
        stop("before_receive")
        before = native.balance()
        disposition = native.receive(key, reply)
        after = native.balance()
        if (before != (0, 4, 4) or after != (2, 0, 6)
                or disposition not in ("PROJECTED", "RETIRED")):
            return "HELD"
        stop("verified_in_ram")
        if self._scope() != scope:
            disposition = "RETIRED"
        # Only this journal-local handover counts as received. Native projection
        # computed above is pure and may disappear before this transaction.
        with self.db:
            cur = self.db.execute(
                "UPDATE journal SET disposition=?,spent=?,handed=? "
                "WHERE request=? AND scope=? AND disposition IS NULL",
                (disposition, after[0], int(disposition == "PROJECTED"), request, scope))
            if cur.rowcount != 1:
                raise RuntimeError("synthetic ownership assumption violated")
            stop("inside_commit")
            if disposition == "PROJECTED" and self._scope() != scope:
                # The old-scope handover is still tentative. Preserve the
                # verified charge but remove the handover before this TX commits.
                self.db.execute("UPDATE journal SET disposition='RETIRED',handed=0 "
                                "WHERE request=? AND scope=?", (request, scope))
                disposition = "RETIRED"
        stop("committed")
        # A later generation invalidates the live response, not the old row
        # that was already committed while its scope was current.
        return disposition if self._scope() == scope else "UNBOUND"
