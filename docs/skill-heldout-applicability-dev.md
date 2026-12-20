# Held-out applicability evidence for a fixed counter skill (#101 / R04)

This exercise never runs a skill. The existing AMC Job validates and commits a
synthetic approximate skill item, and its visible item retains the native
Unknown epistemic state. A read-side comparison reports whether a particular
planned local case has matching labeled evidence; it neither grants execution
authority nor changes the AMC result.

The trusted fixture freezes the package digest, exact item, analysis,
contract/verifier versions, ordered cases with input and postcondition, source
groups, and which whole slots are held out. Training groups come from the
native item's actual source IDs and the trusted fixture mapping, not the
receipt's claimed group. Only bound, applicable, held-out observations reach
the local postcondition evaluation. Missing observation, observed operation
mismatch, wrong binding, training-family reuse, explicit exclusion, failed
postcondition, and local qualification have different statuses. Exact types
matter; a Boolean is not an integer observation. Duplicate or unexpected slots
reject the evaluation instead of increasing its denominator. The fixed example
retains nine planned slots, with two bound postcondition comparisons and one
local qualification.

For a pure read-side count report, call `assess_with_counts(job, plan, observed)`.
It calls the existing `assess` once on that same frozen plan and returns its
unchanged assessment alongside counts. Planned slots retain all statuses,
including non-comparisons. Compared slots are only those reaching the local
postcondition comparison (both pass and fail). Declared units deduplicate
the exact frozen key `(source, family, n, limit, expected)`, separately among
planned slots and among compared slots. No receipt claim supplies that key.
Neither slot nor declared-unit counts measure independent samples or accuracy,
and neither says anything about skill execution or learning effects. The
existing assessor, result API and scoring remain unchanged.

Run the usual targeted offline discovery from the checkout root:
```
python3.12 -B -m unittest discover -s tests -p 'test_skill_heldout_applicability_dev.py'
python3.13 -B -m unittest discover -s tests -p 'test_skill_heldout_applicability_dev.py'
```

The cohort hash detects accidental unchanged reuse between distinct trusted
frozen plans, not forged receipts or a rewritten plan provided by an untrusted
caller. Group labels and expected values are trusted local fixture inputs, not
proof of empirical independence, different people, or authorization. There is
no outside-process replay guarantee, external verifier, training, runtime skill
execution, performance measurement, or general R04/#101 acceptance.
