# Semantic SynapseCore: condition on the deviation bound

This note concerns the chunk update in §5.5 of the [original paper, lines 328–348](https://github.com/xmeta/LogiStream/blob/907f2f95f405ecd917d4244b423505b14524ffc2/docs/LogiStream_Paper_ja.md#L328-L348) (blob 8addedf55feaa660783a743d05bb64781b91b6d3) and [v0.2, lines 351–371](https://github.com/xmeta/LogiStream/blob/1add21377c49443eccadb522a0708960841cb2b1/docs/LogiStream_Paper_v02_ja.md#L351-L371) (blob a79133a969f8e1928ab61ca099156b21e42951bb). Neither text is modified. This addresses a condition in #49's theoretical audit, not the optional-method evaluation in #32.

Distinguish the fixed anchor B and the initial state W_init. For fixed real a and learning rate η, at the end of chunk c evaluate the gradient G_c at the pre-update state, put X_c = G_c/(||G_c||_F + ε) with ε > 0, and put N(X) = (3X − XXᵀX)/2. The stated update gives D_c = a D_(c−1) − η N(X_c), where D = W − B.

Every singular value s of X is in [0,1]. An SVD gives the singular values of N(X) as (3s−s³)/2, in [0,1] since that polynomial is nondecreasing on the interval and maps its endpoints to themselves. Thus ||N(X)||_F ≤ √r for r = min(d_v,d_k) and fixed state shape d_v × d_k. The triangle inequality and the geometric sum, with ρ = |a| < 1, give

    ||D_c||_F ≤ ρ^c ||W_init−B||_F + |η| √r (1−ρ^c)/(1−ρ).

In particular, a nonnegative decay 0 ≤ a < 1 and a nonnegative η recover the paper's bound (in its looser, time-independent form). The notation a and 1−a can naturally suggest such a convex mixture, but the stated condition a < 1 alone does not specify it. With signed a, use both the absolute-value restriction and the corresponding denominator. This is a sufficient bound, not a characterization of stability for every input or a quality guarantee.

## Exact scalar controls

Set 1×1 dimensions, B = W_init = 0, η = ε = 1. In each chunk use one observation with unit key and value 1, and set all auxiliary loss weights to zero. The resulting chunk loss is (W−1)²/2. Hence G_1 = −1, X_1 = −1/2, N(X_1) = −11/16 and D_1 = 11/16 irrespective of a. The initial-deviation term is zero.

- **a = −3:** satisfies the printed a < 1 but gives a printed bound of 1/4, below 11/16. With the same bounded observation in every chunk, ||N|| ≤ 1 entails |D_c| ≥ 3|D_(c−1)|−1. Since |D_1|−1/2 = 3/16 > 0, induction gives |D_c|−1/2 ≥ 3^(c−1)·3/16 for all c ≥ 1. Divergence follows analytically, not from a finite trace.
- **a = −1/2:** contraction of the homogeneous recurrence alone does not fix the printed denominator. Its bound is 2/3, below 11/16 by 1/48; the corrected uniform bound is 2.
- **a = 1/2:** the same first update lies below the finite bound 2(1−2^−1) = 1 and the uniform bound 2. The finite geometric bound follows at each step from the inequality above, not from the sampled trace.

The scope is the stated fast-weight W update, not the separate S update, loss decrease, accuracy, measured work, or adoption of the method. Follow the exact scalar witnesses and finite regression checks with Python 3.12 or 3.13:

    python -m unittest tests.test_synapsecore_bound_note -v
