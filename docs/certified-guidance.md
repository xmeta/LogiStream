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
| affine head logit l_inf error <= max row 2-norm x state l2 error | `head_logit_bound`, `sqrt_upper` | row norms rounded up to rationals |
| margin > 2 eps implies argmax agreement with the exact contrast reference | `certified_argmax` | random, adversarial (+-eps) and planted near ties, margin exactly 2 eps |

Primary metric (§9): violations of the stated bounds. Seed 59 gives 1,893
cases and 0 violations, so the status is SUPPORTED. Deliberately wrong bounds
are used as negative controls and are violated on the same cases, so the
checker can detect violations: dropping the 1 in (1+w)E_R, dropping the w E_j
term, leaving E_R out of the cap denominator, omitting the memory read term,
a margin rule of > eps, and a rule of >= 2 eps.

## Negative examples (the bound is not claimed here)

These cases show why each assumption is needed. `propagate` labels them
`HEURISTIC`, and each one exceeds the naive bound:

* A Lipschitz constant used outside its proven domain (h^2 on [-1, 1], with the approximate state at 3/2).
* Normalisation h/|h| near zero: a state error of 2e-9 gives an output error of 2.
* A discrete route switch.
* float32 execution: a nonzero rounding residual where the real-arithmetic bound is 0. A finite-precision bound must be added to eta or eps.
* Distribution shift: an eps calibrated from the residuals seen on calibration data is exceeded on shifted test data. A sampled residual is not a certificate.
* Certified agreement can pick a wrong candidate: agreement with dense contrast does not mean the answer is correct.
* A changed candidate set is rejected and never compared.

## Policy toy

The run includes an exact-rational toy on one synthetic model (not a trained
model). It compares no contrast, fixed w = w_max, the capped w (with a dense
recompute when no w is certified) and dense refresh. Costs are counted as
bound evaluations and dense recomputations, not wall time. In this toy every
capped request stays within tau. Fixed w stays within tau for only 28 of 200
requests. This is not evidence about LoopCD performance, which needs the #55
model and #44's protocol.

## Scope

These checks cover real-arithmetic theorems on exactly represented inputs.
They are not a finite-precision certificate for NumPy or GPU execution. They
do not show that the selected candidate is correct. They do not change strict
proof verification. Linking these bounds to the subspace error budget, and
measuring them on a trained model, is still open (#55/#58).
