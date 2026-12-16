# Fixed parent history with commit-bound GKR annotations

This isolated development fixture creates a new synthetic SQLite file. It
uses the same #35 `transition`, `encode` and `Ledger.read`; the original
`Ledger.append` is an independent comparator, not called by the adapter.
The adapter owns BEGIN/COMMIT and places unchanged canonical raw rows,
explicit typed annotations and the end-of-batch marker in one transaction.
The existing #35 schema is unchanged; only the fixture gets companion
tables. Write access to existing databases is not part of this diagnostic.

For raw report, ADMIT, RETRACT and re-ADMIT, regular #35 gives the same raw
bytes and tip in one batch or two batches. Its logical read at row 2 is not
evidence that the first two rows once committed alone. With companion
markers the reopened reader distinguishes cuts 4 and 2/4, and checks the
whole raw history and annotation/marker chain before using even cut 2.
Missing/tampered tails, owner or pin mismatch, and non-boundary cuts do not
yield answers. Faults after raw bytes, annotations or a marker roll back
the single open transaction. This is controlled rollback, not a crash test.

The authoritative caller chooses the exact local file, logical owner, and
external pin, and supplies explicit day-level dates, evidence and trust;
these are assertions, not inferred from acquired or ADMIT. A separately
reopened, read-only SQLite connection uses the existing Ledger.read logic
and reconstructs the small UTC GKR Store. A legitimate cut can still yield
UNKNOWN in GKR; a #35 positive does not override it. The named
`native_and_temporal_yes` only joins a native positive at the selected commit
with a temporal positive for the explicit query. It does not bind the
answers to the same ADMIT generation or attest past physical visibility.
For example, the single four-row commit has no cut 2. At cut 4 a Monday
knowledge query can use the first ADMIT's Monday annotation, while a
Wednesday query uses the new ADMIT and withdrawal. Both queries can have
the same positive value. With two commits there is also a real cut 2.
The fixture requires nonblank owner and evidence labels. That is a local
profile choice, not a change to GKR's nonempty string contract and not
evidence authenticity. Whether the external
pin was updated is not atomic with a SQLite commit, and an old whole-file
pin is rejected. No authentication of cloned files, migration, real clock
or law, production authorization, parallel writers, performance, or #87
acceptance is claimed. The restart here is a fresh connection after the
writer closes, not a process-crash or power-loss test.

Run `python -B -m unittest tests.test_parent_temporal_commit_dev`.
