# #57 Decoupled erase/write memory: exact rational verification

Implementation: `logistream/core/decoupled_memory.py`.
Check: `python -m logistream.experiments.decoupled_memory_experiment`
(saved output `results/decoupled_memory_results.json`). Tests:
`tests/test_decoupled_memory.py`. Specification:
[phase6-recurrent-research.md](phase6-recurrent-research.md) §5 and the #57 row of §9.

The spec suggests the name `deltaflow2_core.py` (lines 295 and 561). This
module covers only the mathematical part, so it uses a separate name. A later
learning implementation can import it or be renamed in a reviewed manifest.

## What is checked

State S is d_v by d_k and multiplied on the right: S_t = S_(t-1) A_t + B_t
with A_t = alpha_t I - e_t k_t k_t^T and B_t = w_t v_t k_t^T. All decisions
use `fractions.Fraction`. Norms are irrational in general, so each norm
inequality is decided exactly on squares (`sqrt_le`, `sqrt_eq`).

| Statement (§5) | Function | Cases |
|---|---|---|
| e = w = beta gives `transition_core.replay` | `step`, `replay` | the exact formula a s + b (v - s k) k^T step by step; NumPy `replay`, `summarize` (R, C and the decay product) within 1e-9 x max(1, max \|entry\|); one dyadic case bit-exact (unit test) |
| S_t k = (alpha - e\|\|k\|\|^2) S_(t-1) k + w \|\|k\|\|^2 v, and S_t k = v for unit k with alpha = e = w = 1 | `key_readout` | every step of 360 trajectories; unit keys from random states |
| \|\|A\|\|_2 = max(\|alpha\|, \|alpha - e\|\|k\|\|^2\|) for d_k >= 2, \|alpha - e\|\|k\|\|^2\| for d_k = 1, alpha for k = 0 | `spectral_norm`, `perp_basis` | full grid of alpha in {0, 1/4, 1/2, 3/4, 1, 5/4}, e\|\|k\|\|^2 in {0, alpha/2, alpha, 2 alpha, 3 alpha} plus absolute e, d_k = 1..3, zero, unit and nonunit keys. Each case is checked against an exact eigenvector certificate (A symmetric, A k and A u for an exact basis of k-perp) and Rayleigh probes, with the norm attained on an eigenvector |
| \|\|A\|\|_2 <= alpha when 0 <= alpha <= 1 and 0 <= e\|\|k\|\|^2 <= 2 alpha | `nonexpansive` | the same grid; at e\|\|k\|\|^2 = 2 alpha the norm equals alpha |
| \|\|S_t\|\|_F <= alpha_t \|\|S_(t-1)\|\|_F + w_t \|\|v_t\|\| \|\|k_t\|\| | `step_bound_holds` | every nonexpansive step; the general form with \|\|A_t\|\|_2 on every step |
| rho^t \|\|S_0\|\|_F + C (1 - rho^t)/(1 - rho), and C t at rho = 1 | `geometric_term`, `geometric_bound_holds` | rho in {0, 1/4, 1/2, 3/4, 1}, C a rational upper bound of every write; tight constructions (A = rho I, the same write each step) with exact equality |
| (A,B) star (C,D) = (AC, BC + D) with the earlier piece on the left; associativity | `compose`, `summarize`, `tree_summary` | summary applied equals replay; split at random points; balanced fold equals the left fold; identity on both sides |
| e_t = 2 alpha_t s / max(\|\|k_t\|\|^2, eps) gives 0 <= e\|\|k\|\|^2 <= 2 alpha | `bounded_erase`, `role_gates`, `tied_gates` | alpha, s, eps grid with zero, small and long keys. The value is exact when \|\|k\|\|^2 >= eps and weaker below eps |
| layout (b): only bank rho(t) changes | `split_banks`, `bank_step`, `embedded_transition` | equals one block-diagonal step on the merged state; inactive banks unchanged; per-bank alpha bound; equal state entries |

Inputs are validated as in #59. The functions reject bool, complex, NaN,
Inf, strings, None, unordered containers, ragged or mismatched shapes,
negative gates, gates above 1 where a sigmoid value is expected, eps = 0,
roles out of range or given as bool or float, and d_k that does not divide
by the number of roles.

Seed 57 gives 19,373 cases and 0 violations (`math_status` NO_VIOLATIONS).
Deliberately wrong statements are violated on the same cases, so a zero
count does not come from a checker that misses violations. The wrong
statements are:

* the d_k >= 2 formula used for d_k = 1
* the absolute value dropped from the norm
* the alpha recurrence applied outside its condition
* the write term dropped
* one write instead of the geometric sum
* no write term at all
* the composition order swapped

A mutation check during development (swapping `compose`, or dropping the
absolute value or the 1/(1 - rho) factor) was detected by the primary
counts.

Negative examples, where a statement is not claimed:

* a write-only gate (e = 0) leaves interference from a non-orthogonal key (readout 2/5 for target 1), and repeated writes accumulate 2v, while the delta rule recovers the last write
* e\|\|k\|\|^2 > 2 alpha gives \|\|A\|\|_2 = 5/2 > alpha = 1/2
* alpha = 1, e = 0 gives exact linear growth
* float64 replay of non-dyadic inputs is not the exact state
* a key computed from the previous state invalidates the cached transition after an edit
* banks are never decayed when inactive, so a global rho = 1/2 bound fails
* composition does not commute

## Spec problems found (the spec was not edited)

1. Lines 263-265: the tied control's "same shrinkage keeps 0 <= beta_t
   \|\|k_t\|\|² <= 2 alpha_t for nonunit keys (as required by the existing
   contraction check)". The inequality holds, but
   `numeric_contract.check_contraction` also requires beta <= 2 alpha and
   \|\|k\|\| <= 1 + 1e-12. It rejects 258 of the 612 tied grid gates:
   beta = 8 for \|\|k\|\|^2 = 1/4, and every key with \|\|k\|\| > 1. The
   tied control therefore cannot go through `projected_error_bound` or
   `CertificateTree` unchanged. Either normalize keys first or state that a
   relaxed check is needed. `replay` itself does not call the check.
2. Line 253: "alpha_t = sigmoid(...) (decay, in [0,1])". A sigmoid lies in
   the open interval (0, 1). alpha = 0 or 1, the zero and maximum gates of
   line 304, and w = 1 are limits that the stated heads never reach in real
   arithmetic (float64 can round to them). The tests treat gates as supplied
   values in [0, 1].
3. Lines 250-251: banks of width d_k/\|roles\|. The spec does not say how a
   d_k key maps to a bank (projection, slicing or a separate key table), or
   what happens when \|roles\| does not divide d_k. Here the caller supplies
   a bank-width key and non-divisible d_k is rejected. Because inactive banks
   are copied unchanged (not decayed), layout (b) changes the decay
   semantics as well as the layout. For \|roles\| >= 2 the embedded step has
   \|\|A\|\|_2 >= 1, so the rho < 1 geometric bound of line 235 never applies
   to the whole banked state, only per bank over its own events. With padded
   keys, layout (b) differed from a shared state on 91 of 150 sequences.
4. Lines 254-259: for \|\|k\|\|^2 < eps the bounded erase cannot reach
   2 alpha s (e\|\|k\|\|^2 = 2 alpha s \|\|k\|\|^2/eps). Small keys are therefore
   erased weakly. This is not an error, but it is unstated.
5. Line 238: "(A,B) star (C,D)=(AC,BC+D)" holds only with the earlier
   event on the left. The spec says "Ordered" but does not name the order.
6. Lines 227-228: alpha <= 1 is not needed for \|\|A\|\|_2 <= alpha. It is
   needed only for \|\|A\|\|_2 <= 1, which is nonexpansion of the state.

No formula in §5 was found to be wrong in real arithmetic.

## Not verified

* Learning: no sigmoid head is trained and no gate is learned. The #57
  primary metric of §9 (retrieval accuracy of layout (a) versus the tied
  control) is not run, so #57 stays UNRESOLVED. A positive gate effect would
  still not establish a role effect.
* The channel-wise Gated DeltaNet-2 rule and its parallel training. The
  transposition at lines 273-287 was not checked against the paper.
* Performance, memory or cost claims of any kind.
* Rollback of an invalid edit and tree replacement for the decoupled rule.
  Only the existing tied `transition_core.Tree` has these.
* Finite-precision guarantees. Results in real arithmetic on exactly
  represented inputs are not certificates for NumPy or GPU execution. The
  NumPy agreement checks use a stated tolerance and are sampled residuals.
