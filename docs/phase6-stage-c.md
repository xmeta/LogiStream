# Phase 6 Stage C: #56 adaptive recurrent depth, frozen manifest

Status: manifest frozen at the merge commit of PR #67 (written 2026-12-13
JST; base commit e07179c); results recorded in section 9 (outcome:
UNRESOLVED). Design: [phase6-recurrent-research.md](phase6-recurrent-research.md)
§4 and §9 row #56. "Stage C" names this #56 experiment; the design's §9
stage letters are not reused. Scope: the adaptive-depth half of #56. The
transactional workspace (snapshot/tip/request capture, isolated
workspace, publication check) is a separate change with its own tests and
no performance claim.

## 1. Motivation

In [Stage B](phase6-stage-b.md) the 20-seed `perdepth` models needed
57.4/33.6/25.0/25.4/21.0 firings on average to the first proof at
R = 1/2/4/8/16 (dev positives), so most of the gain of R = 16 over R = 4 is
small while each loop costs a full pass over atoms and rules. Hypothesis:
a calibrated stop on the recurrent state reduces total logical cost by at
least 10% at no more than 1 pt accuracy loss versus the same model at its
full depth.

## 2. Data, models and budgets (all reused, nothing retrained)

Stage B weights `results/stage-b/perdepth-seed{0..19}.npz`, cells G/H/I,
per-cell budgets B = 8/16/16 rule firings and the full depth R_full = 16
(Stage B's R*). Dev: indices 200..399 (Stage B's dev). Test: a fresh range,
indices 500..999 per cell, generated only after §5's selection is
committed (Stage B used test 0..499). Leakage: `shape` collisions with
Stage A train indices 0..63,999 and with Stage B test 0..499 are reported
per cell; colliding tasks are kept and also scored separately. Secondary
shift check: the six Stage A cells, test indices 500..999, with Stage A
budgets, same selected thresholds (no recalibration); their `shape`
collisions with Stage A train 0..63,999 and Stage A test 0..499 are
reported the same way.

## 3. Routes

All routes score every rule once from the initial snapshot and then call
`guided_search.search(..., budget=B, fair_every=0)`. Scores only order;
VERIFIED needs the checker; NONDERIVED needs saturation; a stop rule never
accepts anything. All recurrent computation runs in float32 (the stored
weights' dtype); delta and change are computed in float64 from the float32
tensors.

* fixed (comparator): l_16.
* adaptive (primary): run the shared block r = 1, 2, ...; h_r is the
  LayerNorm output of loop r (the a x D tensor passed to `rule_state`),
  l_r the head logits of loop r. No check at r = 1. After each r >= 2
  compute delta_r = ||h_r - h_(r-1)||_F / (||h_r||_F + 1e-12) (Frobenius
  norm over all a x D entries) and change_r = total variation
  0.5 * sum |softmax(l_r) - softmax(l_(r-1))| over all rules (the candidate
  universe is the fixed rule set, so C_r = C_(r-1) always). Stop at the
  first r with delta_r <= tau_d and change_r <= tau_c, or at r = 16
  unconditionally; score with l_r. A nonfinite delta or change counts as
  "not converged". Minimum stop depth is therefore 2.
* secondary: fixed R in {1, 2, 4, 8}; iterative deepening by proof: one
  recurrent pass that continues h (16 loops at most, never restarted),
  with the head and a search (full budget B each) at R = 1, 2, 4, 8, 16;
  it stops at the first VERIFIED or NONDERIVED, or after R = 16; all loops,
  heads and firings of every stage counted; slice; direct (exact checked
  evaluator).

## 4. Logical cost (manifest weights, enforced counts)

Weights are multiply-accumulate counts of the forward pass
(`stage_a_model.Recurrent`, D = 32, MLP hidden 64), fixed here before any
Stage C data exist; lower-order terms (body gathers, scatter adds,
LayerNorm, GELU) are omitted for every route alike. For a query with a
atoms and n rules:

* embedding = 10 D a = 320 a (once, every route);
* one loop = 8192 (a + n) (message MLP 3D x 64 + 64 x D per rule, update
  MLP the same per atom);
* one head evaluation of all rules = 2D n = 64 n;
* one stop check = 3D a + 3 n = 96 a + 3 n (difference and two norms over
  a x D; two softmaxes and a TV sum over n);
* one rule firing in search = 1 (scores are precomputed once per query).

fixed: 320a + 16 * 8192(a+n) + 64n + firings. adaptive at stop depth r:
320a + r * 8192(a+n) + r * 64n (the head runs every loop to get l_r) +
(r-1)(96a + 3n) + firings. Iterative deepening sums its loops, heads and
firings. The head and check terms are under 1% of a loop, so the ratio is
close to (mean stop depth)/16; because adaptive pays a head and a check
every loop (about 1.009 x fixed at r = 16), SUPPORTED needs an (a+n)-weighted
mean stop depth of about 14.3 or less. fixed is charged one head (64n)
although the implementation computes the head every loop; this favours the
comparator. The design §9 row #56 says "unit weights in manifest"; this
manifest deliberately replaces unit weights by MAC weights (a deviation
from the design's wording, not its metric). Wall time and RSS are observations only.

Disclosure: an earlier draft used unit weights (loop = a + n, head = n,
check = a + n), which roughly doubled adaptive's fixed overhead. A review
probe (seed 0, dev 200..229, stop depths and delta/change medians only, no
accuracy) showed that the earlier grid rarely stopped before r = 15 in
cells G and I. That probe motivated the weights above and the wider grid
in §5; it used Stage B dev only and no test data.

## 5. Calibration on dev (then committed before test)

All 20 seeds, dev 200..399, all three cells. Grid tau_d, tau_c in
{0.003, 0.01, 0.03, 0.1, 0.15, 0.2, 0.3} (49 pairs). For each pair compute
the seed-mean, cell-mean dev accuracy difference (adaptive minus fixed, all
queries, at B) and the dev cost ratio (sum of adaptive cost / sum of fixed
cost over all seed-task pairs of the three cells). Select the pair with the
lowest dev cost ratio among pairs whose dev accuracy difference is
>= -0.5 pt (stricter than the test constraint). Ties: smaller tau_d, then
smaller tau_c.

Pre-specified dev outcomes (decided now, before calibration):

* If no pair is admissible, or the selected pair has dev cost ratio
  >= 0.90, test is not generated and #56 is recorded as REFUTED (dev
  only): no stop rule in the grid reaches the 10% target at the accuracy
  constraint. This is weaker than a test refutation and is reported as
  such; the label "REFUTED (dev only)" is always used in full in
  results, issues and README.
* Otherwise the selection (pair, dev ratio, dev accuracy difference, dev
  SHA-256) is committed and test is generated.

## 6. Primary decision

Primary metric (design §9 row #56): total logical cost ratio,
adaptive / fixed, same model, same B and loop cap 16, paired per (seed,
task), all queries of the three cells pooled, computed as sum of adaptive
cost / sum of fixed cost. Constraint: checked accuracy difference
(adaptive minus fixed, all queries, cell mean). Intervals: one two-level
bootstrap (10,000 replicates, generator seed 56; resample the 20 seeds,
then tasks within each cell, shared across seeds; the same draw for both
routes); each replicate recomputes sum adaptive / sum fixed and the
accuracy difference, giving 95% percentile intervals. This manifest
schedules one interval-based primary comparison, m = 1.

SUPPORTED iff ratio UB < 0.90 and accuracy-difference LB > -1 pt.
REFUTED iff ratio LB >= 0.90, or accuracy-difference UB < -1 pt.
Otherwise UNRESOLVED. Any wrong VERIFIED/NONDERIVED invalidates the run
(UNRESOLVED until fixed and the whole test is rerun). A missing seed or a
process over its 900 s ceiling makes the result UNRESOLVED; seeds are not
added or replaced after test results exist.

Reported without status: per-cell cost ratio (required, since the pooled
ratio weights cell I, a + n about 500, about twice G and H), per-cell
accuracy, positive coverage, stop-depth distribution, cost components,
fixed shallower depths, iterative deepening, slice and direct cost, the
shift check on Stage A cells, collision-stratified metrics, and counts of
premature stops (adaptive stopped at r < 16 and failed a query that fixed
solved) and of late-better stops (the reverse). Beating the fixed neural
route alone changes no default; the exact direct evaluator is expected to
remain cheaper (#44). For reference, Stage B test accuracy at R = 4 was
5.8/3.8/3.2 pt below R = 16 in G/H/I, so the room for shallow stops is
small.

Firings: VERIFIED counts firings to the proof; UNKNOWN counts B;
NONDERIVED counts the saturation firings (0 in G and I, whose negatives
saturate trivially).

## 7. Tests before test generation

Stop-rule unit tests on synthetic state and logit sequences: immediate
convergence (stops at r = 2), never-converging oscillation (period 2) that
must run to 16, a false fixed point (delta small while change large and the
reverse: both thresholds are required), nonfinite states, a single-rule
task (TV is 0), and, with negative thresholds, outcome and firings equal to
fixed R = 16 and with infinite thresholds equal to fixed R = 2 (cost is not
equal: adaptive also pays heads and checks). Cost accounting tests on
hand-sized tasks. Iterative-deepening tests: stop on NONDERIVED, 16 loops
at most.

## 8. Reproducibility and integrity

* Data hashes: the Stage C dev SHA-256 (same definition as Stage B) must
  equal, per cell, `dev_sha256` in `results/stage-b/selection.json`, otherwise the run
  stops. The test 500..999 SHA-256 per cell and the Stage A shift-cell
  SHA-256 are recorded in the results.
* Weights: the 20 weight files are hashed with `weights_sha` and must match
  `weights_sha256` of the corresponding run in `results/stage-b/train.json`,
  otherwise the run stops.
* Processes: one fresh process per (cell, seed) for dev and for test, each
  with a 900 s ceiling enforced by the parent (a timeout or a missing
  result is recorded, never silently dropped).
* Timing: one warm-up query per process, discarded; route order alternates
  fixed-first / adaptive-first by seed parity; torch single-threaded.
* Archives are written once; any supplementary data use a new replay ID
  and never overwrite them.

## 9. Results (recorded)

Harness: `logistream/core/adaptive_depth.py` (stop rule, MAC weights),
`logistream/experiments/stage_c.py`, decision
`reproduction/stage_c_decision.py`, tests `tests/test_adaptive_depth.py`,
`tests/test_stage_c.py`, `tests/test_stage_c_results.py`. All 20 weight
hashes matched `results/stage-b/train.json`, and the dev SHA-256 of G/H/I matched
Stage B. There were no missing processes: dev processes took at most 4 s and test
processes at most 10.1 s, against the 900 s ceiling.

Dev calibration (`results/stage-c/selection.json`, committed in 78cd585
before test generation): selected tau_d = 0.3, tau_c = 0.03, with dev cost ratio
0.798 and dev accuracy difference -0.31 pt (admissible >= -0.5). The selection
lies on the upper edge of the tau_d grid. Every pair with a lower dev
ratio lost more than 0.5 pt.

Test (indices 500..999, 20 seeds; `test-rows.json.gz`, `test-meta.json`,
`decision.json`):

**Primary (#56): cost ratio 0.808, 95% [0.771, 0.843]. Accuracy difference
-0.31 pt, 95% [-1.09, +0.54]. UNRESOLVED.** The cost target is met (UB <
0.90), but the accuracy lower bound misses -1 pt by 0.09 pt, so the result is
neither SUPPORTED nor REFUTED (m = 1). There were 0 wrong VERIFIED or
NONDERIVED outcomes on any route or cell, and 0 `shape` collisions with
train or earlier test ranges in any cell.

| cell | B | fixed acc | adaptive acc | cost ratio | mean stop | premature / late-better | deepening acc | deepening cost | slice acc |
|---|---|---|---|---|---|---|---|---|---|
| G | 8 | 0.799 | 0.798 | 0.831 | 13.2 | 116 / 110 | 0.855 | 0.278 | 0.780 |
| H | 16 | 0.383 | 0.382 | 0.604 | 9.5 | 26 / 22 | 0.429 | 0.696 | 0.384 |
| I | 16 | 0.828 | 0.820 | 0.889 | 14.1 | 191 / 109 | 0.937 | 0.194 | 0.910 |

The direct checked evaluator decides every test query correctly, with a
median time of 0.06-0.08 ms in G/H/I. Wall time, an observation only (CPU,
one thread, median per query in G/H/I), is 5.97 ms for the 16-loop model
forward pass and 6.70 ms for the adaptive one: per-loop stop checks in
NumPy cost more wall time than the loops they save in G (5.52 vs 6.53 ms)
and I (8.99 vs 11.05 ms), while H is faster (5.18 vs 4.26 ms). Over all
nine cells the medians are 4.2 and 2.9 ms. The logical cost model counts
MACs, not this wall time. On the Stage A shift cells A-F (secondary, thresholds not
recalibrated), the cost ratio is 0.468 and the accuracy difference is +0.04 pt.

Interpretation and limits.

* The calibrated stop cuts the logical cost by about 19% on the deeper G/H/I
  cells and by about 53% on the shallower Stage A cells. The point loss is
  about 0.3 pt. The preregistered accuracy constraint is not established,
  however, so #56's adaptive-depth hypothesis is UNRESOLVED, not supported.
  Most of the risk is in cell I, where premature stops (191) outnumber
  late-better stops (109).
* Iterative deepening by proof is more accurate than both fixed and
  adaptive in G, H and I (+5.6/+4.6/+10.9 pt over fixed). Its logical cost
  is lower than both in G and I (0.278 and 0.194 of fixed), but in H it is
  lower than fixed only: 0.696 against adaptive's 0.604. This result is secondary and carries no status. Deepening also does
  not run at the same budget: each stage searches with the full budget B,
  so it may spend up to 5B firings. It is a candidate for a separately
  preregistered test, not a finding of this manifest.
* Deviations and gaps, disclosed: `bounded_map` uses a `multiprocessing`
  pool of four workers that are reused across (cell, seed) jobs, not a
  fresh process per job (the computation is deterministic and each job
  discards its own warm-up). `reproduction/stage_c_decision.py` was
  committed with the test results (1c4e708), not before test generation;
  it implements section 6 as written and `tests/test_stage_c_results.py`
  recomputes the selection independently. Not reported: positive
  coverage, the cost split into components, the cost of slice and direct,
  and the cost of fixed R = 1/2/4/8 (their accuracy is reported).
  Collision-stratified metrics are moot because there are 0 collisions.
  Test SHA-256 is recorded from the seed-0 process of each cell.
* Positive coverage (share of VERIFIED-expected test queries proved),
  fixed / adaptive: G 58.7 / 58.6%, H 64.9 / 64.8%, I 62.3 / 60.5%. The
  1.8 pt drop in I agrees with the premature-stop count above.
* Review follow-up (PR #144, after the results; the decision is unchanged
  and `tests/test_stage_c_results.py` still recomputes `decision.json`
  byte-for-byte): `stage_c_decision.py` now treats an UNKNOWN outcome of the
  direct checked evaluator as invalid, refuses a test-meta selection that
  differs from the committed `selection.json`, and has branch tests
  (`tests/test_stage_c_decision.py`). The 900 s ceiling is checked by the
  parent after each job rather than by killing the process, and a worker
  that raises `SystemExit` is recorded only as a timeout after the pool's
  overall wait; neither occurred in this run.
* Synthetic Horn tasks, one architecture, CPU. The exact direct evaluator
  remains far cheaper than any neural route, and no default changes (#44).
