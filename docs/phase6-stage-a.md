# Phase 6 Stage A: recurrent reference model, frozen manifest (#55)

Status: Stage A gate PASS (exploratory, §5). Manifest frozen at commit
76b7499 (PR #63; written
2026-12-13 JST; base commit 4c79cc6). Exploratory (5 seeds); not used for
any SUPPORTED/REFUTED decision. A later change may only add measurements
listed here as "recorded"; any other change must land before dev
evaluation of the model and be marked as an amendment.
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
  2,000,000... `fingerprint` is SHA-256 of sorted facts, rules and query.
  `shape` additionally maps every constant to q0/q1/other (what a label-free
  model sees), so it also catches renamed copies; it is coarser than
  isomorphism and over-reports. Tests check both hashes across splits. The
  model change must report, for every cell, shape collisions between all
  train indices used and the 500 test tasks; any collision is reported and
  the colliding test tasks are scored separately (not dropped).
* Search `logistream/core/guided_search.py`: forward agenda; a candidate is a
  rule whose body is derived and whose head is not, with stable legal ID =
  rule index. Scores order only; ties take the lowest ID; every legal
  candidate stays queued; `fair_every=k` forces every k-th firing to the
  longest-waiting candidate. VERIFIED only after `semantic_core.verify` on
  the extracted proof; NONDERIVED only after saturation; UNKNOWN on budget,
  nonfinite, malformed or misaligned scores, an exception from the scorer,
  or a failed check. Score values are untrusted; the scorer code is trusted
  not to reach search internals by introspection. Budget unit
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

B (Stage A gate only) is the smallest grid budget at which the `overlap` heuristic's dev
accuracy lies in [50%, 95%] (avoids ceiling and floor); it is computed
by `stage_a_baselines.py` and stored as each cell's `budget`. B is fixed now and
is not re-tuned for the learned model. #55's confirmatory comparison
re-selects its budget by §9 of the design (w=0 model dev accuracy in
[50%, 95%]) in its own manifest.

Dev baseline accuracy at B (order: fifo / random / overlap / slice; exact
values, each a multiple of 1/200):
A 0.425/0.555/0.670/0.890, B 0.330/0.390/0.520/0.800,
C 0.535/0.640/0.665/0.870, D 0.400/0.480/0.550/0.860,
E 0.755/0.790/0.800/0.920, F 0.375/0.440/0.510/0.835.

`slice` scores rules in demand_core's exact backward slice; it is a symbolic
reference, not a learned route. The exact checked evaluator (`direct`)
fires on average 2.0-9.7 rules per query. **Consequence recorded before any
training:** on this task family even a perfect learned order cannot beat the
exact direct route on cost; Stage A tests learnability, not system adoption
(see §9 of the design and #44).

## 3. Model (to be implemented in the next change)

Shared-weight message-passing recurrent block over the rule hypergraph.
Untrusted; PyTorch only in `logistream/experiments/`, never in core or the
NumPy-only CI. float32 throughout.

* Atom input features (10): predicate one-hot (4), is fact, is query, and
  four equality flags between the atom's two arguments and the query's two
  arguments. No constant identities, no labels, no oracle output.
* Embedding `h_0 = Linear(10, 32)(x)`.
* For r = 1..R with the same parameters (no per-depth parameters):
  rule message `m = MLP_m([h_head, mean h_body, max h_body])`;
  atom update `h <- LayerNorm(h + MLP_u([h, sum of m over rules with the atom
  in the body, sum of m over rules with the atom as head]))`.
  `MLP_m`, `MLP_u`: Linear(96, 64), GELU, Linear(64, 32).
* Affine head on the rule state: `l_r(rule) = Linear(64, 1)([h_head, mean
  h_body])` (affine so the #55 hidden/logit equivalence can be tested).
* Parameters: 352 + 8,288 + 8,288 + 64 + 65 = 17,057 (68,228 bytes). Recorded
  per query: atom state bytes = atoms x 32 x 4 and rule-state bytes =
  rules x 64 x 4.
* Initialization: PyTorch defaults after `torch.manual_seed(seed)`.
* Scores are computed once per query from the initial snapshot (frozen
  candidate universe, no search feedback, §3 of the design) and passed to
  `search` as `order` (a list). R is the number of shared-block applications;
  R=1 is valid; there is no R=0 route.
* Training target: rule is useful iff it is in demand_core's backward slice
  of the query and its head and all body atoms are in the oracle least model.
  Mean binary cross-entropy over all rules of each task.
* Variants, equal optimizer steps: `final` (loss at r=8 only) and `perdepth`
  (mean of the losses at r=1..8). Training always unrolls R_train=8; the
  extra head calls of `perdepth` are counted in its training cost.
* Optimizer Adam (lr 3e-3, default betas, no weight decay, no schedule,
  no gradient clipping), 2,000 steps, batch of 30 tasks per step: 5 from each
  of the six cells. Per step, one `random.Random(f'stage-a-batch/{seed}')`
  stream draws `randrange(64000)` five times for cell A, then five for B,
  ..., then F (30 draws per step, never reseeded). Same batch stream for
  both variants of a seed. Model seeds 0..4.
* Recorded: SHA-256 of the concatenated fingerprints of the training stream,
  weight SHA-256 per (seed, variant), saved float32 weights (small; under
  `results/stage-a/`), torch version, device, training wall time.

Hardware and determinism. The project owner authorized local GPU and Google
Colab GPU for this work in the project thread on 2026-12-13 (JST); this
supersedes the "no GPU" line of the design for Stage A training only.
Scoring, search and all evaluation run on CPU, single thread
(`torch.set_num_threads(1)`, `OPENBLAS_NUM_THREADS=1`) from the saved
weights. GPU training need not be bit-reproducible; reproducibility is
defined as: re-scoring from the saved weights reproduces every evaluation
row exactly. GPU wall time is never compared with CPU routes.

Resource ceilings: at most 30 minutes wall time per (seed, variant) training
run and 900 s per evaluation process. A run that exceeds a ceiling is
recorded as a timeout with its partial log; it is not rerun with a changed
configuration. Timing is secondary in Stage A: wall time per query is
recorded (median of the evaluation process, warm, single thread) but no gate
or selection uses it.

## 4. Evaluation and gate

* Dev only for selection: choose the variant and the evaluation depth
  R in {1, 2, 4, 8, 16} with the highest seed-mean dev accuracy at B,
  averaged over cells (ties: the smaller R, then `final`). Commit the choice
  before generating test.
* Test: 500 tasks per cell, test indices 0..499, generated only after the
  selection is committed. Report per cell: checked accuracy at B,
  positive coverage, false VERIFIED and wrong NONDERIVED (must be 0),
  UNKNOWN, mean firings, scores requested, and the same for
  fifo/random/overlap/slice. The random order keeps its per-task seed
  (`stage-a-random/{task seed}/{config}`), independent of model seed.
* Comparator per cell: whichever of random and overlap has the higher test
  accuracy in that cell (chosen on test, the stronger and therefore
  conservative choice).
* Gate (exploratory): PASS iff for the selected configuration the
  seed-mean test accuracy exceeds the cell comparator in at least 5 of 6
  cells, and the cell-averaged difference (model minus comparator) has a
  95% percentile interval with LB > 0 under a two-level bootstrap
  (10,000 replicates; resample model seeds, then tasks within each cell,
  with the same task draw applied to model and comparator).
  Five seeds give coarse intervals; PASS only licenses #55's 20-seed
  confirmatory plan, not a performance claim. FAIL stops the recurrent path
  on this model and is reported as a negative result.
* No seed is replaced or added after test results are seen. All raw rows,
  failures and timeouts are kept.

## 5. Results (recorded)

Training (CPU, torch 2.15.0, one thread; GPU was not needed): 10 runs,
75-92 s each, within the 30-minute ceiling. Weight and training-stream
SHA-256 per run: `results/stage-a/train.json`; weights
`results/stage-a/{final,perdepth}-seed{0..4}.npz`.

Dev selection (`results/stage-a/dev.json`, committed in c40e8b3 before
the test split was generated): seed-mean dev accuracy averaged over cells

| R | 1 | 2 | 4 | 8 | 16 |
|---|---|---|---|---|---|
| final | 0.707 | 0.746 | 0.798 | 0.806 | 0.806 |
| perdepth | 0.849 | 0.861 | 0.862 | 0.862 | 0.862 |

Selected: `perdepth`, R=4 (tie with R=8/16 broken toward smaller R).

Leakage (`results/stage-a/leakage.json`, `reproduction/stage_a_leakage.py`):
0 shape collisions between train indices 0..63,999 and the 500 test tasks
in every cell.

Test, 500 tasks per cell, accuracy at B (`results/stage-a/test.json`,
rows `test-rows.jsonl.gz`, gate `gate.json` by `reproduction/stage_a_gate.py`):

| cell | fifo | random | overlap | model (5-seed mean) | slice |
|---|---|---|---|---|---|
| A | 0.404 | 0.480 | 0.600 | 0.857 | 0.860 |
| B | 0.310 | 0.356 | 0.434 | 0.789 | 0.788 |
| C | 0.560 | 0.610 | 0.682 | 0.862 | 0.862 |
| D | 0.326 | 0.414 | 0.530 | 0.820 | 0.820 |
| E | 0.756 | 0.782 | 0.822 | 0.936 | 0.936 |
| F | 0.322 | 0.384 | 0.484 | 0.770 | 0.770 |

Gate: the model beats the comparator (overlap in every cell) in 6/6 cells;
cell-averaged difference +0.247, two-level bootstrap 95% interval
[0.232, 0.262]. Wrong VERIFIED/NONDERIVED over all routes and rows: 0.
**Stage A gate: PASS (exploratory).**

Interpretation and limits (diagnostics: `reproduction/stage_a_diagnostics.py`
-> `results/stage-a/diagnostics.json`; not part of the gate).

* The learned order is close to an ordering ceiling, not at a proven one.
  Ordering by the oracle training labels (a diagnostic that uses the oracle,
  never a route) gives 0.860/0.788/0.862/0.820/0.936/0.770. The 5-seed
  model mean equals it in C-F, is 0.4 tasks above it in B and 1.4 tasks
  below it in A (per-seed correct in A: 428/431/428/428/428 of 500 versus
  430); seed 1 exceeds it in A and B. The union of the selected
  configuration and the baselines reaches 0.866 (A) and 0.794 (B); the
  union over every archived row (all variants, depths and seeds) reaches
  0.868 and 0.800. In C-F the model has zero positive errors: every
  remaining error is a negative whose saturation needs more than B
  firings, which no order can fix. In A and B about 1% of queries are
  order-dependent positive errors (27 and 28 over 5 seeds x 500 tasks;
  slice misses 4 and 6).
* The model learned roughly what demand_core's exact backward slice
  computes, at higher cost: median scoring 1.13 ms per query at R=4 versus
  0.13 ms for the complete checked direct evaluator, which also answers the
  negatives (600 test tasks, CPU, one thread, warm; environment dependent,
  in `diagnostics.json` under `environment`). Mean state per query: 5.2 kB
  atom state and 10.0 kB rule state (the 64-float head input
  [h_head, mean h_body] per rule) at float32. On this family the
  recurrent route is dominated; no adoption is implied (§9 of the design,
  #44).
* Consequence for #55: the headroom between the w=0 model and the best
  observed ordering (any archived route) is at most 1.12 pt (A 1.08, B 1.12;
  C-F 0), so the +3 pt contrastive
  target is practically unreachable here. #55's confirmatory manifest needs
  a task family where the w=0 model is well below that, for example where
  proof depth exceeds what R_train message passing resolves, and should
  score positive coverage separately from order-independent negatives.
* `final`-only training benefits from depth (0.707 at R=1 to 0.806 at R=8),
  `perdepth` reaches the ceiling earlier. Depth helps only up to the
  propagation distance the task needs.
* Synthetic tasks, 5 seeds, one CPU environment. Not a claim about other
  logics, natural language or external benchmarks (#46), nor cross-platform
  reproduction (#47).

Implementation notes recorded with the results: the training loss is the
mean BCE over all rules in the 30-task batch (rules pooled across tasks, so
larger tasks weigh more); `stage_a_gate.py` additionally requires zero wrong
VERIFIED/NONDERIVED for PASS, which the manifest already requires to be 0.
Per-cell positive coverage, error split, mean firings and scores requested
for every route are in `diagnostics.json`.
