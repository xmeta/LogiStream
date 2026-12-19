# AUD-10 diagnostics for registered claims (#104)

`python -m reproduction.audit_registry_claims --claim LS-DELTA` outputs one
registered claim. Omit `--claim` for all 33 existing registry claims. A different
registry blob or unknown ID is rejected. This is not paper-wide coverage.

Each result separates registered assumptions or scope, numerical checks,
evidence identity, external replication, decisions, and limitations. Direct
references are registry edges, not an assertion that a report proves the full
claim. A claim-local report citation carries its direct evidence ID, report blob
and line range; incompatible evidence IDs, altered reports and out-of-range
coordinates are rejected. The line range is not proof of the prose interpretation.
An artifact's recorded execution commit (or null) is separate from
its blob and its report's publication snapshot. A component's acceptance
is not an acceptance verdict on each claim. An unknown check is not a
negative scientific result.

Only LS-DELTA and LS-ORDER-REP rederive selected aggregates from existing
saved data. Per-edit and bulk comparisons for LS-DELTA have separate positive
counts and opposite total-time directions. The first-seed heap ratio is from
a separate Python heap run, not RSS; the recorded total already includes setup. LS-ORDER-REP uses one relation-pair split different from the first trial.
The reported counts select the position method only: H1 and H2 withhold
different forms, and N is the unobserved passive control. They use the same author and generator: the saved checks
are not external replication. The script does not rerun or measure anything,
or independently rederive the reported intervals. It attaches no fresh
numeric or external-reproduction verification to other rows.

### LS-POINT: separate saved-aggregate check

This read-only reaggregation is not an AUD-10 output. It matched 84 displayed
total-time, p95 and Python-heap cells from the [initial](../results/point-reachability-v1.json)
(`97630ee63fdd82e3096cb7936c8847fa4a56cdbc`) and [filter follow-up](../results/point-filter-v1.json)
(`d661869faee2d488f36e91913652b2d007631be6`) Git blobs. Each artifact has six
seeds and four `(split, fixed)` conditions, with 512 query slots per seed and
condition. Each `(seed, split, fixed, method)` has three recorded timing triples.
That is 12,288 queries per method per repeat and 36,864 responses per method over
three repeats on the same inputs, not independent samples.

The initial full-graph, uniform-start gate passed in 6/6 seeds; for two regions
and a fixed start, bidirectional search took 4.38–4.84 times the fastest control's
total time. The filtered follow-up met its gates against plain bidirectional
search in all four conditions (6/6 each). For two regions and a fixed start it
took 1.05–1.26 times the retaining route's total time in all six seeds.

The saved aggregates do not independently verify per-query answers, refusals of
old evidence, batch timings behind p95, or actual execution checkouts. The run
commits attributed in the report are not execution receipts. `OBSERVED` and the
unchanged default stand; this check is neither a benchmark rerun nor a scientific
or production acceptance decision.

Update scope notes against the corresponding report and the exact registry.
The offline pin and selector checks catch input substitution, not misleading
human prose. The source registry, reports, saved results, CI and existing
commands are unchanged.
