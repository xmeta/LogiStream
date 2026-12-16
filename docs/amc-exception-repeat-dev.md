# Repeatable equivalence preflight on one age exception (Refs #96)

This bounded synthetic GKR diagnostic covers one age rule, one observed birth,
one half-open exception, and optional observed withdrawal. In C1 the exception
is expressed as disjoint daily fragments. C2 consumes those actual fragments
and folds them into one interval; this code does not read the original in C2,
although the trusted in-process object carries a weak reference, not an isolation
boundary. Fragment
order may change, but gaps, overlaps and unrecognized profiles are not
extrapolated. The exception header's placeholder dates do not control the
interval. The trusted caller fixes the source and eight queries crossing valid
and knowledge days. The checker reconstructs the derived Store and uses
existing GKR pin/bind for per-query state, trust, value, rule and origins; it
also binds normalized applicability and typed source-side fields. Its sole repeat
entry checks C1, invokes C2 itself on that same plan, then checks the generated C2.
A separately supplied phase-2 object cannot replace either step. Both stages use
the same query denominator; if C1 does not pass, C2 is reported not run. One
demonstrated mismatch rejects the whole plan; an unsupported, out-of-budget
or stale plan is not accepted. The exposed count is the number compared over
all caller-selected queries, including those that could not be confirmed in
the denominator. The test separately fixes the expected value and dependency
map, verifies legitimate reordered/subdivided forms, and distinguishes
same-value interval widening, missing withdrawal, trust and source changes.

This is not a general compressor, a durable receipt, AMC publication,
production authority, Lean proof, or #96 overall acceptance. No original
records are deleted or rewritten. Run
`python -m unittest tests.test_amc_exception_repeat_dev`.
