# Phase 1 reference-kernel acceptance candidate

Tracks Issue #3. Scope is finite positive, range-restricted, exact-sort binary
Horn logic over an explicit finite domain. No negation-as-failure, function
symbols, arbitrary first-order logic, general Lojban parsing, neural inference
or authenticated origin history. NONDERIVED means absent from the complete
least model, not an explicit negative assertion. UNKNOWN is exhaustion, not
false. Candidate proofs need separate verification against a caller-selected
immutable admitted context.

## Gate evidence and remaining constraints

| Original Issue #3 gate | Evidence at base f1f8a8f | Remaining condition |
| --- | --- | --- |
| Phase 0 prerequisite | #1 accepted, main run 48942551614 | none |
| Semantics and versioned interoperability | typed-ground-v1, WIRE.md, #4/#5/#6/#11/#12; 3210 wire decisions | independent review of final acceptance candidate |
| Malformed/forged/stale rejection | #4/#5/#6/#7/#11/#12/#24; regression tests | final exact-tree CI |
| Differential and oracle | 18432 statuses, 12288 Python-checked certificates, 98304 general Horn evaluations, 34816 incremental queries, 16384 multifactual rebind queries; new typed oracle candidate | final exact-tree CI |
| Resource limits and measured costs | fixed caller workspace, eight measured allocator paths, logical grounding/inference/verification budgets, wire byte/node/ref limits, #8/#10/#25 measured process RSS and time | see explicit limit scope below; no system-wide hard bound |
| Original rights retained | root LICENSE all rights reserved; dependency-free kernel; no cross-repo code/data reuse in Phase 1 | no public license or ownership assignment inferred; future integration requires separate rights check |
| Independent review and main regression | prior exact HEAD approvals and main regressions recorded in #3 | final candidate independent review, merge, main regression |

The new typed oracle compares explicitly instantiated rule products against
producer output, uses truth-assignment model intersection for a 13-atom
universe (64 template selections/orderings, two snapshots per selection),
checks typed proof verification and wire roundtrip for positive queries, and
exercises product overflow and empty-sort precedence. This is not exhaustive
typed language verification.

## Resource and adoption boundary

Use the simplest applicable mode. Prepared Demand is an evidence-backed
candidate for repeated selective queries; scan is the reference, fixed
workspace is the strict caller-scratch option. Prepared All remains a
comparison candidate. Incremental closure is experimental: #25 shows it
dominated by Prepared Demand in all four measured revision conditions in both
runs, not universal dominance. No dispatch/default change, no further
optimization without a workload demonstrating benefit.

Fuel bounds counted logical operations, not comparison bytes, allocation,
CPU time or wall time. Grounding rule count, proof nodes, wire bytes/references,
edit count and fixed slice payload are explicit limits; heap allocation and
snapshot/context clone costs are not globally bounded. Fixed-workspace
allocation probe covers eight tested paths after setup, not all executions.
RSS includes process/runtime and old/new overlap. CI timings are synthetic,
same-host exploratory results, not target-device SLA or system-level Pareto
proof. A hard process-wide memory guarantee would need a separately specified
budget/allocator or isolation contract; do not mark such a guarantee satisfied.

## Phase 2 boundary

Existing lojban_peg_rs, lojban-lexigen and lojban-proof interface inventory
in #3 remains a design input only. Require full parse consumption and no
truncation before lowering, admitted lexical signatures and explicit
unsupported semantics. No cross-repository code/data import or dependency
without rights and compatibility checks. Separate proof calculi require a
checked translation. Phase 2 is not accepted by this candidate.

This document is a proposed acceptance scope and evidence index, not an
acceptance decision. #3 remains open until the exact candidate review and
main regression, and resolution of any remaining mandatory gate (including
resource scope if a stricter guarantee is required). No self-approval.

## Phase 1n candidate: explicit byte contract and literal check

The original #3 scope explicitly requires cargo fmt/check/test/clippy. Add
literal cargo check --locked --offline --all-targets to CI; do not substitute
clippy for this evidence. The fixed workspace API now optionally rejects a
caller-provided slice payload exceeding an explicit max_bytes, before scratch
writes, with UNKNOWN(Bytes). The compact verifier optionally checks the visible
proof slice payload against a byte cap before checking the proof. Exact and
one-byte-short boundaries, no scratch mutation on byte rejection, zero-size
empty input, wrong query and fuel exhaustion are tested. Four additional
allocator probe paths measure these checked wrappers. Existing APIs remain
available; no default selection. Exhaustion gains a Bytes variant.

For node and reference slice lengths n and r, the budget checked is exactly
n * size_of::<Option<Node>>() + r * size_of::<usize>(), with checked arithmetic.
The caller must choose/allocate storage before passing slices; this is not an
allocation admission gate or bound on backing capacity, input snapshot, typed
grounding/admission, dynamic inference, proof wire allocations, stack or RSS.
No change to the original Issue #3 memory requirement. A final owner decision
is still needed on whether these explicit memory limits suffice for the Phase 1
reference kernel, or whether a stronger end-to-end budget is required. No
unilateral acceptance or deferral. The current candidate does not satisfy a
hard whole-process bound and #3 remains open.
