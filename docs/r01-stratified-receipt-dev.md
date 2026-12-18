# Synthetic R01 stratified receipt check (#77 AUD-04/08)

Eight self-written positive/rejected-format cases are frozen with slot ID,
frontend, stratum, source digest, ordered question, base identity/version,
and trusted gold before any execution. The actual translator/formalizer and
tally are reused. At scoring, the fixed arm policy and trusted raw bytes
reproduce the expected local verdict, including formal statuses and premise-truth fields.
Mutable receipts are compared with this deterministic reconstruction. Slot
coverage and the source/query/label pairing must match the plan before totals.
Wrong-target acceptance is surfaced as a safety failure, not an abstention
or a successful score. Labels are recomputed from the verdict and fixed gold.

Equal pooled counts can mask a weak subgroup. The fixture-only arbitrary
floor is 2/3 correct determinate results per planned answerable subgroup.
All-abstain is safe in this narrow no-false-acceptance sense, but not useful.
All eight planned inputs stay in the complete-run scope denominator.
Incomplete or mismatched receipts receive no pooled score. NONDERIVED is
a scoped formal outcome, never empirical false.

This is not receipt authentication or a substitute for independently held
human/real-language annotations. No official threshold, prior result,
registry, workflow, or production policy changes. No assets apart from the
self-written fixture are read by these tests. No performance or #77 acceptance.

An unmodified receipt carrying the wrong outer query is rejected even for an
empty reading. An empty-reading verdict can be identical for two queries;
retagging such a receipt to byte-equivalent expected content cannot be
detected. The query field in that case is outer metadata, not proof of
the actual past invocation. Replay detects divergence from the trusted
expectation, not authenticity or forgery in general. The scorer does not
derive or change an arm policy from the receipt.
