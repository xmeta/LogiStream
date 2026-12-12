# #59 Error-bounded contrastive guidance: exact rational verification

Implementation: `logistream/core/certified_guidance.py`.
Check: `python -m logistream.experiments.certified_guidance_experiment`
(saved output `results/certified_guidance_results.json`, replayed by
`reproduction/run_all.sh`). Tests: `tests/test_certified_guidance.py`.
Specification: [phase6-recurrent-research.md](phase6-recurrent-research.md) §7 and the #59 row of §9.

## What is checked

All decisions use `fractions.Fraction`; no floating-point value enters a
bound or a comparison except in the float32 negative example.

| Statement | Function | Cases |
|---|---|---|
| E_CD <= \|1+w\| E_R + \|w\| E_j (w >= 0: (1+w) E_R + w E_j), l_inf and l1 | `contrast_bound` | independent, aligned (tight), cancelling and zero errors; w in {0, 1/3, 1, 7/2, 10^6, -1/2, -3} |
| w cap (tau-E_R)/(E_R+E_j), policy cap only when both are 0, none when E_R > tau | `w_cap` | E_R = tau, E_R > tau, zero bounds, tau = 0, near-zero denominator, maximality of the cap |
| E_r <= L_r E_(r-1) + eta_r with memory read / feedback in eta | `propagate`, `Step` | exact affine recurrences, contractive and noncontractive, induced l_inf / l1 norms |
| affine head logit l_inf error <= max row 2-norm x state l2 error | `head_logit_bound`, `sqrt_upper` | random and near-tight errors (error parallel to the largest row); row norms rounded up to rationals |
| margin > 2 eps implies argmax agreement with the exact contrast reference | `certified_argmax` | random, adversarial (+-eps) and planted near ties, margin exactly 2 eps |
| monotonicity: bounds do not decrease as E_R, E_j, w (w >= 0), L or eta grow; the cap does not grow as E_j grows | all of the above | random rational inputs |

Primary metric (§9): violations of the stated bounds. Seed 59 gives 2,434
cases and 0 violations, so the status is SUPPORTED.

Deliberately wrong bounds are used as negative controls, so a count of zero
cannot come from a checker that misses violations. Each control is violated:

* Evaluated on the same random cases:
  * replacing (1+w) E_R by E_R
  * omitting w E_j
  * leaving E_R out of the cap denominator
  * omitting the memory read term from eta
  * using the smallest row norm of the head
  * rounding square roots down
* Each shown on one hand-constructed case: a margin rule of > eps (the argmax flips) and a rule of >= 2 eps (an exact tie gets certified).

## Negative examples (the bound is not claimed here)

These cases show why each assumption is needed. Each one exceeds the naive
bound or the naive conclusion.

`propagate` labels these three cases `HEURISTIC` itself:

* A Lipschitz constant used outside its proven domain (h^2 on [-1, 1], with the approximate state at 3/2).
* Normalisation h/|h| near zero: a state error of 2e-9 gives an output error of 2.
* A discrete route switch.

The experiment assigns `HEURISTIC` to the next two, since no finite-precision or calibrated bound exists for them:

* float32 execution: a nonzero rounding residual where the real-arithmetic bound is 0. A finite-precision bound must be added to eta or eps.
* Distribution shift: an eps calibrated from the residuals seen on calibration data is exceeded on shifted test data. A sampled residual is not a certificate. This case is an illustration whose conclusion holds by construction.

The rest are illustrations by construction:

* Certified agreement can pick a wrong candidate: agreement with dense contrast does not mean the answer is correct.
* Changed candidate sets. The vector functions reject only a length mismatch and unordered containers (set, dict). If candidates of the same length are reordered or replaced, the logits cannot show it, and the certified index then names a different candidate. Checking candidate identity and order is a precondition on the caller, provided as `same_candidates`.

## Policy toy

The run includes an exact-rational toy on one synthetic model (not a trained
model). It compares six policies on the same requests:

* no contrast
* fixed w = w_max
* `w_margin` (§3, m_0 = 4 fixed, not tuned)
* the capped w
* `w_adapt` = min(w_margin, w_bound)
* dense refresh

The two bounded policies recompute densely when no w is certified. Costs are
counted as bound evaluations and dense recomputations, not wall time.

Both bounded policies stay within tau on every request. This follows from how
w_cap is defined, so it checks consistency and is not evidence. The
unbounded policies leave tau on some requests: fixed w stays within tau on
31 of 200 and w_margin on 134 of 200. None of this is evidence about LoopCD
performance, which needs the #55 model and #44's protocol.

## Scope

These checks cover real-arithmetic theorems on exactly represented inputs.
They are not a finite-precision certificate for NumPy or GPU execution. They
do not show that the selected candidate is correct. They do not change strict
proof verification. Linking these bounds to the subspace error budget, and
measuring them on a trained model, is still open (#55/#58).
