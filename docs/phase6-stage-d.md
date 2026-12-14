# Phase 6 Stage D: #56 iterative deepening at the same firing budget, frozen manifest

Status: manifest, harness and decision script frozen at the merge commit of
the PR that adds this file (PR #166, written 2026-12-13 / 14 JST). Dev run
and outcome recorded in section 9: REFUTED (dev only); no test data were
generated. Design:
[phase6-recurrent-research.md](phase6-recurrent-research.md) §4 and §9 row
#56; predecessor: [Stage C](phase6-stage-c.md) §9. Scope: the adaptive-depth
half of #56 only. Nothing here is accepted by a score: VERIFIED still needs
the checker and NONDERIVED still needs saturation.

## 1. Motivation and hypothesis

In Stage C (test 500..999), "iterative deepening by proof" (one continued
recurrent pass; head and search at R = 1, 2, 4, 8, 16; stop at the first
VERIFIED or NONDERIVED) was 5.6/4.6/10.9 pt more accurate than the fixed
16-loop route in cells G/H/I. It was not budget-matched: every stage searched
with the full budget B, so it could spend up to 5B rule firings, and its gain
may be a portfolio effect of several orderings with more search, not a
property of depth. Stage C's per-depth accuracies support that reading: in I,
R = 8 alone reached 0.720 and R = 16 0.828, while deepening reached 0.937.

H-DEEPEN: at the same total firing budget B and loop cap 16 as the fixed
route, an iterative-deepening schedule is more accurate than fixed R = 16 by
more than 1 pt, without a higher logical cost.

## 2. Data, models and budgets (all reused, nothing retrained)

Stage B weights `results/stage-b/perdepth-seed{0..19}.npz` (hash-checked
against `results/stage-b/train.json`), cells G/H/I with budgets
B = 8/16/16, loop cap 16, float32 forward, the Stage C forward pass
(`stage_c.loops`). Dev: indices 200..399 (Stage B/C dev; dev SHA-256 must
equal `results/stage-b/selection.json`). Test: a fresh range, indices
1000..1499 per cell, generated only after the §5 selection is committed
(Stage B used 0..499, Stage C 500..999). `shape` collisions with Stage A
train 0..63,999 and with earlier test ranges 0..999 are reported per cell;
all tasks stay in the primary analysis. A secondary accuracy difference
is reported for non-colliding tasks only. No shift cells.

## 3. Routes (every route: total firings <= B)

Scores of stage R are the head logits l_R of the continued pass (computed
once from the initial snapshot, as in Stage C). The harness actually computes
all 16 loops and heads once per query and shares the scores. Lazy execution
below describes logical charges only, not measured compute savings.
A schedule S is an
increasing tuple of depths from {1, 2, 4, 8, 16} with |S| = m >= 2. Its
budget split is q = floor(B / m) firings for each of the first m - 1 stages
and B - (m - 1) q for the last stage.

* fixed (comparator): l_16, one search, budget B (the Stage C comparator).
* DR, deepening with restart: for k = 1..m, a fresh `search` from the
  snapshot with scores l_(S_k) and the stage-k budget; stop at the first
  VERIFIED or NONDERIVED; otherwise UNKNOWN after stage m. Loops are
  charged lazily up to the depth of the last stage run, never restarted.
* DC, deepening with continuation: one `search` with total budget B whose
  order uses l_(S_k) while the number of firings so far t satisfies
  k = min(m, 1 + floor(t / q)). The search state (derived atoms, agenda) is
  kept across stages; only the scores change. Loops are charged up to the
  depth of the last stage whose scores were requested (stage 1 is always
  charged).

Grid: all 26 schedules with m >= 2 for each of DR and DC (52 candidates).

Secondary routes (no status): fixed R in {1, 2, 4, 8}; the Stage C
deepening (S = 1, 2, 4, 8, 16, full B per stage, up to 5B firings) against
fixed R = 16 with budget 5B (budget-matched at the larger cap); slice at B;
direct (exact checked evaluator).

## 4. Logical cost

Stage C §4 MAC weights (`adaptive_depth`): embedding 320 a; loop
8192 (a + n); head 64 n per stage reached; firing 1.
No stop checks (the stop is a proof result, not a state test).
fixed = 320 a + 16 loops + 1 head + firings. DR/DC = 320 a + (deepest stage
reached) loops + (stages reached) heads + all firings. The cost ratio is
sum route / sum fixed over all (seed, task) pairs of the three cells.

## 5. Selection on dev (committed before test generation)

All 20 seeds, dev 200..399, G/H/I. For each candidate compute the dev
accuracy difference (route minus fixed, all queries, seed mean then cell
mean) and the dev cost ratio. For each of DR and DC separately select the
schedule with the largest dev accuracy difference among schedules with dev
cost ratio < 1.0; ties: lower cost ratio, then fewer stages, then the
lexicographically smaller tuple. The balanced grid permits ranking on integer
net hits and summed costs before division. Compare 100 times net hits with
the count of pairs for the strict +1 pt gate. Likewise each balanced test
bootstrap draw sums paired net hits before converting to percentage points.

Pre-specified dev outcome per route: if no schedule has dev cost ratio < 1.0
or the selected dev accuracy difference is <= +1 pt, that route is not tested
and is recorded as "REFUTED (dev only)". If both routes are, no test is
generated. Otherwise the selection (schedules, dev differences, dev ratios,
dev SHA-256, weights SHA-256) is written to `results/stage-d/selection.json`
and committed before test generation.

## 6. Primary decision (m = 2, Bonferroni)

For each tested route X in {DR, DC}, paired per (seed, task) on test
1000..1499: accuracy difference X minus fixed (all queries, cell mean over
G/H/I) and cost ratio sum X / sum fixed. One two-level bootstrap
(10,000 replicates, generator seed 57: resample the 20 seeds, then tasks
within each cell shared across seeds; the same draw for all routes and
statistics) gives 97.5% percentile intervals (two comparisons).

Per route: SUPPORTED iff accuracy-difference LB > +1 pt and cost-ratio
UB < 1.0; REFUTED iff accuracy-difference UB <= +1 pt or cost-ratio
LB >= 1.0; otherwise UNRESOLVED.

H-DEEPEN is SUPPORTED iff at least one route is SUPPORTED; REFUTED iff
every route is REFUTED (a "REFUTED (dev only)" route counts as refuted, and
the label says so); otherwise UNRESOLVED. Any wrong VERIFIED/NONDERIVED on
any route, a missing seed, a weights or dev hash mismatch, a test-meta
selection that differs from the committed `selection.json`, or an
incomplete archive makes the result UNRESOLVED (invalid). Archive checks
include: the exact (cell, seed, index) grid, integer non-bool keys in range,
allowed statuses, firings within the route's cap, every (cell, seed) weights
hash for dev and test equal to the 20-seed manifest, one control row per
(cell, task) whose label equals every model row's label, one test SHA-256
per cell across seeds, and no duplicate JSON keys. Seeds are not
added or replaced after test results exist.

Reported without status: per-cell accuracy and cost ratio, positive
coverage, stage reached and stage of success, the secondary routes of §3,
collision-stratified metrics (non-colliding tasks only). Process and direct-control times are diagnostic only;
no route wall-time comparison is made. Beating the
fixed neural route changes no default; the exact direct evaluator is
expected to remain far cheaper (#44).

## 7. Tests before test generation

Schedule enumeration (26 per route) and budget split (sum = B, each stage
>= 1). DR: equals the fixed route for S = (16) with budget B (sanity path,
not in the grid); a stage that proves stops the route; firings sum over
stages and never exceed B; outcome of a stage at budget b equals the
truncation of the budget-B run of the same scores. DC: with S whose depths
all give identical scores, equals the single search; stage switching occurs
exactly at t = q, 2q, ...; total firings <= B; loops charged only up to the
last stage used. Cost accounting on hand-sized tasks. Decision script: all
status branches and boundaries, archive validation (missing, duplicate,
out-of-range, bool keys, firings over budget, bad statuses), direct
UNKNOWN counted as invalid, selection mismatch.

## 8. Reproducibility and integrity

Weights and dev hashes as in Stage C §8. One `bounded_map` job per (cell,
seed) under the 900 s ceiling (checked by the parent; a timeout, an error or
a missing result is recorded, never dropped). Archives are written once to
`results/stage-d/`; supplementary data use a new replay ID and never
overwrite them. The harness (`logistream/experiments/stage_d.py`), the
decision script (`reproduction/stage_d_decision.py`, which prints the
decision and writes `results/stage-d/decision.json` once with `--write`)
and their tests (`tests/test_stage_d.py`) are committed with this manifest,
before any Stage D data exist.

## 9. Results (recorded)

Run: `python -m logistream.experiments.stage_d dev` at code commit
eaefe70 (main after the manifest PR #166), CPU, torch 2.15.0, one
`bounded_map` job per (cell, seed). All 60 jobs completed (at most 5.1 s
each, against the 900 s ceiling); all 20 weight hashes matched
`results/stage-b/train.json`; the dev SHA-256 of G/H/I matched Stage B.
Archives: `results/stage-d/dev-rows.json.gz`, `selection.json`, and
`decision.json` (`python -m reproduction.stage_d_decision --write`).
`tests/test_stage_d_results.py` recomputes the selection from the dev rows.

**Outcome: REFUTED (dev only).** Both routes failed the §5 dev gate, so,
as pre-specified, no test data (1000..1499) were generated. This is weaker
than a test refutation and is labelled as such.

* DC (continuation): the best of the 26 schedules is S = (8, 16), with dev
  accuracy difference -0.64 pt and dev cost ratio 0.808. The next is
  (4, 8, 16) at -1.02 pt and 0.670. No schedule is more accurate than fixed
  R = 16 at the same budget.
* DR (restart): every schedule loses at least 28.2 pt (best (1, 8), cost
  0.337). Splitting B into restarted searches leaves each stage too little
  budget to reach a proof.
* All 52 candidates had dev cost ratio < 1.0, so the cost filter excluded
  nothing; the refutation comes from accuracy alone.

Secondary, dev only, no status (4,000 seed-task pairs per cell):

| cell | B | fixed R=16 at B | fixed R=16 at 5B | Stage C deepening (B per stage) | deepening cost / fixed-5B cost |
|---|---|---|---|---|---|
| G | 8 | 0.772 | 0.978 | 0.833 | 0.308 |
| H | 16 | 0.338 | 0.815 | 0.361 | 0.729 |
| I | 16 | 0.786 | 0.943 | 0.914 | 0.213 |

Interpretation and limits.

* The dev results are consistent with the Stage C advantage of iterative
  deepening (+5.6/+4.6/+10.9 pt, measured on test) being a budget effect:
  at the same total budget B no deepening schedule beats fixed R = 16, and
  at the larger cap 5B the plain fixed route is more accurate than deepening
  in every cell (by 14.5/45.4/2.9 pt). Deepening's lower logical cost at 5B
  is plausibly due to its early stop; early stopping and ordering were not
  separated in this analysis.
* Together with Stage C (calibrated stop: UNRESOLVED, cost 0.808 at -0.31 pt)
  the "adaptive depth saves work at equal quality" claim is not established
  for this model family: depth control changes cost, not the
  quality the search reaches at a fixed budget. The exact direct evaluator
  remains far cheaper than every neural route (#44); no default changes.
* Synthetic Horn tasks, one recurrent architecture (Stage B weights),
  CPU, dev split only.

The regression tests recompute selection and decision from saved dev results,
check the 60 weight keys and SHA-256 syntax, and require the designated
`test-rows.json.gz` to be absent. They do not independently verify model
execution, match digests against weight bytes, or prove that no test data
was accessed.
