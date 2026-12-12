# #58 / #60 mathematical checks: delta-sparse projection and latent compression

Specification: [phase6-recurrent-research.md](phase6-recurrent-research.md)
§6 (#58), §8 (#60) and the #58/#60 rows of §9. Style and arithmetic
contract follow the #59 checks ([certified-guidance](certified-guidance.md)).

| Issue | Implementation | Check (saved output) | Tests |
|---|---|---|---|
| #58 | `logistream/core/sparse_delta.py` | `python -m logistream.experiments.sparse_delta_experiment` (`results/sparse_delta_results.json`) | `tests/test_sparse_delta.py` |
| #60 | `logistream/core/latent_compression.py` | `python -m logistream.experiments.latent_compression_experiment` (`results/latent_compression_results.json`) | `tests/test_latent_compression.py` |

§6 suggests the file name `sparse_loop_core.py`; this work uses
`sparse_delta.py`. Both experiments are deterministic (seeds 58 and 60),
run in about 1.5 s each on one CPU thread and write no timings.

## What was verified

### #58 cached-effective delta-sparse projection (exact, `fractions.Fraction`)

Seed 58: 14,402 cases, 0 violations of the stated statements.

* The identity W x + b - y_new = W (I - M) d for d = x - c, with
  c_new = c + M d and y_new = y + W M d, when y = W c + b exactly. Masks:
  threshold (|d_i| > theta, strict), top-k (ties broken by the lowest
  index) and fixed index sets.
* The bound ||W x + b - y_new||_2 <= ||W||_2 ||(I - M) d||_2 with three
  certified rational upper bounds of ||W||_2 or of ||W r||_2:
  * a spectral bound s2 >= ||W||_2^2. NumPy proposes a candidate, and it is
    accepted only if an exact rational test shows s2 I - W^T W is positive
    semidefinite. Otherwise ||W||_F^2 is used. The search is numerical; the
    accepted value is certified.
  * ||W||_F.
  * the column triangle bound sum_i |r_i| ||W_:,i||_2, with column norms
    rounded up.
  Tight cases (diagonal W, residual on the largest entry) attain the
  spectral bound exactly.
* All channels selected (theta = 0, k = n, full fixed mask) equals the dense
  projection exactly. No channels selected leaves c and y unchanged. If x
  returns exactly to c (cancellation), no work is done and the result is
  exact.
* The cached-effective invariant |x_i - c_i| <= theta after every threshold
  update. Missed small changes are carried in d, not lost. Streams with
  drift, alternating, random-walk and jump inputs are used.
* Accumulation across steps. The toy recurrence is
  h_r = clip(W (h_(r-1) + z_r) + b). It is exact rational, and clip is
  1-Lipschitz on all of Q^n, so the domain assumption holds globally. The
  checked bound is E_r <= L E_(r-1) + eta_r with L = a certified upper
  bound of ||W||_2 and eta_r the projection residual bound. It is checked at
  every step for contractive (||W||_2 about 3/5) and noncontractive (about
  3/2) maps, and is consistent with `certified_guidance.propagate` (#59).
* The conservative refresh-vs-reuse rule (`refresh_rule`):
  * reuse the sparse value if L E_(r-1) + eta_r + extra <= tau;
  * otherwise refresh the projection densely, keeping the bound L E_(r-1) + extra;
  * if that still exceeds tau, replay the trajectory densely from an exact state.
  A refresh never resets the trajectory error. The checks found 211 refresh
  steps whose actual trajectory error was nonzero.
* Cache invalidation: a change of weights, bias, dtype tag, basis, request
  or snapshot forces a dense evaluation. Weights are compared exactly, not
  by fingerprint.
* Input rejection: NaN, inf, bool, non-boolean or wrong-length masks, k out of
  range, negative theta or tau, ragged or empty matrices, wrong shapes,
  unknown bound methods, non-symmetric PSD inputs.

Negative controls are deliberately wrong rules, and each must be violated:

* using the last actual delta x - x_previous with its own residual (934 steps)
* resetting the error to 0 on refresh (241)
* dropping ||W||_2 from the propagation (8)
* dropping the projection residual (993)
* keeping a stale cache after a weight change (30)
* rounding ||W||_2^2 down by a factor of 1 - 10^-6 (40)

In the drift streams the last-actual error keeps growing with the steps
(final squared error up to about 1335 after 30 steps). The cached-effective
error stays bounded (about 0.92).

The negative examples are cases where the bound is not claimed:

* Applying W to an upstream delta through a nonlinearity (relu). The
  stated residual is 0, but the actual squared error is 4.
* float64 incremental updates. They leave a nonzero cache drift e_cache, a
  NUMERICAL finding, where the real bound is 0.
* A noncontractive recurrence. Its certified bound grows like L^r, so a
  fixed budget forces replays. This is not a violation.

The policy table (`policy_counts`) counts logical work for each policy over
the same 36 trajectories and 360 steps: multiply-adds, scanned and selected
channels, cache writes, bound evaluations, dense refreshes, replays and
invalidations. The policies are dense, threshold (theta in
{0, 1/50, 1/10, 1/2}), top-k (none, one, half, all) and magnitude-only. It
is not a speedup claim.

### #60 low-rank storage and reconstruction

Seed 60: 129,322 exact cases with 0 violations, and 162 NUMERICAL cases
with 0 failures.

Exact checks, in integer or `Fraction` arithmetic:

* The storage condition d + d k + R k < R d holds if and only if
  k < d (R-1)/(R+d), checked for every d in 1..32 and {64, 128, 256}, R in
  1..32 and {64}, and all k in 0..d.
* R = 2: only k = 0 saves. R = 1: nothing saves. Full rank never saves.
* The primary bytes ratio < 0.80 matches an independent integer inequality
  for three byte layouts, and `max_rank` is consistent with it.
* On exactly orthonormal rational bases (Cayley transforms):
  * h = mu + U c + e holds;
  * e is orthogonal to U;
  * ||h - mu||^2 = ||c||^2 + ||e||^2;
  * full rank and in-span or identical states give e = 0;
  * rank 0 gives e = h - mu;
  * one outlier is included among the states.
* The #59 bound ||h~_CD - h_CD||_2 <= |1+w| E_R + |w| E_j holds when the
  contrast reads two compressed states, for w in {0, 1/3, 1, 7/2, -1/2}.
* When `certified_argmax` certifies a pick, the pick agrees with the exact
  contrast logits. This happened in 627 of 800 requests; the other 173
  abstained.
* `decide` is checked on a hypothetical 6,480-point grid. A configuration
  is admitted only if all of these hold:
  * a workload needs multiple retained states, with R > 2;
  * there are positive scalar savings;
  * the bytes ratio is < 0.80;
  * the #59 state bound is <= tau.
  The square roots in this grid are exact, so the state bound is compared
  exactly with tau.

Negative controls:

* a non-orthonormal basis (2U) breaks Pythagoras (325 cases);
* dropping w E_j from the contrast bound (107 cases).

Negative examples:

* LoopCD with R = 2 and k = 0. Each endpoint has error ||h1-h2||/2, and
  with exact endpoints the ratio is 3/2.
* A lossless full-rank basis has a ratio >= 1.
* A near tie. Compressed endpoints tie the logits, and the certified rule
  abstains.
* The "full mean" is not causal. Changing the last state changes the code
  of the first.

NUMERICAL checks use a NumPy SVD through `subspace_core.top_basis`, with
tolerance 1e-9:

* orthonormality of the fitted basis;
* the Eckart-Young residual;
* the SVD residual is no worse than that of a random basis;
* prefix-only fitting is unchanged by later states;
* a changing subspace is detected;
* an outlier degrades the inlier fit.

These checks have a tolerance and are not certificates. The a-posteriori
error of the stored float64 mu, U and codes is computed exactly
(`stored_error_sq`). It is valid only for an exact reconstruction from those
stored values.

## What was not verified

* No learning, no trained model, no DLA-style trained reconstruction and no
  rotation fitted from calibration trajectories.
* No performance claim. #58's primary metric is the E2E p50 wall-time ratio
  on a workload where dense projection takes at least 50% of the measured
  time. It is not measured here. Logical work counts are not speedups, and
  CPU NumPy sparse indexing may lose.
* #60 is not evaluated as an issue (`issue_status` NOT_EVALUATED). No
  workload needing R > 2 retained states has been demonstrated, which is
  the §9 Stage E precondition. §8 says to reject the optimization before
  implementation in that case. The decision grid is hypothetical.
* All bounds are real-arithmetic statements on exactly represented
  inputs. They are not finite-precision certificates for NumPy or GPU
  execution. A float execution needs a separate e_cache or rounding bound,
  added to eta. The float64 drift example shows that this bound is nonzero.
* No connection to a real trajectory or to the subspace defect bound.
  Agreement with the dense contrast is not correctness of the candidate.
  Proof verification is unchanged.

## Spec problems (spec not edited)

* **§6 line 322, unit/computability.** The bound uses ||W||_2, which is
  irrational in general and cannot be evaluated exactly. Exact use needs a
  certified upper bound. Here that is a PSD-checked spectral value, ||W||_F
  or column norms. The bound also measures deviation from the dense
  projection of the *actual* input. When that input is the approximate
  state, the propagated L_r must include ||W||_2 (times the downstream
  Lipschitz constant). Line 345 ("Connect propagated state error to #59")
  does not state this. Dropping it is violated (control `omit_lipschitz_of_W`).
* **§6 lines 329-330, ambiguous budget.** "Dense refresh when bound
  unavailable or above budget" does not say whether the budget is per-step
  (projection) or accumulated (trajectory). The conservative reading is
  used: the accumulated E_r against tau. A refresh keeps L E_(r-1), and a
  replay is required when that alone exceeds tau. This is consistent with
  lines 327-329.
* **§6 line 335, undefined control.** "magnitude-only" is not defined. It
  is read as an uncached activation mask on |x_i| > theta with
  y = W (M x) + b and residual (I - M) x.
* **§6 line 337, unspecified rule.** The top-k tie-breaking rule is not
  given. Lowest index is used. The threshold rule is not stated in §6 at
  all; "exceeds" is read as strict.
* **§8 line 428, ambiguous count.** "d+d*k+R*k plus metadata and any exact
  endpoints" could mean that exact endpoints are stored in addition to
  their codes, or instead of them. The conservative literal reading is used:
  codes for all R states plus d scalars per exact endpoint.
* **§8 line 428 and §9 line 533, unit inconsistency.** Line 428 adds
  "metadata" (bytes) to scalar counts. The §9 primary metric is a "stored
  bytes ratio" whose denominator is written R*d, a scalar count. Here bytes
  are R d times the scalar width, and metadata is in bytes (`bytes_ratio`).
* **§8 line 417 vs line 434, causality conflict.** A "full mean" over all
  retained states uses future states. Changing the last state changes every
  earlier code (negative example `full_mean_not_causal`). Causal prefix-only
  fitting (line 434) therefore needs a prefix mean and basis, with any refit
  re-encoding earlier states. The spec does not cost that.
* **§8 lines 430-432, verified.** The savings condition
  k < d(R-1)/(R+d) and its R = 2 consequence are correct. With exact
  endpoints and R = 2 no k saves. With k = 0 both states reconstruct to
  their mean.
* **§9 line 533, constraint can be vacuous.** If the contrasted endpoints
  are stored exactly, compression does not enter the #59 bound at all, so
  "every request within tau" holds trivially. It binds only when the
  contrast reads compressed states. Line 433 also counts temporary buffers,
  which are not modelled here.
* **§8 line 426 vs §7 line 350, norm.** E_r is an l2 norm, while #59 needs
  "a common norm". An l2 bound also bounds l_inf. If tau is stated in l1,
  E_r must be scaled by sqrt(d).
