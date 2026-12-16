# Fixed synthetic clock and correction replay (#87)

This opt-in development fixture combines the existing UTC-to-date helper,
the existing two-commit correction archive restore, and the existing bound
month/day age query. It creates a fresh Store and rebinds after restore; old
result objects are comparison inputs only. No default route or public API
changes. The UTC instant, inclusive knowledge date, pinned archive and cut,
and the expected clock version and content all come from the trusted caller.

The synthetic clock has one explicit, unambiguous UTC transition and two
integer-minute offsets. The clock selects the valid date and supplies the
conversion provenance. The archive's existing UTC label selects the exact
record scope after conversion; neither identifies or replaces the other.
The caller and the offered clock must agree on version, UTC transition
instant and both offsets before
restoring from source bytes. A fresh check rejects an old binding from a
different clock version or rule content even when the date, value and
source rows agree.
A withdrawal is applied by the existing GKR history, not inferred from
time. Knowledge dates include the full day; no knowledge instant is inferred.

This is not a real time-zone database, DST compatibility guarantee, secured
clock or archive authority, proof/signature, new storage format, production
recovery or #35 migration. The restore only handles the existing published
synthetic record shape. The local comparison object is neither an externally
trusted credential nor a serialized receipt. No legal-age or performance
claim, and no overall acceptance of #87.
