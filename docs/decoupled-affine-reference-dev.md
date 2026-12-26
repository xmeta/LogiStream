# #57 exact decoupled scalar-gate affine reference (development only)

This independent small reference addresses part of
[issue #57](https://github.com/xmeta/LogiStream/issues/57) and
[the scalar design](phase6-recurrent-research.md#5-57--decoupled-erasewrite-memory).
The existing `logistream/core/transition_core.py` function `replay`
uses the tied update `a*S + beta*outer(v-S@k,k)`. Nothing in that
implementation or caller is changed.

For fixed independent events, this reference defines
`A = alpha*I - erase*k*k^T`, `B = write*v*k^T`,
and `S' = S*A+B`. Tying erase and write to beta recovers the existing
rule in real arithmetic. In chronological order, the composition of
(A,B) followed by (C,D) is (AC,BC+D). The reference implements this
dense composition and compares it to independent scalar replay.

Only vectors and matrices of dimensions 1..4 are accepted at the
event/state boundary; finite Python ints, Fractions and floats are
converted to exact rational values (float values preserve their binary
representation). This prototype has no rational numerator/denominator
bit-size cap or complexity guarantee: use only tiny trusted fixtures.
The summary argument of apply/compose must be the result of event or
compose, with compatible dimensions. Neither routine authenticates or
fully validates arbitrary external summaries. There is no stateful cache,
mutable event store, rollback mechanism or contextual invalidation.

The event constructor requires 0<=alpha<=1, erase/write>=0 and
erase*||k||²<=2*alpha, checked in exact rational arithmetic even for
nonunit and zero keys. The symmetric A has parallel eigenvalue
alpha-erase*||k||² and, for nonzero k and dimension>1, perpendicular
eigenvalue alpha. For k=0, A=alpha*I. The linear part therefore
satisfies ||SA||_F<=alpha*||S||_F, but the full update also has injection
write*||v||*||k||. In particular alpha=1, erase=0, write=1, k=v=1,
S0=0 grows by one per event; nonexpansion of the linear part is not
bounded memory or retrieval correctness. Independent scalar gates are
not the channel-wise rule or a learned semantic-role model.

The synthetic tests use a deterministic 36-sequence, three-event panel,
an independent rank-one scalar oracle, exact nonexpansion and full
triangle-bound inequalities (without computing irrational square roots),
and chronological composition. The first 12 sequences use small dyadic
tied gates and compare the exact reference with the existing NumPy replay.
Separate cases cover zero/nonunit keys, one-dimensional reflection,
noncommuting order, constant reset, write-only accumulation, invalid
gates, nonfinite input and shape rejection.

```sh
python -B -m unittest tests.test_decoupled_affine_reference_dev -v
```

The tied replay comparison is an observed finite synthetic sample, not
a general finite-precision guarantee. No model/data/training, role
capacity comparison, actual tree reuse/edit or efficiency measurement
is performed. No production route or proof acceptance is changed.
Issue #57 remains open; this is only a bounded exact-arithmetic reference,
not an adoption or performance claim.
