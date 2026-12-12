# Phase 6 Stage B: #55 Proof-LoopCD confirmatory manifest

Status: PROPOSED manifest (frozen at the merge commit of this document;
written 2026-12-13 JST; base commit bdb459a). No Stage B data has been
generated. Design: [phase6-recurrent-research.md](phase6-recurrent-research.md)
§3, §9 row #55; prerequisite [Stage A](phase6-stage-a.md) (gate PASS).

## 1. Why a new family

Stage A's in-distribution cells leave at most 1.12 pt between the w=0 model
and the best observed ordering, so a +3 pt contrastive gain cannot occur
there. A probe of three deeper cells on 150 dev tasks each with the Stage A
seed-0 models (exploration that motivated this manifest; not evidence and
not reused for any selection) showed mean firings to the first proof:
slice 9.6-14.8, overlap 71-156, random 92-204, and model routes whose cost
is **non-monotone in depth R** (for example 15.6 at R=4 but 154 at R=16 for
`perdepth` on the deepest cell). Early-correct/late-wrong recurrent states
are the case LoopCD targets. Stage B therefore evaluates the frozen Stage A
architecture and training on deeper, out-of-distribution proof depths.

## 2. Tasks

Generator `horn-tasks-v1` (unchanged). Train on the six Stage A cells only
(same batch stream rule). Evaluate on three Stage B cells:

| cell | depth | branch | distractors | constants |
|---|---|---|---|---|
| G | 8 | 1 | 4 | 20 |
| H | 6 | 2 | 3 | 24 |
| I | 10 | 1 | 6 | 24 |

The atom pool cannot run out: the worst-case atom count (two full target
trees plus every distractor group at maximum length) is 306, 1,578 and 682
for G, H and I, below the pools of 1,600, 2,304 and 2,304 atoms.

Dev: indices 0..199 per cell (the probe above used dev 0..149 of these
cells with seed-0 Stage A weights only; this overlap is disclosed and
accepted because it informed the family choice, not any parameter below).
Test: indices 0..499 per cell, generated only after §5's selection is
committed. Leakage: `shape` collisions between train indices 0..63,999 of
every Stage A cell and the Stage B test tasks are reported per cell.

## 3. Models

Stage A architecture, `perdepth` training (Stage A's dev selection), all
hyperparameters and the batch stream exactly as Stage A §3, with 20 model
seeds 0..19. Seeds 0..4 are retrained and their weight SHA-256 must equal
Stage A's (CPU, one thread); a mismatch is reported and the retrained
weights are used. CPU training, 30-minute ceiling per run.

## 4. Routes

For a trained model, per-depth logits l_1..l_16 are computed once per query.

* base: score = l_R.
* CD (logits): score = l_R + w (l_R - l_j), 1 <= j < R.
* hidden CD: h_CD = h_R + w (h_R - h_j), score = H(h_CD). The head is affine
  on [h_head, mean h_body], both linear in h, so hidden CD equals logits CD in
  real arithmetic; it is computed only for an equivalence test (maximum
  absolute difference reported), not as a separate comparison.
* w_margin (secondary): w = w_max max(0, 1 - margin/m_0) per query, with
  margin = top1 - top2 of l_R over all rules, w_max and m_0 fixed on dev.
  No certified error bound E_R, E_j exists for this model, so the #59 cap
  w_bound is unavailable; every CD route is labelled HEURISTIC.
* controls: fifo, random, overlap, slice, direct (exact checked evaluator).

All routes use `guided_search.search` with the same budget; scores only
order; VERIFIED needs the checker; R=1 or w=0 is exactly the base route.

## 5. Selection on dev (in this order, then committed before test)

1. R*: the depth in {1, 2, 4, 8, 16} with the lowest seed-mean, cell-mean
   number of firings to the first proof on dev positives (unbounded
   budget) for w=0. Ties: smaller R.
2. B per cell: the smallest budget in {8, 12, 16, 24, 32, 48, 64, 96, 128,
   192, 256} at which the w=0, R* seed-mean dev accuracy lies in
   [50%, 95%].
3. (j, w): j in {1, 2, ..., R*-1} restricted to {1, 2, 4, 8} and w in
   {0.25, 0.5, 1, 2}, maximizing seed-mean, cell-mean dev accuracy at B
   minus that of w=0. Ties: smaller w, then larger j. If R* = 1, no CD
   configuration exists: #55 is recorded UNRESOLVED (not testable at the
   selected depth) and test is not generated for the primary comparison.
4. w_margin: w_max in {0.5, 1, 2}, m_0 in {0.5, 1, 2} at the same R*, j.

## 6. Primary comparison and decision

Primary metric: checked accuracy difference (percentage points), CD at
(R*, j, w, B) minus w=0 at (R*, B), same trained model, paired per (seed,
task). Interval: two-level bootstrap (10,000 replicates; resample the 20
seeds, then tasks within each cell; same draw for both routes), cell-mean
difference. This manifest schedules one interval-based primary comparison,
so m = 1 and the interval is the two-sided 95% percentile interval.
SUPPORTED iff LB > +3; REFUTED iff UB < +3; otherwise UNRESOLVED
(design §9). Seeds are not added or replaced after test results exist.

Reported without status: per-cell accuracy, positive coverage, UNKNOWN,
wrong VERIFIED/NONDERIVED (any nonzero count is a blocking bug), mean
firings and scores requested, the strongest neural control (w=0 at the
best R on test, flagged as test-selected), w_margin, slice and direct cost,
hidden/logit equivalence, training cost, and scoring wall time (CPU, one
thread, environment dependent). Beating w=0 alone does not change any
default; system comparison remains under #44 and the design's default-change
rule, against which the exact direct evaluator is expected to remain
cheaper on this family.

## 7. Counterexamples and tests (before test generation)

Unit tests for: R=1 and w=0 reduce to base exactly; CD with j=R rejected;
nonfinite w rejected; ties keep lowest legal ID; candidate-set alignment by
rule index; hidden/logit equivalence on random affine heads; early-correct/
late-wrong and reinforcing-wrong synthetic logits show CD can help and can
hurt; zero budget; no proof; cycles (existing search tests).
