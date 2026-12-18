# Claim-bound reward accounting (development only)

This fixed one-question synthetic comparison holds the cost at 7 nominal
units. The legacy acceptance bonus counts unrelated receipts; the quality
numerator only counts a VERIFIED outcome bound to the same claim and version
with an independent accepted receipt. UNKNOWN still contributes one offered
question to the denominator. An unsupported VERIFIED outcome is rejected
before accounting, not excused for a lower score.

Receipt labels are trusted fixture inputs, not authenticated identities or
signatures. No formal evidence is rechecked, no reward is deployed or tuned,
and the arbitrary cost units do not measure performance. This is not #431
acceptance or a general multi-agent evaluation. Run the focused ordinary
unittest discovery with -s tests -t . -p test_claim_bound_reward_dev.py.
