# Period-cost break-even reference (development only)

Related: [#91](https://github.com/xmeta/LogiStream/issues/91), lazy evaluation versus eager materialization. This is an isolated arithmetic reference for the issue's illustrative cost model, not a route implementation.

## Contract

Specify a single common period and a single common cost unit. Let Q count queries and U count invalidations (nonnegative exact integers). Supply nonnegative exact rational derive cost cd, lookup cost ch, recomputation cost cr, initial eager cost c0, and total additional eager overhead H for that period. All constants are supplied inputs; H is a period total, not an additional per-query charge. The reference neither measures nor predicts them. Int and Fraction values represent these costs exactly; floats, booleans, negative costs, and non-integer counts are refused.

```
Lazy(Q)  = Q cd
Eager(Q) = c0 + U cr + Q ch + H
D        = cd - ch
F        = c0 + U cr + H
```

Eager is strictly cheaper when QD > F. If D > 0, divide by D: Q > F/D. Since F is nonnegative and Q is an integer, the smallest winning Q is floor(F/D)+1. Equality is a tie, classified as no strict eager win (lazy baseline for the arithmetic comparison). If D <= 0, no nonnegative integer Q strictly wins because F >= 0. This conclusion holds only when U, all costs, and H stay fixed as Q varies.

Use `period_cost(Q,U,cd,ch,cr,c0,H)` for the two exact modeled costs and a strict-win Boolean. Use `first_strict_win(U,cd,ch,cr,c0,H)` for the integer threshold or None when no strict win exists. Neither output selects or authorizes an actual route.

## Synthetic examples and limits

With U=2, cd=4, ch=1, cr=4, c0=4, H=0, Q=4 ties (16 each), and Q=5 gives Lazy=20, Eager=17. Adding H=3 moves the first strict win to Q=6. An independent fractional exact tie at Q=17 changes to a strict win at 18; another fractional case first wins at 169. Fractional inputs, zero fixed cost, nonpositive savings, ties and negative or invalid inputs have explicit synthetic coverage.

Run `python -m unittest tests.test_gkr_period_cost_reference_dev -v` with the standard library. The tests use hand-fixed cases and a bounded independent repeated-addition oracle (729 cost tuples, Q=0..12) for exact threshold and cost comparisons.

The existing batch direct/memo comparison in `reproduction/gkr_route_dev.py` and lifecycle measurements in `reproduction/gkr_cost_dev.py` are separate. Their cost counters and observed elapsed times are not established as interchangeable with the inputs here. This reference does not validate actual workload/invalidations, cache behavior, prediction, switching, memory, finite-precision timing or performance, or any authority, security, or correctness condition. It does not complete #91's broader evaluation.
