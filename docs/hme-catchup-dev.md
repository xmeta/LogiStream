# Deferred HME catch-up control

This #109 development control keeps the existing read/write-plan API and
default path unchanged. It uses one trusted append-only Ledger, a single
cooperative in-memory owner, and a fixed synthetic parent/ancestor query.
Delivery identity is the event at its position in an independently read,
trusted Ledger cut. A future position is rejected as a gap and must be
redelivered; a duplicate has no effect; a different event at the same
position is rejected. The owner advances only after applying the relevant
change to the projection or resolving a no-op under this fixed profile.

The one unrelated edge is disconnected under the fixed profile. Histories
containing other edges do not get an optional candidate. An undelivered
suffix consisting only of the known disconnected edge does not prevent a
candidate read when the strict answer and current support IDs agree. This
does not mark any event as delivered or skip gaps on subsequent writes.
Any undelivered target event blocks candidate use, even if the overall
change restores the original value and support IDs. The tests contrast a
withdrawal followed by an admission of a different origin with withdrawal
and re-admission of the original origin. Exact answer and support ID
comparison are separate from the actual candidate-use indicator.
Permission and the existing logical call-slot budget remain separate gates;
if the exact call is unavailable or the pin is invalid, return UNKNOWN.

This control re-reads and checks the Ledger rather than implementing an HME
executor. It does not authenticate a caller or supplied tip, persist a
subscription, establish crash/concurrency guarantees, classify relevance for
general graphs, or establish a savings in time, memory or logical work. The
result includes synthetic origin IDs for local verification and is not a
user-visible or externally authorized service boundary.
