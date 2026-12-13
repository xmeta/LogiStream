# Research registry / #104

`registry.json` schema v2 is a versioned initial registry for selected
current-status claims. The six sections (architecture, hypotheses, claims,
experiments, acceptance, paper_mapping) form one JSON document to keep
cross-reference changes atomic. JSON avoids adding a YAML parser dependency.
The historical paper and results are not rewritten. The Japanese
[v0.2 research-status supplement](../docs/LogiStream_Research_Status.md)
is a partial bridge, not a complete revised paper.

Run from the repository root, with Python 3.13 and no third-party dependencies:

```sh
python -m reproduction.verify_research_registry
python -m unittest tests.test_research_registry -v
```

## Evidence contract

Keep stable IDs and distinguish research-hypothesis decisions from component
implementation/adoption status. A `RESULT_REPORT` must pin at least one
result artifact under `results/`; a `PLAN` can document a prospective
protocol but cannot by itself support an experimental decision, observation
or adoption. The selected result set is not an exhaustive inventory of
all raw rows, trained weights, logs, or external inputs.

A report's `snapshot` records the repository observed at registration,
not the experiment's execution commit. Each report and selected artifact
is pinned by its exact Git blob SHA. Artifact `execution_commit` and
`version_source` distinguish:

* `RESULT_HEAD`: a full commit recorded in the artifact's top-level JSON
  `head`, verified by the gate.
* `REPORT`: a commit resolved from an execution identifier cited in the
  pinned report. The reviewed REPORT_EXECUTIONS contract in the validator
  fixes evidence ID, report path, artifact path and resolved full commit for
  each of the six current REPORT artifacts. Registry-only swaps, omissions,
  and downgrades to UNRECORDED fail. Full citations require all 40 digits;
  only genuinely short citations permit seven-digit matching. New REPORT
  pairs require checking the original report's artifact association and
  resolving its cited commit. Offline checks do not establish live commit
  existence or ancestry.
* `UNRECORDED`: no verified execution commit recorded for this artifact;
  the field must be null. In particular, do not substitute the observed
  snapshot or a planning/selection commit for the execution commit.

A non-null decision binds a pinned JSON artifact's top-level status to a
specific hypothesis referencing that report. Stage B (#55) has a mandatory
contract: E-STAGEB must bind results/stage-b/decision.json to H-CD, and LS-CD
must retain that hypothesis and evidence reference. Deletion or reassignment
fails even if registry and paper status are edited together. Other experiments
may add explicit contracts. This is a status consistency check, not a fresh
statistical analysis.

CI checks current bytes against pinned Git blob SHA, not the existence or
ancestry of the referenced snapshot. Use a clean LF checkout for byte-exact
comparison. If a report changes, review the change, retain its previous
committed version and update the pin and affected claims explicitly. Do not
silently overwrite prior experimental results. Keep separately recorded source
hashes, environments and commands in their reports; this initial registry
does not yet normalize all such metadata or recompute their claims.

## Paper and acceptance contract

Issue numbers are positive unique identifiers within each record; the offline
gate does not check live GitHub status. Policy and unexecuted proposals may
reference Issues rather than result evidence. Update the mapped Markdown
marker, status and exact claim sentence alongside each registry change.
A green gate is not proof of scientific truth, complete paper coverage,
genuine independent approval or formal acceptance. Unmapped prose remains
subject to semantic review. Do not adopt untested mechanisms based on this
registry.

Retain the exact-head CI / independent reviewer / main regression / Issue
synchronization contract. The full revised paper and comprehensive claim
mapping remain follow-up work under #104.
