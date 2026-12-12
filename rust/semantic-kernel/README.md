# Candidate ground Horn kernel (Phase 1a/1b)

Original project materials are subject to the root LICENSE (all rights reserved).
No external Rust crates. Initial in-process reference, not a production trust
boundary or a general Lojban parser. Four binary predicates and ASCII tokens
match Python semantic_core.py. Nonderived means saturation without the query,
never classical falsity or verified negation. Candidate must pass the verifier.

Scan remains the reference baseline. Indexed all/demand modes use occurrence
lists, remaining-premise counters and optional backwards slicing. Duplicate
premises count individually. Fuel includes index construction, slice visits,
seed scans, wait entries, queue operations and proof references; it does not
bound bytes, string comparisons, allocation costs or time. Node limit bounds
proof node count. Exact in-process snapshot equality binds the proof, not a
portable digest. The differential example is a test-only text bridge, not a
production wire protocol.

Typed IR v1 has explicit exact sorts (Entity, Person, Object), declared binary
predicate signatures, a finite constant domain, range-restricted variables,
source IDs and deterministic lexicographic substitutions. Grounding is atomic
on errors/exhaustion and returns a ground rule list plus source substitutions.
The verifier checks the resulting ground snapshot, not the validity of lowering
or source provenance; that is a separate trust boundary. Typed facts have an
explicit validation helper. No subtyping, negation, functions or quantifier
alternation. No unbounded grounding claim.

Rust graph oracle covers 512 graphs / 4608 queries. CI also runs direct
Rust/Python comparisons across scan/all/demand (13824 expected cases), checking
every positive Rust proof with the Python verifier against the same rules.
No performance or Pareto superiority claim. Portable identity, bounded memory,
transaction API, broader differential tests and project integration remain open.
