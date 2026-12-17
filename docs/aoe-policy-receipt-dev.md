# Permission at receipt and the next reservation (Refs #355)

This serial, file-backed synthetic test uses the actual fixed two-node host
and local ground projection. A test-only wrapper at the genuine receipt
boundary supplies a trusted permission generation and the next reservation
cap; these are not fields the plan can declare. The wrapper retires the exact
waiting key before calling the real receiver if permission was revoked,
including revoke/restore ABA. It does not mint a receipt or compute a charge.

The original offer reserves 4 of 8 logical visits and the genuine native
PUBLISHED result uses 2. Revocation does not release the 4 merely by removing
the parent's wait: the first real receipt settles 2 without projection, and
duplicate or misbound receipts leave the balance unchanged. Renewed permission
does not revive that receipt or transfer it to a reissued key.

The changed cap applies only to new reservations. A cap-only change to 1 does
not invalidate the old valid handoff; it blocks a new request for 4. A denied
host also refuses a request for 1. After permission and cap allow a fresh
attempt, the same logical ID in a new offer can project once on the genuine
new reply (fixed support ID 1, final spent 4/held 0/available 4 in this branch).
The test checks the real reserve and projection calls.

Run `python -m unittest tests.test_aoe_policy_receipt_dev`. This is not a
product authorization API, atomic revocation across processes, durable
settlement, physical budget enforcement, performance, or #355 acceptance.

A second serial trace holds the genuine old result without receiving it.
Retiring the wait leaves 4 held; a cap-valid request for 5 still fails
before reservation because only 4 are available. The same logical ID can
reserve 4 under a new key when the earlier attempt's fee is already known
to the parent. With both holds outstanding (spent 0/held 8/available 0),
misbinding either genuine reply to the other key leaves both holds and the
projection count unchanged. Both first-delivery orders settle the genuine old and new fees once, and
only the new authorized receipt projects. If permission changes again
before its receipt, neither projects; both exact fees still settle. An
unknown fee is not a zero charge or an available refund; the unknown-fee
HELD branch is not exercised by this test. The test wrapper
schedules these serial deliveries using the genuine call stack. The outer
call returns only the old receipt's RETIRED disposition; the inner call
returns the new disposition independently.
