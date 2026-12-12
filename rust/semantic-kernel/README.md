# Candidate ground Horn kernel (Phase 1a)

Original project materials are subject to the root LICENSE (all rights reserved).
No external Rust crates. This is an initial in-process Rust reference, not a
production trust boundary or a Lojban parser. Scope matches the four binary
predicates, ASCII token grammar, positive nonempty ground rule bodies, and
immutable versioned snapshots in Python semantic_core.py. Nonderived means
saturation without the query, never classical falsity or verified negation.
Candidate must pass the verifier before it is treated as a proved result.

Producer uses deterministic ordered facts and repeated rule scans. Proof checks
each fact/rule and ordered backward references, exact snapshot content and
version, final query. Proofs currently hold an Arc to the snapshot and compare
exact structure, not a portable SHA-256 identity or wire protocol. Fuel counts
seeds, rules and body visits in the producer, steps and references in the
verifier; node limit bounds proof node count. No total byte, comparison,
allocation or time budget yet. No typed variables, grounding, indexed demand
evaluation, streaming parser, provenance IDs, or Python differential harness yet.
Independent exhaustive three-node reachability tests are a first oracle only.
No performance or Pareto superiority claim. Phase 0 main CI and independent
review of this candidate are required before integration; issue #3 remains open.
