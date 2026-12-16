# Read current visibility at synthetic handoff (Refs #358)

One trusted serial owner operates one real synthetic SnapshotStore/Ledger,
one #381 handoff and its one native DirectParent. At receive, the recognized
receipt must still use the selected publication ID and epoch; its native
query, tip and generation must match the real coordinator. The receiver
checks only the fixed ancestor(a,b) proof with a single parent(a,b) leaf and
the unique original record used by the fixed #72 projection. A duplicate
same-atom source is refused, not resolved by rank. The receiver asks #99
through its existing answer API as the fixed subject and requires its actual
current support ID to match that original. Proof nodes for unrelated facts do
not count as query support.

Missing, nonverified, mismatched or nonvisible support does not reach #72.
Recognized retirements call the existing receive so actual charged visits
settle once. External/replayed receipts do not enter settlement or projection.
Eligible handoffs use the same fixed #380 projection as before, including its
explicit OK requirement. The new receive method returns only a disposition,
not roots, proof paths, a verified object, or support IDs. The call method still returns a native
reply to the same trusted local owner. The prior development entry points
and their return values are unchanged.

The four columns have no policy change, unrelated support hidden, necessary
support hidden, and a fresh receipt computed before restoration but received
after the required support becomes visible again. The independent
rebuild is a test oracle only; actual handoff never accepts its objects.
The necessary-support test also checks that another subject can still see
that same original. After visibility is restored, the old retired receipt
cannot project or settle again; the fresh receipt can. Two admitted records
for the same atom are ambiguous even if only the selected one is visible.
An additional control covers a duplicate report that was never admitted.
Check `python -m unittest tests.test_snapshot_visibility_handoff_dev`.
Fixed synthetic diagnostics only: no production access control, concurrency,
general proof/support matching, external disclosure, delivery guarantee or
new measurement.
