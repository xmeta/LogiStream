# Phase 6 Stage B: #55 Proof-LoopCD confirmatory manifest

Status: EXECUTED, #55 primary comparison **REFUTED** (§8). Manifest for the #55 confirmatory comparison (frozen at the merge commit of this document;
written 2026-12-13 JST; base commit bdb459a). Data were generated only after
the manifest was frozen (§8). Design: [phase6-recurrent-research.md](phase6-recurrent-research.md)
§3, §9 row #55; prerequisite [Stage A](phase6-stage-a.md) (gate PASS).
"Stage B" here names this #55 confirmatory stage; it is not the design's
§9 "Stage B (#56)", which remains a later, separate stage.

## 1. Why a new family

Stage A's in-distribution cells leave at most 1.12 pt between the w=0 model
and the best observed ordering, so a +3 pt contrastive gain cannot occur
there. A probe of three deeper cells on dev indices 0..149 with the Stage A
seed-0 models (exploration that motivated this manifest; not evidence and
not reused for any selection) showed mean firings to the first proof on
positives: slice 9.6-14.8, overlap 71-156, random 92-204, and model routes
whose cost is **non-monotone in depth R** (for example `perdepth` on the
deepest cell I: 78.1/22.5/34.5/125.9/154.2 at R=1/2/4/8/16). Per-query
early-correct/late-wrong cases were not measured; the aggregate only shows
that a later pass can order worse than an earlier one, the situation
LoopCD targets. Stage B evaluates the frozen Stage A architecture and
training on these deeper, out-of-distribution proof depths.

## 2. Tasks

Generator `horn-tasks-v1` (unchanged). Train on the six Stage A cells only
(same batch stream rule). Evaluate on three Stage B cells:

| cell | depth | branch | distractors | constants |
|---|---|---|---|---|
| G | 8 | 1 | 4 | 20 |
| H | 6 | 2 | 3 | 24 |
| I | 10 | 1 | 6 | 24 |

The atom pool cannot run out: counted from `generate()`, the worst case
(two full target trees plus every distractor group at maximum length) is
305, 1,576 and 681 atoms for G, H and I, below the pools of 4 x 20^2 = 1,600,
2,304 and 2,304.

Negatives in branch-1 cells are trivial: removing the single leaf of each
chain empties the fact set, so G and I negatives reach NONDERIVED with zero
firings under every order (review check on dev 0..199: 100/100 and 94/94), and in every cell
a negative's firing count is order-independent (it must saturate). Negatives
therefore cannot distinguish orders. The budget rule therefore uses
positive coverage (a disclosed deviation from the design's "w=0 dev
accuracy" window, §5); the primary metric keeps the design's
full-population checked accuracy (§6).

Dev: indices 200..399 per cell (disjoint from the probe's 0..149). Test:
indices 0..499 per cell, generated only after §5's selection is committed.
SHA-256 of the concatenated task fingerprints is recorded per cell for dev
and test. Leakage: `shape` collisions between train indices 0..63,999 of
every Stage A cell and the Stage B test tasks are reported per cell;
colliding test tasks are kept and also scored separately.

## 3. Models

Stage A architecture, `perdepth` training (Stage A's dev selection), all
hyperparameters and the batch stream exactly as Stage A §3, with 20 model
seeds 0..19. Seeds 0..4 are retrained and their weight SHA-256 must equal
Stage A's (CPU, one thread); a mismatch is reported and the retrained
weights are used. CPU training, 30-minute ceiling per run; evaluation
processes 900 s each (split by cell or seed if needed). A run over a
ceiling is recorded as a timeout and is not rerun with changed settings;
its seed counts as missing (never replaced), and a missing seed makes the
primary result UNRESOLVED.

## 4. Routes

For a trained model, per-depth logits l_1..l_16 are computed once per query.

* base: score = l_R.
* CD (logits): score = l_R + w (l_R - l_j), 1 <= j < R.
* hidden CD: h_CD = h_R + w (h_R - h_j), score = H(h_CD). The head is affine
  on [h_head, mean h_body], both linear in h, so hidden CD equals logits CD in
  real arithmetic (the head is applied to h_CD directly; LayerNorm is not
  re-applied, and the bias passes through as (1+w)b - wb = b); it is
  computed only for an equivalence test (maximum absolute difference
  reported), not as a separate comparison.
* w_margin (secondary): w = w_max max(0, 1 - margin/m_0) per query, with
  margin = top1 - top2 of l_R over all rules, w_max and m_0 fixed on dev.
  No certified error bound E_R, E_j exists for this model, so the #59 cap
  w_bound is unavailable; every CD route is labelled HEURISTIC.
* controls: fifo, random, overlap, slice, direct (exact checked evaluator).

All routes use `guided_search.search` with the same budget and
`fair_every=0`; scores only order; VERIFIED needs the checker; R=1 or w=0
is exactly the base route.

## 5. Selection on dev (in this order, then committed before test)

All selection uses all 20 seeds and dev indices 200..399; "positive" means
the oracle labels the query VERIFIED.

1. R*: the depth in {1, 2, 4, 8, 16} with the lowest seed-mean, cell-mean
   number of firings to the first proof on dev positives (unbounded budget)
   for w=0. Ties: smaller R. This picks the strongest w=0 depth, so the
   comparator is not weakened.
2. B per cell: the smallest budget in {8, 12, 16, 24, 32, 48, 64, 96, 128,
   192, 256} at which the w=0, R* seed-mean dev positive coverage lies in
   [50%, 95%] (a disclosed deviation from the design's "w=0 dev accuracy"
   window, see §2). A cell with no such budget (including one that jumps over
   the window) is excluded from the primary comparison and reported; if
   all three cells are excluded, #55 is UNRESOLVED.
3. (j, w): j in {1, 2, 4, 8} with j < R*, w in {0.25, 0.5, 1, 2},
   maximizing the seed-mean, cell-mean dev positive coverage at B minus
   that of w=0 (cells from step 2 only; positive coverage differs from the
   full-population primary only by each cell's positive fraction). Ties: smaller w, then larger j.
   The best pair is selected even if its dev gain is <= 0. If R* = 1, no CD
   configuration exists and #55 is UNRESOLVED (not testable at the
   selected depth); test is not generated for the primary comparison. The
   j grid extends the design's initial j=1 and is disclosed as such.
4. w_margin (secondary): w_max in {0.5, 1, 2}, m_0 in {0.5, 1, 2} at R*, j,
   maximizing the same dev objective; ties: smaller w_max, then smaller m_0.

## 6. Primary comparison and decision

Primary metric (the design's, unchanged): checked accuracy difference
(percentage points) over all queries, positive and negative, CD at
(R*, j, w, B) minus w=0 at (R*, B), same trained model, paired per (seed,
task), averaged over the included cells (cells excluded in §5 step 2 are
left out of the mean). On negatives the two routes give the same outcome at
the same budget, because saturation fires exactly the closure minus the
facts in any order, so the per-pair difference there is exactly 0 and the
full-population difference equals p x (difference on positives), where p is
the positive fraction. Keeping the threshold on the full population is
therefore stricter than applying +3 to positives: with p near 0.5 it needs
about +6 pt on positives. The positive-only difference is reported as a
secondary without status.

Interval: two-level bootstrap (10,000 replicates, generator seed 55):
resample the 20 seeds, then resample tasks within each cell once per
replicate, shared across seeds; the same draw is applied to both routes;
the cell mean is over the included cells. This manifest schedules one interval-based primary comparison, so
m = 1 and the interval is the two-sided 95% percentile interval.
SUPPORTED iff LB > +3; REFUTED iff UB < +3; otherwise UNRESOLVED
(design §9). Seeds are not added or replaced after test results exist.
Any wrong VERIFIED or wrong NONDERIVED on any route invalidates the run as
a bug (status UNRESOLVED until fixed and the whole test is rerun from
frozen weights). Test size is fixed here at 500 tasks per cell (about 250
positives per cell expected, Binomial(500, ~0.5); the dev and test positive
counts are recorded). No power analysis was done; the interval width is
reported as observed, and a wide interval yields UNRESOLVED.

Reported without status: per-cell accuracy, positive coverage, UNKNOWN,
wrong VERIFIED/NONDERIVED (any nonzero count is a blocking bug), mean
firings and scores requested, the strongest neural control (w=0 at the
best R on test, flagged as test-selected), w_margin, slice and direct cost,
hidden/logit equivalence, training cost, and scoring wall time (secondary
only: CPU, one thread, warm, median over the first 100 test tasks per
cell, model and direct measured alternately per task; environment
dependent and excluded from exact replay). Beating w=0 alone does not change any
default; system comparison remains under #44 and the design's default-change
rule, against which the exact direct evaluator is expected to remain
cheaper on this family.

## 7. Counterexamples and tests (before test generation)

Unit tests for: R=1 and w=0 reduce to base exactly; CD with j=R rejected;
nonfinite w rejected; ties keep lowest legal ID; candidate-set alignment by
rule index; hidden/logit equivalence on random affine heads; early-correct/
late-wrong and reinforcing-wrong synthetic logits show CD can help and can
hurt; zero budget; no proof; cycles (existing search tests).

## 8. Results (recorded)

Training: 20 `perdepth` seeds on CPU (one thread per process, four
processes), 69-83 s each; seeds 0..4 reproduce Stage A's
weight SHA-256 exactly (`results/stage-b/train.json`).

Dev selection (`results/stage-b/selection.json`, committed in 128a052
before test generation): mean firings to the first proof on dev positives
by R = 1/2/4/8/16: 57.4/33.6/25.0/25.4/21.0, so R* = 16. Budgets
G/H/I = 8/16/16; all three cells included. Selected j = 2, w = 0.5
(dev positive-coverage gain +1.51 pt); w_margin w_max = 2, m_0 = 1.
Dev positives G/H/I: 108/94/102.

Test (500 tasks per cell; positives 261/241/245; 0 shape collisions with
train in every cell; evaluation processes 66-108 s; rows
`test-rows.jsonl.gz`, decision `decision.json` by
`reproduction/stage_b_decision.py`). Accuracy at B, 20-seed mean for model
routes:

| cell | B | positives | w=0 (R*) | CD | w_margin | slice | overlap | best w=0 depth (test-selected) |
|---|---|---|---|---|---|---|---|---|
| G | 8 | 261 | 0.787 | 0.810 | 0.813 | 0.794 | 0.478 | 0.787 |
| H | 16 | 241 | 0.335 | 0.337 | 0.340 | 0.346 | 0.036 | 0.339 |
| I | 16 | 245 | 0.829 | 0.834 | 0.835 | 0.918 | 0.510 | 0.829 |

**Primary (#55): CD minus w=0 = +0.97 pt, 95% interval
[+0.04, +1.89] (m = 1). UB < +3, so the #55 hypothesis is REFUTED**
for this family and configuration. Wrong VERIFIED/NONDERIVED over all rows:
0.

Secondary, without status: positive-only difference
+1.89 pt [+0.01, +3.71]; w_margin minus w=0
+1.18 pt [+0.07, +2.21]. Hidden/logit CD maximum absolute
difference (seed 0, 50 tasks per cell, float32 forward): 8.6e-06. Median
wall time (CPU, one thread, environment dependent): model logits up to R=16
5.48 ms per query versus 0.13 ms for the complete checked direct
evaluator.

Interpretation and limits.

* Contrastive ordering gives a small gain whose interval excludes zero
  (LB +0.04 pt) but is far below the preregistered +3 pt. The
  positive-only interval also stays below +6 pt, the positive-scale
  equivalent of the threshold.
* Against the exact slice order the model routes are mixed: CD's point
  estimate is above it in G (0.810 vs 0.794; a two-level bootstrap interval
  of that difference includes 0, so they are indistinguishable), w=0 and CD are within 1.1 pt of it in H, and both
  stay about 8 pt below it in I. The direct evaluator answers every query, including the negatives
  that no order can solve within B, at about 1/40 of the model's scoring
  time. No default changes; the system comparison stays with #44.
* Synthetic Horn tasks, one architecture, CPU, out-of-distribution depth.
  This refutes the stated +3 pt adaptation of LoopCD in this setting only;
  it says nothing about LoopCD for language models.

## 9. Post-merge audit (PR #66 follow-up)

A post-merge review of PR #66 found evidence gaps: the decision checked only
the count of unique keys (an index of -1 in place of 0 passed and aliased
index 499), `Pool.map` enforced neither the 900 s ceiling nor
missing-seed UNRESOLVED, `_dev_cell` stored firings without checking that
the unbounded run was VERIFIED, test rows lacked `scored`/`reason`, direct
outcomes were not recorded, and per-route and collision-stratified outputs
were missing. The original archives (`selection.json`, `dev-raw.json.gz`,
`test-rows.jsonl.gz`, `test-meta.json`, `decision.json`) are unchanged.
Nothing was retuned.

* Code: `reproduction/stage_b_decision.py::validate` requires the exact
  (cell, route, seed, depth, index) set, integer (non-bool) keys in range,
  allowed statuses, firings in [0, B], one expected label per task and,
  when given, agreement with independently regenerated oracle labels; an
  invalid archive yields UNRESOLVED. `stage_b.bounded_map` records a
  timeout, an error or a process over the ceiling instead of dropping it
  (missing seeds are written to `train.json`, missing cells to
  `test-missing.json`); dev firings count only VERIFIED unbounded runs.
  Future test rows carry `scored`/`reason` and direct outcomes.
  Regression tests: `tests/test_stage_b_validation.py`.
* Frozen replay `results/stage-b/replay-1` (written once by
  `python -m logistream.experiments.stage_b replay` at code commit
  917e258; separate from the original archives): all 216,000 test rows
  identical to the original in status, firings, expected and w; every
  unbounded dev run (273,600) VERIFIED with the original firings; test
  SHA-256 identical; the direct checked evaluator decides all 1,500 test
  queries correctly.
* Re-aggregation (`reproduction/stage_b_audit.py`, `results/stage-b/audit.json`):
  strict validation with regenerated oracle labels passes; selection and
  corpus identity hold; the decision recomputes identically:
  **+0.97 pt [+0.04, +1.89], REFUTED**. Wrong decided outcomes against the
  oracle: 0 on every route. No shape collisions, so the non-colliding
  stratum is the full test set.
* Against slice (two-level bootstrap, seed 55, per cell): G: CD minus
  slice +1.59 pt [-3.79, +6.38], w=0 minus slice -0.67 pt [-5.59, +3.64];
  H: -0.91 [-4.32, +1.95] and -1.06 [-3.56, +1.16]; I: -8.40 [-16.09, -1.39]
  and -8.91 [-15.94, -2.55].
* Scope: this is a narrow threshold refutation of the preregistered +3 pt
  gain. It does not show the absence of any effect, and it does not test
  the separate same-quality 25% iteration-reduction objective.
