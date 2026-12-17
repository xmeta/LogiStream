# Snapshot publication generation at a serial handoff (#358)

The development guard binds the retained snapshot ID and publication epoch
when the caller offers one real #56 transaction against the same SQLite
Ledger. At receipt it checks both values. A mismatching publication retires
the wait before existing #367 settlement; it does not discard owed logical
work or publish the old answer. #56 remains responsible for its own snapshot,
raw tip and coordinator epoch, which can be unchanged by #99 rollback.
Only the native result object for the active wait is eligible. The guard permits one outstanding handoff and one call for that handoff.
Repeated offer/call attempts do not change the live ticket or its accounting.
Neither repeat delivery nor foreign delivery adds a second settlement.

The fixtures keep the query, principal, rule/verifier and all raw inputs fixed.
They compare no move, a single move and a move back to the original ID.
The unchanged raw tip and #56 epoch do not distinguish the move back.
The recovery test rebuilds the actual #99 body from raw records and runs a
new native transaction. An independent raw replay supplies the expected
proof and exact Ledger history for comparison. This rebuild and replay are
fixture controls only: the handoff checks the publication pointer and epoch,
not the stored snapshot body or history on every receipt. No old proof is
handed off after a changed publication.

This is one cooperative, serial owner, not a new persistence mechanism,
security boundary, parallel/atomic-delivery contract, performance result,
or implementation of the broader #355/#358 acceptance criteria.
