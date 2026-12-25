# Normalization direction: a finite real-vector reference (#110)

This note is only about exact Euclidean geometry. It neither specifies an
implementation threshold nor establishes a floating-point or learned-model
guarantee.

## Distance identity and sharp lower-norm condition

Let nonzero real vectors x and y have norms a and b, respectively, and put
u = x/a and v = y/b. Since u and v are unit vectors,

    ||x-y||² = a² + b² - 2ab <u,v>
             = (a-b)² + ab ||u-v||².

Therefore, if a,b >= δ > 0,

    ||u-v||² <= ||x-y||²/(ab) <= ||x-y||²/δ².

The first inequality is an equality when a=b. Except for x=y (zero on
both sides), equality in the bound with δ holds exactly when a=b=δ.
Taking distinct unit vectors and scaling both by δ proves that 1/δ is
a sharp distance constant. Unit-vector distances are also bounded by 2.

For fixed real coefficients c,s and a fixed vector k, consider
x=c k+s q1 and y=c k+s q2. If both mixed norms are at least δ, the distance
of their normalized directions is at most |s| ||q1-q2||/δ, since
x-y=s(q1-q2). This statement does not cover changes to c,s,k or finite
precision, and it relies on both lower-norm conditions.

## Near-cancellation contrast

Take k=(1,0), c=s=1/sqrt(2), and, for any positive integer m, set

    q+ = (-(m²-1)/(m²+1),  2m/(m²+1)),
    q- = (-(m²-1)/(m²+1), -2m/(m²+1)).

Both q vectors are unit vectors. Each mixed squared norm is 2/(m²+1);
the normalized directions are (1,±m)/sqrt(m²+1). The squared distance
between the q vectors is 16m²/(m²+1)², and that between the resulting
directions is 4m²/(m²+1). Their ratio is (m²+1)/4. For m=10 it is
101/4; for m=100 it is 10001/4. These exact contrasts show why no
uniform direction-distance constant follows without a positive norm
lower bound. At q=(-1,0) the equal-weight mix is zero and normalization
is undefined.

The contrast is an exact real-arithmetic calculation, not a measurement
of a numerical threshold, implementation, model, speed or memory.
No algorithm, data, evaluation or adoption decision is changed here.
Issue #110 remains open.
