# Phase 6: Contrastive recurrent reasoning and bounded memory research

Status: PROPOSED (not implemented, not accepted). 2026-12-13.
Baseline: 9576e856c8dbd95a3b8ab88cbc1a3ebaafed3f1d.
Tracking: [#55](https://github.com/xmeta/LogiStream/issues/55), [#56](https://github.com/xmeta/LogiStream/issues/56), [#57](https://github.com/xmeta/LogiStream/issues/57), [#58](https://github.com/xmeta/LogiStream/issues/58), [#59](https://github.com/xmeta/LogiStream/issues/59), [#60](https://github.com/xmeta/LogiStream/issues/60); system-level hypothesis [#44](https://github.com/xmeta/LogiStream/issues/44).

## 1. Scope and evidence

This is a research design supplement, not a revision of accepted Phase 5
results, a release claim, a permission grant, or an implementation.
The existing default is checked direct inference, exact dictionary where
applicable, and source replay. WitnessSession is a caller-owned one-positive
proof cache for repeat queries; it rechecks each hit. Do not replace these
defaults without evidence. See [phase5](phase5.md), [integration](integration.md),
[role controls](role-controls.md), [system frontier](system-frontier.md).
Phase 5 neural guidance was slower than direct inference; #44's 6-way finite
CPU study likewise did not establish universal dominance. #45's equal-capacity
role comparison failed its preregistered role-specific improvement threshold;
do not reinterpret the earlier unequal-capacity recall gain as a causal role
effect. The central general hypothesis remains UNRESOLVED.

Goal: determine whether shared recurrent computation, contrastive candidate
ordering and independently checked proofs improve the quality/cost frontier,
rather than demonstrate improvement by construction. An exact symbolic
baseline may remain superior. An unhelpful mechanism is a valid negative
research result, not a reason to weaken the acceptance contract.

## 2. Architecture and trust boundary

    input -> existing compiler / admission -> trusted versioned snapshot
          -> exact dictionary / checked direct solver (baseline)
          -> optional experimental recurrent workspace (read-only snapshot)
              fixed memory read -> shared F -> candidate scores
              -> optional contrastive ordering -> budgeted proof search
              -> unchanged independent proof checker
          -> VERIFIED / NONDERIVED / UNKNOWN (existing semantics)
          -> separate trusted admission control for any persistent mutation

The neural workspace, scores, masks and tentative proofs are untrusted.
The raw ledger and externally pinned tip are not learned memory.
VERIFIED is a positive derivation relative to the admitted facts, rules,
query and snapshot, not truth in the world. NONDERIVED requires complete
search/saturation in the supported finite logic; neither rejected candidates
nor elapsed fuel establish negation. UNKNOWN is required on exhaustion,
nonfinite arithmetic, unsupported input or insufficient evidence, subject to
existing API validation/error contracts. Do not introduce automatic
statistical acceptance, external pin authentication claims, or autonomous
fact admission. A derived proof is not authorization to write a source fact.
Do not modify the existing Rust/Python admission or proof format to make an
experimental route pass. Original data, results and license remain intact.

## 3. #55 — Proof-LoopCD

### Research basis and proposed distinction

Liu et al., Decoding Looped Transformers Better for (Almost) Free,
[arXiv:2610.02185v1](https://arxiv.org/abs/2610.02185v1) (2026-10-01),
contrast an early and late recurrent pass in logit or hidden space. Their
reported half-depth quality retention and 22.5–48.2% forward FLOP reduction
concern trained looped language models, not LogiStream. Here the candidate
domain is legal rule applications or proof-search actions, not unrestricted
next-token generation. This is an adaptation hypothesis, not a claimed
reproduction or novelty proof.

### Model and interfaces

Start with a small CPU shared-weight residual MLP/recurrent block, using
the existing optional PyTorch pilot environment if already authorized.
No new pretrained model, corpus or dependency is required for this stage.
Use existing finite parent/ancestor data as a regression, then add a
preregistered family of finite positive Horn graphs with branches, cycles,
distractors, alternative proof depths and unreachable goals. Keep labels
from an independent saturation/reference oracle out of inference features.
Encode the query and admitted facts once, then for r=1..R:

    h_0 = encode(query, snapshot)
    u_r = read(S_snapshot, q(h_(r-1)))
    h_r = F_theta(h_(r-1), u_r, encode(available_search_feedback))
    l_r = H_theta(h_r, candidate_features)

F and H share weights across depth. For the first experiment freeze the
candidate universe and feedback for each scored state; otherwise align by
stable legal action ID and restrict contrast to a common domain. Newly
available candidates retain a base score, not fabricated early logits.
Do not use labels, future facts or an oracle's solution path in features.
Train a recurrent model before testing training-free decoding. Compare
final-only supervision with auxiliary per-depth losses using equal training
budget, including loss computation. The latter is a separate intervention.
The existing Sequence model in logistream/experiments/learning.py is a
small reference for inputs and CPU measurement, not an existing looped LM.

    score_base(c) = l_R(c)
    score_CD(c) = l_R(c) + w * (l_R(c) - l_j(c)), 1 <= j < R
    h_CD = h_R + w * (h_R - h_j)
    score_hidden(c) = H_theta(h_CD, candidate_features_c)

For affine H, identical inputs and shared bias, hidden and logit contrast
agree in real arithmetic; nonlinear normalization/head may break equality.
When R=1 or w=0 use the base route exactly, avoiding an unnecessary head.
Reject nonfinite scores or coefficients; ties use deterministic legal IDs.
Contrast is an ordering heuristic, never an acceptance test. Preserve
every legal candidate, including low-score ones; interleave ordinary
fair-search expansions or reserve explicit direct-search fuel. Do not
promise completeness under a finite budget. Count all neural and fallback
work against the same request budget. An exact proof must pass the existing
checker with matching query, trusted tip and snapshot. A negative result
requires an independent complete-search criterion.

Suggested module: logistream/core/contrastive_guidance.py (pure score
transforms and ordering); optional learned block in experiments rather
than adding torch to the default core. Suggested entry point:
reproduction/contrastive_pilot.py, output to a new reproduced/ directory.
Proposed depth grid R={1,2,4,8,16}; w={0,0.25,0.5,1,2}; j=1 initially.
Tune on development data only, freeze one selection per variant before
test. Avoid running the entire cross-product on the sealed test set.

Compare direct full solver, shortest witness where schema permits, repeat
WitnessSession where applicable, random/legal heuristic order, identical
trained model without CD at each depth, logits CD and hidden CD, optionally
unshared same-parameter and same-compute controls. Measure node expansions,
candidate recall/rank, checked coverage, total accuracy, false verified
count, UNKNOWN, FLOPs estimates, head calls, training cost, p50/p95 wall
time, memory and proof size. Candidate ordering success alone is not
system adoption. Counterexamples: early correct/late wrong, reinforcing
an already wrong hypothesis, identical states, candidate-set changes,
NaN/Inf, tie and zero budget, no proof, cyclic search, revoked premise,
wrong query, wrong version. Test CD zero equivalence and affine-head
equivalence independently.

## 4. #56 — Adaptive depth and transactional reasoning

Separate stopping a neural loop from terminating a proof search.
Stop a strict positive route only on a valid proof, or emit UNKNOWN
on exhaustion; an exhaustively established nonderivation is separate.
A stable hidden state alone is not evidence of correctness.

    delta_r = norm(h_r-h_(r-1)) / (norm(h_r)+epsilon)
    p_r = softmax(l_r)
    change_r = total_variation(p_r,p_(r-1))
    budget = {loop_steps, rule_visits, proof_checks, depth, workspace_bytes}

Use delta, distribution change, unresolved subgoals and score margins to
decide whether to spend another loop or switch to direct search, not to
accept a result. Fix thresholds on development data; include oscillation,
false fixed points, premature convergence and distribution shift. Compare
fixed R, proof-based early stop, calibrated heuristic stop and direct
solver under matched budgets. A control run executes the exact same
shared model at its configured full depth. Include cost of scoring and
stop checks; use actual enforced logical fuel, and separately report
wall-time/RSS as observations unless OS enforcement is implemented.

Transaction contract: capture immutable snapshot + trusted tip + request ID
and query at begin. Store speculative h, scores, candidate proof and
temporary caches in isolated workspace. Never expose mutable aliases to
trusted arrays. At publication, use the trusted caller's current snapshot
and tip under a coherent version check, then independently validate the
proof and request. If stale, discard or restart under remaining budget;
a checked old-version answer is not a current-version answer. Publishing
a derived answer is distinct from admission; only a separate authorized
Record control may change persistent facts. No automatic pin updates.
If implementing concurrent publication, use a lock or atomic compare-and-
swap over the entire version+snapshot publication boundary; without that
primitive require serialized caller use (as in WitnessSession). Do not
claim SQLite and a separate external pin are atomic. Exception, cancellation,
invalid input and stale version must leave authoritative state unchanged.
Tests: compare full ledger/tip before/after speculative failure, stale
proof, mutation alias, version ABA, simultaneous revision, exhausted
budget, partial write; deterministic interleaving harness for any concurrency.
Do not persist unverified workspace by default.

Reference: Schwethelm et al., Depth-adaptive Inference of Looped Language
Models via Continuous Depth Batching,
[arXiv:2608.09444v2](https://arxiv.org/abs/2608.09444v2).
Batch scheduling is a later throughput experiment; first establish
single-request benefits without GPU or server infrastructure.

## 5. #57 — Decoupled erase/write memory

Hatamizadeh et al., Gated DeltaNet-2,
[arXiv:2605.22791v2](https://arxiv.org/abs/2605.22791v2), separates
channel-wise erase/write and decay. The following is our simpler scalar
reference, not their full channel-wise rule or parallel training algorithm.
Let S be d_v by d_k, k in R^d_k, v in R^d_v and alpha,e,w finite
nonnegative scalars:

    A_t = alpha_t I - e_t k_t k_t^T
    B_t = w_t v_t k_t^T
    S_t = S_(t-1) A_t + B_t

When e=w=beta this reduces to the existing transition_core.replay rule.
For unit k, alpha=1 and e=w=1, S_t k=v exactly in real arithmetic;
when e and w differ, S_t k=(alpha-e)S_(t-1)k + w v. A write-only gate
can accumulate interference and does not necessarily overwrite correctly.
For d_k>=2, ||A||_2=max(|alpha|,|alpha-e||k||²|), where the second
absolute value denotes |alpha - e * ||k||²|. For d_k=1 only the parallel
eigenvalue exists; for k=0 A=alpha I. With 0<=alpha<=1 and
0<=e||k||²<=2 alpha, ||A||_2<=alpha. Then

    ||S_t||_F <= alpha_t ||S_(t-1)||_F + w_t ||v_t|| ||k_t||.

Nonexpansive transition alone does not bound state uniformly for unbounded
writes with alpha=1. With alpha<=rho<1 and uniformly bounded injection C,
||S_t||_F<=rho^t||S_0||_F+C(1-rho^t)/(1-rho). Do not equate this to a
retrieval accuracy or finite-precision guarantee.

Ordered composition: (A,B) star (C,D)=(AC,BC+D), associative over exact
arithmetic. Existing transition tree summaries can only be generalized
for independently specified events, fixed basis and compatible gate
structure; input/state-dependent key or gate changes may invalidate all
subsequent event summaries. Keep direct replay as oracle and fallback.
With dense d_k matrices, internal composition costs O(d_k³+d_v*d_k²)
and summary storage scales with tree nodes; report leaf rebuild, history,
basis and peak allocation. Do not call the full system constant-memory.

Proposed deltaflow2_core.py plus unit tests, no changes to accepted
transition routines until equivalence is demonstrated. Compare tied gates,
scalar independent gates, channel-wise variant only if fully specified,
and exact dictionary; use same state bytes, key tables, routing, parameter
and training budgets (match extra gate parameters via capacity control).
Reuse #45's stable equal-capacity role, per-entity reversal, balanced
random, minimum-interference controls; report independent/correlated keys,
repeated overwrite, held combinations, long sequence and changed
distribution. Ablate gates separately from roles. Test e=w equivalence,
zero/maximum gates, k=0, nonunit keys, d_k=1, nonfinite inputs, unstable
gate, long accumulation, tree composition vs replay, rollback of invalid
edit and contextual event invalidation. A positive gate effect does not
establish a semantic-role effect.

## 6. #58 — Delta-sparse recurrent projections

Ding et al., LoopDAS,
[arXiv:2612.15005v1](https://arxiv.org/abs/2612.15005v1), uses differences
from the cached effective input and optional learned rotation. Reported
A100 results are not CPU predictions. Use a fixed affine projection
W x + b; cache effective input c and its projected value y=Wc+b.
For current actual input x, compute d=x-c (not x-x_previous_actual).
Choose a deterministic binary channel mask M:

    c_new = c + M d
    y_new = y + W M d
    ||W x + b - y_new||_2 <= ||W||_2 ||(I-M)d||_2.

This bound assumes exact arithmetic and exact cache consistency. A cheap
safe bound may use ||W||_F, precomputed column norms and triangle bounds.
If e_cache bounds accumulated cache arithmetic error, add it separately.
Periodic full recomputation resets the projection cache to the dense
floating-point reference, not automatically the error in the whole
recurrent trajectory. Dense refresh when bound unavailable or above
budget; reject nonfinite values and invalidate cache on weight, dtype,
basis, request or snapshot change. A nonlinear layer cannot generally
be updated by applying W to its upstream hidden delta without accounting
for the transformed input, normalization and gating.

Compare dense, magnitude-only, last-actual delta (negative control),
cached-effective delta, optional rotation (only after unrotated benefit).
Use fixed masks or top-k with tie-breaking; count selection, gathers,
cache writes, bound evaluation, refresh and fallback. Test exact all-channel
equivalence, no channels, repeated small missed changes, changed weight,
long alternating changes, cancellation and nonfinite inputs. Report
actual time not sparsity as speedup; CPU NumPy sparse indexing may lose.
No custom GPU kernel or new driver/dependency without separate permission.
Suggested sparse_loop_core.py with a pure NumPy reference, independent
dense oracle and optional benchmark; optimize only after a measured
bottleneck. Connect propagated state error to #59.

## 7. #59 — Error-bounded contrastive guidance

For exact reference trajectory h and approximate trajectory h~, assume
valid state error bounds E_j and E_R in a common norm and w>=0:

    h_CD = (1+w) h_R - w h_j
    E_CD <= (1+w) E_R + w E_j.

If E_R<=tau and E_j+E_R>0, cap w by
(tau-E_R)/(E_j+E_R). If both errors are zero, this constraint places
no restriction on w, but a policy cap still applies. If E_R>tau the
bound certifies no nonnegative w; recompute a better reference or use
the checked direct path. This bounds deviation from *dense contrast*,
not deviation from the correct answer or from final-only prediction.
For signed w use absolute coefficient magnitudes instead.
If F_r is L_r-Lipschitz in state on a proven reachable domain and the
local approximation/rounding error is bounded by eta_r, then

    E_r <= L_r E_(r-1) + eta_r

provided all other changed inputs (including feedback and memory reads)
are accounted for. Discrete route switches require separate treatment;
no global L is assumed. For an affine candidate head, logit l_inf error
can be bounded by max row 2-norm times state l2 error; include head
arithmetic and feature errors. If the approximate top logit exceeds
every competitor by >2 eps for uniform valid logit error eps, argmax
agrees with the exact contrast reference. It does not prove that the
candidate is correct. Strict proof verification is unchanged.
Distinguish a real-arithmetic theorem, an observed numerical residual,
a conservative floating-point bound and interval-certified arithmetic.
If a valid finite-precision bound is unavailable, label the control
heuristic; never present a sampled residual as certification.
Use independent scalar/high-precision toy oracles (standard Decimal or
rational arithmetic if suitable) and adversarial boundary cases:
E_R=tau, E_R>tau, zero bounds, very large w, near ties, noncontractive
F, normalization near zero, cancellation, dtype conversion, nonfinite
and changed candidate sets. Check bound monotonicity and actual errors
on exact constructed cases. Compare no contrast, fixed w, bounded w and
dense refresh; count obtaining bounds. Suggested certified_guidance.py.
This is a mathematical extension of #55/#58, not a claim of soundness of
a new theorem prover or a blanket hardware certificate.

## 8. #60 — Latent contrast compression (conditional)

Wu et al., Decomposed Latent Attention,
[arXiv:2612.02990v2](https://arxiv.org/abs/2612.02990v2), compresses
historical loop KV using a full mean and low-dimensional residual codes.
It is not identical to compressing current recurrent hidden states;
DLA includes trained reconstruction, whereas this pilot may use a fixed
basis. Do not add history just to justify compression. Plain LoopCD
needs only the early and current states (2*d scalars, optionally the
early logits instead). If no workload needs multiple states, reject
this optimization before implementation.

For R retained states use h_r=mu+U c_r+e_r, U orthonormal d by k.
Raw storage R*d scalars vs d+d*k+R*k plus metadata and any exact endpoints,
if the basis is request-local; report shared basis amortization separately.
Break-even requires positive savings after endpoints and temporary
buffers. Evaluate causal prefix-only fitting versus fixed development
basis; no future tokens or sealed test labels in calibration.
Fit, reconstruction and basis update costs count; compare full retained
history, endpoint-only, recompute, quantized history and low-rank.
If h_CD uses compressed endpoints, bound its error via #59. Low-rank
reconstruction cannot change the exact proof kernel. Test rank=0, full
rank, changing subspace, outliers, identical states, near ties, causal
dependency, budget and invalidation. No persistent neural trajectory
cache unless a real workload justifies it; do not publish weights.

## 9. Experiment contract and sequencing

Stage A (#55): CPU pilot + independent oracle, preregister candidate
distribution and shared recurrent training; verify it learns beyond
random and simple heuristic before testing CD. Stage B (#56): strict
stop/budget/transaction tests; test contrast without other optimizations.
Stage C (#57) independently evaluate memory gates (can proceed in parallel
with A/B if resource limits permit). Stage D (#58/#59): only after dense
reference, error analysis and measured bottleneck; #59 mathematical tests
can start immediately. Stage E (#60) only if multiple-history need is
demonstrated. Integration and comparison with #44, external-task admission
#46, cross-platform reproduction #47, representation equivalence #48,
theory/provenance #49. Do not duplicate their work or close them here.

Before any evaluation, commit a separate frozen experiment manifest:
task schema, data-generation version/hash and oracle, seeds and independent
train/dev/test families, split leakage checks, model/head architecture,
parameter and state bytes, training steps and optimizer, exact candidate
IDs, fixed grid, primary metric, resource ceilings, baseline versions,
timing protocol, rejection and stopping rules. Proposed starting grid:
5 paired model seeds minimum, independent graph-family/test seeds,
depths 1/2/4/8/16, several graph sizes and distractor densities, single
thread CPU. Tune only on dev. Existing pilot uses optional torch; keep
NumPy-only/reference CI separate and do not expand requirements.txt
automatically. Start at existing tiny model dimensions, expand only if
the learning test warrants it. Existing #44 has 900s child-process
ceiling for its own experiment; select a bounded run plan before starting
new training and obtain any extra resource approval required. No GPU,
external downloads, paid service, external publication or license change
is authorized by this spec. Never expose hidden evaluation assets.
Unexecuted commands and future files are proposals, not evidence.

Quality metrics: on N total queries, exact outcome accuracy against the
independent oracle, verified-positive coverage, observed false VERIFIED
count, wrong NONDERIVED count, UNKNOWN fraction, verified precision with
denominator, proof cost. Record failures/timeouts including their queries
and seeds; don't silently replace seeds or drop unsupported rows. For
recurrent LM experiments (not this finite logic pilot), token accuracy
and held-out NLL require a separate manifest and evaluation contract.

Cost: input/compiler, snapshot read/rebuild, training/fit, forward loops,
head calls, mask/bounds, symbolic visits, proof checks, fallback, output,
cache build/invalidation, serialization, history and external storage.
Count training and preprocessing separately and amortize only over a
stated workload. Report logical fuel/FLOP estimate distinctly from p50/p95
wall time and energy; record per-process RSS and memory tensor/heap/disk
breakdown, include native workspaces and record missing measurements.
Matched quality, matched compute and matched memory are separate comparisons;
do not call retrospective time thresholds enforced deadlines.
Use same input order per paired comparison, counterbalance method timing
order across seeds, controlled warmup and fresh processes for RSS.
Use seed/graph-family clustered paired bootstrap (e.g. 10,000 replicates),
report intervals and multiplicity adjustment for primary comparisons,
and exact raw counts for safety tests. Five seeds are a pilot, not a
population guarantee. Report stratified behavior, no pooled concealment.
Publish only permitted synthetic results, commit IDs and replay commands.

Proposed performance targets (not established and not binding until
manifest review): #55 at least +3 percentage points full-input accuracy
at matched depth, OR at least 25% fewer mean loops at matched checked
quality; #56 early-stop cost benefit; #58 at least 20% E2E latency
reduction candidate target where projection dominates. For a default
change require no regression in proof semantics and zero observed
incorrect VERIFIED/NONDERIVED on the finite test; predefine accuracy
noninferiority margin and paired interval, total-memory and p95
constraints, measure all costs, compare strongest relevant exact
baseline as well as neural one. A proposed target is not a claim.
If upper/lower intervals cannot discriminate, report UNRESOLVED rather
than choose a favorable seed. Maintain per-workload non-dominated set,
no weighted single score hiding a regression. A strict verifier is
required even when a neural improvement is demonstrated. Do not adopt
a dominated route or add complexity for theoretical asymptotics alone.

## 10. Deliverables and acceptance

Suggested new implementation files only (names can change in a reviewed
manifest): contrastive_guidance.py, adaptive_depth.py,
reasoning_transaction.py, deltaflow2_core.py, sparse_loop_core.py,
certified_guidance.py, latent_contrast_core.py; tests and independent
oracle modules, experiment entry points, raw result manifests and
reproduction scripts. Keep existing behavior and evidence. New
experiments should use new output paths, never overwrite results.
For each issue: documented hypothesis, frozen protocol, code + tests,
raw results + negatives, measured frontier, status SUPPORTED/REFUTED/
UNRESOLVED with scope, exact commit and independent reproduction report.
Implementation may be complete even when hypothesis is refuted; adoption
is separate. Require xmeta development, independent metasquare-jp review,
exact HEAD required CI, merge only after approval, main push regression
and issue evidence synchronization. External researcher reproduction
requires actual independence and permissions (#47); cross-platform CI
alone is not such approval.

This document is a proposal. No experiments, new model, resource
approval, license grant, or formal acceptance are asserted.
