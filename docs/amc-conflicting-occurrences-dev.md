# Comparing active conflict occurrences in development (Refs #96)

This optional local comparison takes a caller-pinned GKR Store, a distinct
reconstructed Store, a fixed pair of UTC observation queries at the same
valid/knowledge cut, and a structurally validated AMC Job. The two Stores
must be quiescent, built using the ordinary Store.append API and have
separate log lists. Both row limits are checked before pinning or scanning.
Only typed synthetic facts for the pair in the existing conditioned
observation vocabulary are in scope.
The trusted A must be completed NO_RESPONSE. A missing B, an eligible
nonconflicting B (including explicit UNOBSERVED), and inability to check
are separate outcomes, not substitute proofs of an active conflict.

The gate checks both Stores through GKR replay and compares ordered record
positions, raw IDs and exact typed-content fingerprints, and then checks
the actual AMC source mapping. It does not take a candidate claims list.
A preserved UNKNOWN or a matching display source is not enough: with two
occurrences supporting one opposing position, dropping one can leave the
conflict unchanged.
Distinct occurrences do not imply independent sources.

Run with `python -m unittest discover -s tests -p test_amc_conflicting_occurrences_dev.py`.
A match is a local diagnostic, not authorization to publish or an AMC
semantic certificate. No retractions, arbitrary predicates or values,
real data, durability, authenticated origins, resource measurement,
or general semantic preservation are claimed. Existing checkers and
defaults are unchanged.
