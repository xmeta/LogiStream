# One fixed raw-correction, HME and receive trace (Refs #358)

This development diagnostic owns one actual synthetic Ledger, one #99 store,
one #381/#385 receiver, its single native Coordinator/DirectParent, and one
#109 Catchup. The caller serializes operations. The original parent fact is
withdrawn and admitted again as the same record. The raw tip, native epoch,
published (ID, epoch) and HME address are different fields; equal numeric
values are not authority. A recognized old reply can settle once but cannot
project after the original has been withdrawn and reappeared.

Only the explicitly selected HME route additionally requires a current HME
address whose real read uses its candidate and agrees on the single support.
The #385 check on the current principal and proof still applies independently.
An undelivered change to necessary support blocks HME use. An undelivered
suffix consisting solely of the fixed disconnected atom need not block this
read and does not advance the delivery cursor. A strict route remains
available when HME cannot supply its candidate; successful strict verification
is not reported as HME use. The internal read_hme diagnostic assumes the same
trusted synthetic owner and is not #99 visibility authorization or an external
service. The new diagnostic does not repair
a defect in the existing strict route. No roots or proof paths are returned
by receive; the same trusted owner's call still returns its native reply.

The fixed withdrawal and re-admission cut expectations are hand-derived.
The test compares strict/full historical replay on the same authoritative
Ledger as a separate check; that comparison never supplies receipts or
authority to the live sequence. The two test orderings check an older receipt
arriving before or after HME catch-up, and one intentionally out-of-order
delivery. A separate one-ledger control checks a first delivery at position
4, a gap/duplicate and public-only visibility withdrawal even while HME is
caught up. Resolving HME's address does not authenticate the ledger owner
or prove a particular ADMIT generation; the native receiver still guards
receipt ownership. Remove the requirement for actual HME candidate use and a fresh
HME-selected receipt would project during the gap, even though both current
strict answers equal the final answer. The fixed tests reject that outcome.

Run `python -m unittest tests.test_snapshot_hme_receive_dev`.
No GKR/PGEM bridge, explicit native cancellation integration, production
authorization/concurrency, general planning, durability or performance claim.
