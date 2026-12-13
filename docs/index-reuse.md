# #69 Python demand control: amortizing the rule-head map

Base `aa6fcac4a5993030fc0c22af2b3541f3b292b389`. This is a research
control for the H-like inputs in #137, not a new algorithm, Rust comparison,
or deployment recommendation. Rust already has PreparedIndex and a revision
benchmark. No production index, solver or CI changes.

From the repository root (Python 3.12, standard library):

```sh
python -m unittest discover -s tests -p test_index_reuse.py
python -m reproduction.index_reuse > local-index.json
```

Compare group counts and SHA-256 to [the run](../results/index-reuse.json),
not timing. The digest streams JSON of query, snapshot identity, status,
proof, evaluation counters and reuse build flag on trial one. Every trial
requires exact route agreement, checks the reuse decision, compares against
the independent full-fixpoint oracle and rechecks positives. NONDERIVED
is an evaluator report, **not** a negative certificate in either route.

## Protocol

First 24 #137 test indices [18800, 18824), same generator configuration.
Each case starts empty-cache, then repeats the same query. Same: identical
snapshot object. Revisions increment version every step, alternating between
the following change on odd steps and original content on even steps:
facts cleared; rules reversed; or all producers of the query removed.
No proof or answer cache. Only the preceding head map is eligible, on
ordered tuple equality including bodies. Identical tuple objects are the
normal hit path; separately materialized equal tuples can cost a linear
comparison. Proof IDs depend on order. Current snapshot identity is always
bound anew; an old proof envelope or wrong root is rejected (unit tests).
This assumes trusted immutable inputs and an unmodified private map.

Four trials alternate route order by task and trial. Each route has its
own fresh snapshots with uncached identities. Wall time covers the batch
loop, binding and lazy identity, equality on reuse, head construction,
slice, propagation, positive checking and row collection. It excludes
generation, snapshot construction/validation, oracle, second verification,
aggregation, startup and final row disposal. Rows are retained per batch.
Times are paired means per query in microseconds, then medians of those
four means, not request percentiles. Single shared process, no enforced
deadline or memory cap, RSS not measured. Scheduling, GC and hash seed
can move these small measurements. Entry counts are head-list insertions
only, not total work or memory. Counts represent one trial, not four
independent samples.

## Observations

This is a subset of the previously timed workload, not a fresh holdout.
Columns show rebuild / reuse. The first query always pays for the map.

| Scenario | Head insertions | Median of means (µs) |
|---|---:|---:|
| Same ×1 | 4,805 / 4,805 | 245.3 / 248.6 |
| Same ×4 | 19,220 / 4,805 | 176.2 / 152.7 |
| Same ×16 | 76,880 / 4,805 | 111.2 / 80.6 |
| Facts ×16 | 76,880 / 4,805 | 224.4 / 197.5 |
| Reorder ×16 | 76,880 / 76,880 | 309.4 / 287.4 |
| Edit ×16 | 76,616 / 76,616 | 227.9 / 232.4 |

Same ×16 and Facts ×16 each avoid 15 of 16 map builds, but fact revisions
still require fresh identity computation. Reordering and editing had zero
hits: any apparent timing gain there is not evidence of reuse. A separate
rerun matched every count and digest but reversed the reorder timing rank.
The fact scenario shares the exact rules object; a separate unit test
exercises equal rules in a distinct outer tuple. No claim about varied
queries, larger rule sets or real-world update frequencies.
