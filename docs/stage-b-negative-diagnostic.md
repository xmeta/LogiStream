# #69: Stage B H-cell negative saturation diagnosis

Status: **EXPLORATORY / UNRESOLVED** for system-level crossover. This is a
post-hoc diagnostic on an exposed archive, not a new independent test, a
same-budget comparison, a change of default, or a new decision for #55.
Stage B's primary REFUTED decision and all historical files remain intact.

## Reproduction and results

Source: [Stage B manifest](phase6-stage-b.md), fixed source commit
`e07179c82a71a120e75bffbe689d17acc152eb3d`, archive Git blob
`7498ea7644269d2f92f0e478e071b0a558cbdf2d`. The four reference modules
used for this replay have identical blobs at that source and the development
baseline: proof_tasks `929dd777e8e220a86ee5d82de6a9a09f839b5a9a`, semantic_core `48374f835b3554c767af78c69c5a308b1169def4`,
guided_search `ca2252faaeaf1d85bc931ffd4fa682b878f71977`,
demand_core `725f91930c5121b7e335c0e22d8306391e194ed3`.

```sh
python -m reproduction.stage_b_negative_diagnostic > /tmp/h-diagnostic.json
cmp /tmp/h-diagnostic.json results/stage-b-negative-diagnostic.json
python -m unittest tests.test_stage_b_negative_diagnostic -v
```

The script checks the archive identity and all 500 H slice rows, regenerates
H with the fixed generator and compares all 500 labels to the independent
naive fixpoint. For each of the 259 negative tasks it compares complete
full-graph saturation, bounded FIFO (16 firings) and the existing checked
demand evaluator. On negatives the number of full-graph firings is independent
of order; the bounded result agrees with every archived H negative slice
status. All 259 complete evaluations agree with the independent least model.
The 242 archived UNKNOWN negatives are a selected subset (not 4,840
independent tasks; the latter repeats 242 tasks over 20 model seeds).

| Counter on these 242 tasks | min | median | max |
| --- | ---: | ---: | ---: |
| All rules | 46 | 108 | 281 |
| Full-graph firings | 17 | 66 | 225 |
| Demand-selected rules | 7 | 25 | 54 |
| Demand rule firings | 0 | 10 | 29 |
| Demand backward body visits | 11 | 40 | 94 |
| Demand forward body visits | 2 | 24 | 62 |

See the new per-task [result JSON](../results/stage-b-negative-diagnostic.json).
Full-graph firings add unique derived atoms; the demand counter may count
multiple rules with the same head. They are **not identical work units**.
Demand's index construction, slicing, proof checks, allocations and runtime
are not represented by its firing count. No latency, RSS, equal-budget
improvement or generally superior architecture is inferred. NONDERIVED is an
evaluator's saturation report, not a standalone checked negative certificate.

## Why ranking alone cannot solve this failure

For a finite positive ground Horn snapshot S with initial facts F and least
model L, complete forward search adds one new atom per firing. If q is not
in L, every valid full-graph ordering requires exactly |L minus F| such
firings; a budget below that number cannot yield NONDERIVED by this search.
This follows from sound monotone rule application and completeness at agenda
exhaustion. It does not apply unchanged to nonmonotone or unbounded logics.

For a query q, construct the least backward-closed set A containing q and
every body atom of every rule whose head belongs to A. Select all such rules
and initial facts in A. By induction on fixpoint iterations, the restricted
least model agrees with the full least model on A. Thus unrelated forward
distractors can be removed *without* changing q's entailment, provided the
slice is complete, including all alternative rules, cyclic dependencies,
and all body atoms. The existing Index evaluator is a strong control. A
partial/heuristic slice or exhaustion is UNKNOWN, not NONDERIVED.

## Prospective #69 comparison (protocol draft; not preregistered or executed)

Before accessing any fresh evaluation data, freeze a manifest specifying
generator version, disjoint development/calibration/test seeds, graph scale,
branching, alternative paths, irrelevant versus relevant distractor density,
negative closure sizes, model/checkpoint hashes, timeout/RSS limits and
measurement method, effect/noninferiority margins and decision rules. Preserve
the original Stage B manifest and all results. Use the exposed H cases only
for debugging and hypothesis generation.

1. Exact indexed demand alone (strong symbolic baseline); additionally full
   saturation and other appropriate indexed/semi-naive or incremental controls.
2. Cheap complete-slice-based search followed by residual-budget symbolic
   continuation, sharing valid state only within the same snapshot/query.
3. Same initial route followed by residual-budget w0, fixed CD, and
   w_margin independently, with the same legal candidate set, checker and
   stopping semantics. Include model initialization and score production.
4. A further multi-neural fallback only as a separate ablation, including
   shared and repeated scoring, with no additional total budget. Compare
   negative saturation separately from positive proof discovery.

For every route and input, measure end-to-end CPU latency (p50/p95, cold and
warm separately), peak process RSS, indexing, model/scoring, exploration,
checking, fallback and timeout/OOM. Reserve time for verification; on failure
or resource exhaustion return UNKNOWN. Measure wall-clock/process limits
using an explicit external enforcement mechanism; logical counters are not
hard resource limits. No oracle label or future data may select a route.
Use one independent reference oracle and the same proof checker. Report
verified positives, complete nonderivations, UNKNOWN, wrong positives and
wrong negatives, paired uncertainty by task and model seed, and failures.
Any wrong decisive result blocks adoption. Report Pareto/crossover and
negative results; no adoption from this exposed archive. Reference #44, #56,
#69, #70, #104 and #122. New model training, dependencies and GPU experiments
are not part of this diagnostic.
