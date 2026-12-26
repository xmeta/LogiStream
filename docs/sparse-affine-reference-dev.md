# #58 single-output affine reference (development only)

This standalone numerical reference follows the effective-cache equations
in [the Phase 6 design](phase6-recurrent-research.md#6-58--delta-sparse-recurrent-projections).
The repeated Stage C head is a fixed affine layer
(`logistream/experiments/stage_a_model.py`, `Recurrent.head`;
`logistream/experiments/stage_c.py`, `loops`).
Only an artificial row of that affine form is represented here. No
actual model, weights, task samples, recurrent trajectory or runtime path
is loaded or changed. Nonlinear message/update blocks are out of scope.

`reproduction.sparse_affine_reference_dev.step(w,b,x,c,y,threshold,budget)`
accepts small finite float64 vectors (1–8 components) and finite Python
float scalars. The caller supplies the effective cache input `c`, its
stored scalar output `y`, and fixed weights/bias. The function selects
components against `c`, not against the last actual input. The output
is `(newc,newy,route,cache_error,residual)`; a refresh computes a dense
floating-point result without asserting that this result meets the budget.

For the represented floating-point numbers, the reference uses exact
rational arithmetic to bound the difference from the **real-valued**
affine map. The triangle inequality gives
`|newy - (w*x+b)| <= cache_error + residual`, where
`cache_error = |newy - (w*newc+b)|` and
`residual = sum_i |w_i*(x_i-newc_i)|`. The sparse route returns only
when this sum is within the supplied budget. A nonfinite incremental
result or excess bound triggers refresh; a nonfinite dense result is
rejected. A dense refresh may still have nonzero roundoff.

This is not a bound on equality to a framework's dense floating-point
execution. For example, with w=(1,1), b=-2^53, c=(2^53,0), y=0,
x=(2^53,1), threshold=budget=0, the sparse result is 1 with exact real
affine error zero; dense float64 dot then bias returns 0 because
2^53+1 rounds to 2^53. Both real and floating-point results must be
distinguished in any future model comparison.

Focused synthetic tests address effective-input accumulation, alternating
changes, all/empty-mask behavior, bound-based refresh, roundoff and
nonfinite intermediate/input handling, and the dense-FP counterexample:

```sh
python -B -m unittest tests.test_sparse_affine_reference_dev -v
```

This reference deliberately recomputes a rational affine audit, so it
does not reduce total work. Caller-side invalidation on changes to
weights, dtype, basis, request and snapshot is not implemented. The
real Stage C head uses float32 and a wider shape; the single-row
float64 reference is not a drop-in replacement. Model integration,
full recurrent error, dense-FP comparator error bounds, resource/
accuracy evaluation, CPU/GPU speedup and issue #58 acceptance remain
unverified. This is a reference for follow-up work, not an adoption or
performance claim.
