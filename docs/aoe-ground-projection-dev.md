# A fixed reasoning-to-evidence flow (Refs #355)

This opt-in synthetic diagnostic connects two existing operations:
the DirectParent's native #56 result handoff and #72's checked proof
projection. The trusted local owner constructs the probe with one actual
Ledger and current tip; the example fixes ancestor(a,b), original record
1, synthetic time 7, and one synthetic model and interval. Delivery carries
only the wait key and genuine native Outcome, not its own proof or context.

Only a forwarded VERIFIED result at the same query, tip and epoch reaches
projection. The projection still runs its own proof and source checks;
if it defers, nothing is returned, and repeating delivery does not call it
again. Native settlement is unchanged.
Run `python -m unittest discover -s tests -p test_aoe_ground_projection_dev.py`.

The interval concerns proof support, not truth probability. This is one
serial owner and at most one downstream call per accepted local delivery.
It is not a product PlanIR, credential, authorization feature, external
delivery system, cross-restart/parallel exactly-once guarantee or cost
measurement. Do not use it on live or protected data.

Only an explicit downstream OK returns a projection. The trusted local
caller may receive supporting paths and origins; these are not cleared for
external transfer or publication. Native logical visits settle before
projection, independently of whether it is called or grants a result.
