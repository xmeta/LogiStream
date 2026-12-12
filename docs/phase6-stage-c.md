# Phase 6 Stage C: #56 adaptive recurrent depth, frozen manifest

Status: PROPOSED manifest (frozen at the merge commit of this document;
written 2026-12-13 JST; base commit e07179c). No Stage C data have been
generated. Design: [phase6-recurrent-research.md](phase6-recurrent-research.md)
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
budgets, same selected thresholds (no recalibration).

## 3. Routes

All routes score every rule once from the initial snapshot and then call
`guided_search.search(..., budget=B, fair_every=0)`. Scores only order;
VERIFIED needs the checker; NONDERIVED needs saturation; a stop rule never
accepts anything.

* fixed (comparator): l_16.
* adaptive (primary): run the shared block r = 1, 2, ...; after each
  r >= 2 compute
  delta_r = ||h_r - h_(r-1)||_F / (||h_r||_F + 1e-12) over all atom states
  and change_r = total variation between softmax(l_r) and
  softmax(l_(r-1)) over all rules (the candidate universe is the fixed
  rule set, so C_r = C_(r-1) always). Stop at the first r with
  delta_r <= tau_d and change_r <= tau_c, or at r = 16; score with l_r.
  A nonfinite delta or change counts as "not converged".
* secondary: fixed R in {1, 2, 4, 8}; iterative deepening by proof
  (search at R = 1, 2, 4, 8, 16 in turn, each with the full budget B,
  stopping at the first VERIFIED or at R = 16; all loops and firings
  counted); slice; direct (exact checked evaluator).

## 4. Logical cost (unit weights, enforced counts)

For a query with a atoms and n rules, every unit has weight 1:

* one loop = a + n (one update per atom, one message per rule);
* one head evaluation of all rules = n;
* one stop check = a + n (delta over atoms, softmax/TV over rules);
* one rule firing in search = 1 (scores are precomputed once per query;
  per-firing score lookup is not counted).

fixed: 16(a+n) + n + firings. adaptive at stop depth r: r(a+n) + r n
(the head runs every loop to get l_r) + (r-1)(a+n) + firings. Iterative
deepening sums its stages. Wall time and RSS are observations only.

## 5. Calibration on dev (then committed before test)

All 20 seeds, dev 200..399, all three cells. Grid tau_d, tau_c in
{0.001, 0.003, 0.01, 0.03, 0.1} (25 pairs). For each pair compute the
seed-mean, cell-mean dev accuracy difference (adaptive minus fixed, all
queries, at B) and the dev cost ratio (mean adaptive cost / mean fixed cost
over all seed-task pairs of the three cells). Select the pair with the
lowest dev cost ratio among pairs whose dev accuracy difference is
>= -0.5 pt (stricter than the test constraint). Ties: smaller tau_d, then
smaller tau_c. If no pair qualifies, #56 is UNRESOLVED (no admissible stop
rule) and test is not generated.

## 6. Primary decision

Primary metric (design §9 row #56): mean total logical cost ratio,
adaptive / fixed, same model, same B and loop cap 16, paired per (seed,
task), all queries of the three cells pooled. Constraint: checked accuracy
difference (adaptive minus fixed, all queries, cell mean). Intervals: one
two-level bootstrap (10,000 replicates, generator seed 56; resample the 20
seeds, then tasks within each cell, shared across seeds; the same draw for
both routes) gives the 95% percentile interval of the ratio of means and of
the accuracy difference. This manifest schedules one interval-based primary
comparison, m = 1.

SUPPORTED iff ratio UB < 0.90 and accuracy-difference LB > -1 pt.
REFUTED iff ratio LB >= 0.90, or accuracy-difference UB < -1 pt.
Otherwise UNRESOLVED. Any wrong VERIFIED/NONDERIVED invalidates the run
(UNRESOLVED until fixed and the whole test is rerun). A missing seed or a
process over its 900 s ceiling makes the result UNRESOLVED; seeds are not
added or replaced after test results exist.

Reported without status: per-cell accuracy, positive coverage, stop-depth
distribution, cost components, fixed shallower depths, iterative deepening,
slice and direct cost, the shift check on Stage A cells, and counts of
premature stops (adaptive stopped at r < 16 and failed a query that fixed
solved) and of late-better stops (the reverse). Beating the fixed neural
route alone changes no default; the exact direct evaluator is expected to
remain cheaper (#44).

## 7. Tests before test generation

Stop-rule unit tests on synthetic state and logit sequences: immediate
convergence, never-converging oscillation (period 2) that must run to 16,
a false fixed point (delta small while change large and the reverse: both
thresholds are required), nonfinite states, a single-rule task (TV is 0),
and equality of the adaptive route with fixed R = 16 when thresholds are
negative (never stop early) and with R = 2 when thresholds are infinite. Cost
accounting tests on hand-sized tasks.
