# Single-connection handoff settlement control (#355 / #99)

This development fixture couples a confirmed logical charge and a corresponding handoff in two distinct SQLite tables under one explicit transaction. It uses one connection to `:memory:` and a single trusted fixture receipt pinned independently of the sender. The attempt, logical request, raw tip, body bytes and fixed cost of two logical units must all match the pin. Changing any one of the five fields is rejected before SQL and leaves the stored state unchanged.

For the tuple (settlement rows, handoff rows, settled units), the injected exceptions observe tentative states (1,0,2) after settlement and (1,1,2) after handoff. Both return to (0,0,0) after rollback. One successful receipt yields (1,1,2); receiving it again returns DUPLICATE with the same tuple. A joined read checks the exact stored identifiers, body and cost.

The #367 [direct settlement](aoe-direct-settlement-dev.md) is an in-process accounting control. The #419 [publication-scope journal](receiver-journal-publication-scope-dev.md) updates the disposition, cost and handoff flag in one journal row. The #455 `r429_local_attempt_boundary.rs` checks process-local reservation. This fixture tests a separate pair of relational rows and transaction rollback, not an extension of those implementations.

Run `python3 -B -m unittest discover -s tests -p 'test_aoe_sqlite_handoff_settlement_dev.py'` without `-O`. Direct runner invocation with `-O` is also rejected before connecting to SQLite, so disabling the assertions cannot produce a success summary. No database contention, receipt authenticity, general multi-attempt handling, crash or WAL durability, multiple processes, actual billing, or connection to the existing SnapshotStore/PGEM is tested.
