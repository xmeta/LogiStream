# Phase 6 Stage A: recurrent reference model, frozen manifest (#55)

Status: MANIFEST FROZEN at the merge commit of this document. Exploratory
(5 seeds); not used for any SUPPORTED/REFUTED decision. 2026-12-13.
Design: [phase6-recurrent-research.md](phase6-recurrent-research.md) §3, §9.

Stage A asks one question before any contrastive decoding is tested: does a
shared-weight recurrent model learn a proof-candidate order better than
random and a simple heuristic? If not, #55/#56/#58 do not proceed on this
model, and that negative result is recorded.

## 1. Task, oracle and search (implemented in this change)

* Generator `logistream/core/proof_tasks.py`, version `horn-tasks-v1`.
  Ground positive Horn snapshots over the existing four binary predicates and
  constants `c0..c{n-1}`. A target AND-OR proof tree (height `depth`, body
  size 1..`branch`), with probability 1/2 an alternative deeper proof, and
  `distractors` x (target rules) distractor groups: forward chains unrelated
  to the query (1/2), two-atom cycles (1/4), dead ends whose body needs an
  absent premise (1/4). With probability `negative`=1/2 target premises are
  removed until the query is underivable. Rule order is shuffled.
* Labels: `oracle` = independent naive fixpoint of the least model. Labels
  never enter features. The generator calls the oracle only to balance
  classes; it does not leak which rules are useful.
* Splits by disjoint seed ranges: train 0.., dev 1,000,000.., test
  2,000,000... `fingerprint` is SHA-256 of sorted facts, rules and query;
  tests check that 200 tasks per split are pairwise disjoint.
* Search `logistream/core/guided_search.py`: forward agenda; a candidate is a
  rule whose body is derived and whose head is not, with stable legal ID =
  rule index. Scores order only; ties take the lowest ID; every legal
  candidate stays queued; `fair_every=k` forces every k-th firing to the
  longest-waiting candidate. VERIFIED only after `semantic_core.verify` on
  the extracted proof; NONDERIVED only after saturation; UNKNOWN on budget,
  nonfinite, malformed or misaligned scores, or a failed check. Budget unit
  is rule firings. Scores requested are counted separately.

## 2. Grid and budgets (dev, fixed)

Six cells, 200 dev tasks each (`results/stage_a_baselines.json`, with
per-cell dev SHA-256):

| cell | depth | distractors | constants | mean rules | B |
|---|---|---|---|---|---|
| A | 2 | 2 | 10 | 12.4 | 4 |
| B | 3 | 2 | 10 | 21.5 | 8 |
| C | 4 | 2 | 14 | 37.4 | 24 |
| D | 3 | 4 | 14 | 38.5 | 16 |
| E | 5 | 2 | 18 | 56.6 | 48 |
| F | 4 | 4 | 18 | 63.9 | 32 |

B is the smallest grid budget at which the `overlap` heuristic's dev
accuracy lies in [50%, 95%] (avoids ceiling and floor); it is computed
by `stage_a_baselines.py` and stored as each cell's `budget`. B is fixed now and
is not re-tuned for the learned model.

Dev baseline accuracy at B (order: fifo / random / overlap / slice):
A 0.42/0.56/0.67/0.89, B 0.33/0.39/0.52/0.80, C 0.54/0.64/0.67/0.87,
D 0.40/0.48/0.55/0.86, E 0.76/0.79/0.80/0.92, F 0.38/0.44/0.51/0.83.

`slice` scores rules in demand_core's exact backward slice; it is a symbolic
reference, not a learned route. The exact checked evaluator (`direct`)
fires on average 2.0-9.7 rules per query. **Consequence recorded before any
training:** on this task family even a perfect learned order cannot beat the
exact direct route on cost; Stage A tests learnability, not system adoption
(see §9 of the design and #44).

## 3. Model (to be implemented in the next change)

Shared-weight message-passing recurrent block over the rule hypergraph.
Untrusted; PyTorch only in `logistream/experiments/`, never in core or CI.

* Atom input features (10): predicate one-hot (4), is fact, is query, and
  four equality flags between the atom's two arguments and the query's two
  arguments. No constant identities, no labels, no oracle output.
* `h_0 = E x_atom` (d=32). For r = 1..R with the same parameters:
  rule message `m = MLP([h_head, mean h_body, max h_body])`; atom update
  `h <- LayerNorm(h + MLP([h, sum m over rules with atom in body,
  sum m over rules with atom as head]))`.
* Affine head on the rule state: `l_r(rule) = a . [h_head, mean h_body] + b`
  (affine so the #55 hidden/logit equivalence can be tested later).
* Scores are computed once per query from the initial snapshot (frozen
  candidate universe and no search feedback, §3 of the design) and passed to
  `search` as `order`. R=1 is a valid depth; no separate head for R=0.
* Training target: rule is useful iff it is in the backward slice of the
  query and its head and all body atoms are in the oracle least model.
  Binary cross-entropy over all rules of the task.
* Two training variants with equal optimizer steps (loss cost included in
  reported training cost): final-only loss at R_train=8, and mean of
  per-depth losses r=1..8.
* Optimizer Adam, lr 3e-3, 2,000 steps, 32 train tasks per step drawn from
  the six cells in equal proportion, train indices 0..63,999 only. Model
  seeds 0..4 (paired across variants). Weight SHA-256 per seed recorded.
* Hardware: local GPU or Google Colab GPU may be used for training
  (authorized by the project owner); scoring and search run on CPU. The
  device, torch version and wall time are recorded; GPU wall time is not
  compared to CPU routes.

## 4. Evaluation and gate

* Dev only for selection: choose the variant and the evaluation depth
  R in {1, 2, 4, 8, 16} with the highest mean dev accuracy at B (ties: the
  smaller R, then final-only). Record the choice before generating test.
* Test: 500 tasks per cell, test indices 0..499, generated only after the
  selection is committed. Report per cell: checked accuracy at B,
  positive coverage, false VERIFIED (must be 0), UNKNOWN, mean firings,
  scores requested, and the same for fifo/random/overlap/slice.
* Gate (exploratory): PASS iff for the selected configuration the
  seed-mean test accuracy exceeds both random and overlap in at least 5 of 6
  cells and the pooled paired difference versus the better of the two has a
  seed/task-clustered bootstrap (10,000 replicates) 95% interval with LB > 0.
  Five seeds give coarse intervals; PASS only licenses #55's 20-seed
  confirmatory plan, not a performance claim. FAIL stops the recurrent path
  on this model and is reported as a negative result.
* No seed is replaced or added after test results are seen. All raw rows,
  failures and timeouts are kept.
