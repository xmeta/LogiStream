# LSA-0-candidate-001-r6 — Guarded early mismatch selector (archived negative result)

- Status: **PROPOSED; NO_GO_HOLD**. Parent: [LSA-0](../versions/LSA-0.md). Historical source base: `f06caa62b418f3c6d280a46b4362709b1b485c9c`.
- implementation_sha: null; promotion: null. No accepted implementation or architecture promotion. Current architecture at this record: LSA-0, direct evaluation remains the default.
- Previous independent histories: [r3](LSA-0-candidate-001-r3.md), [r4](LSA-0-candidate-001-r4.md), [r5](LSA-0-candidate-001-r5.md). r6 is a new candidate record, not a rewrite of earlier candidates. r5's opt-in development selector and tests are unchanged.
- Rejected research direction: terminate this micro-refinement; no same-condition remeasurement, selective repetition, relaxed limits, or cherry-picked cells.

## Hypothesis and architecture delta

r5 showed that avoiding a zero-metered but physically costly failed recheck is sometimes useful, but the all-cell screen did not hold. Its development selector retains an immediately preceding own decided result and uses an exactly typed input comparison only to choose whether to perform the authoritative native recheck. r6 considered whether an early mismatch in that comparison can avoid subsequent field predicates.

Only `_same_key` changes in the frozen candidate. Both operands must be exact tuples of length seven. Each pair must pass exact type checks immediately before a safe value comparison. The schema and tissue are strings; organism and value are exact strings or None; presence and availability are the corresponding native enum types; completeness is exact bool. Enum and bool comparisons use identity. A mismatch returns False immediately without visiting later slots; True requires all seven field predicates/comparisons. A malformed trailing value cannot make an earlier mismatch become True. Exact type boundaries prevent arbitrary foreign equality, hashing, or conversion.

The current-input key construction, prior own-receipt lifecycle, native evidence and binding recheck, scope labels, residual logical cap, fallback, UNKNOWN clearing, and full output semantics are unchanged. It is not an authorization token, ACL, authenticated scope, external proof receipt, or product cache. The experimental variant is an archive only:

- [old-selector.py](../evidence/LSA-0-candidate-001-r6/old-selector.py), 5,636 B, SHA-256 `963589357110c697698fc778e0753eeb205c6338d23e90a193d581c3431ec165`.
- [new-selector.py](../evidence/LSA-0-candidate-001-r6/new-selector.py), 6,373 B, SHA-256 `0dec9caeac0ad2c9339711d639934bf7a89c3465e79dc92bcaf117f0b056b6bc`, Git blob `55eb827ac82d448fb3c93ed680b5e508b5b62b76`.
- The existing r5 development module and its unchanged tests remain as-is. Early-exit code is not imported into a live execution path.

## Functional evidence (successful, finite)

Independent full-byte and AST comparisons confirm only one function changes. The six historical source blobs, r3 fixed case sequence and canonical row digest are preserved. The author runner and subsequent independent rerun passed six unchanged tests each for old/new. The independent implementation checked direct, unconditional recheck, old selector and new selector on every one of the fixed 72 requests: 54 ALLOW, 12 DENY, 6 UNKNOWN per path; complete status/reason/binding/proof/cut agreement and appropriate no evidence for UNKNOWN; actual calls, route, cap and receipt lifecycle unchanged. Canonical row SHA-256 `30f506c1c9998cfc09c2e1efcaf975c28d0f5f4edf306a1ecbcc3df4b3200930`. Direct logical ticks 22,371; unconditional/old/new 15,806 each; old/new recheck 24, full evaluation 48. No added logical tick improvement. Additional independently executed 16,384 typed key-pair truth-table comparisons, foreign objects and both-sided/late poison, scope, proof/cut/binding corruption and residual-cap boundaries all pass, no hostile callbacks.

| finite series (each mode) | old → new field validity predicates | old → new shape calls | equality comparisons old/new |
|---|---:|---:|---:|
| same valid | 154 → 154 | 22 → 8 | 49 / 49 |
| version/context alternation | 154 → 78 | 22 → 8 | 11 / 11 |
| mixed same version | 126 → 100 | 18 → 8 | 22 / 22 |
| all 9 cells | 1302 → 996 | 186 → 72 | 246 / 246 |

Same-key calls 57 → 57. These are counts of source-level predicates from instrumentation, including optional fields as one predicate each, not elapsed time, instruction count, energy, or proof of speedup. In particular the repeated-identical series does not reduce predicate count.

## Physical evaluation: pre-fixed one attempt

The experimental design is **not** r5's previous comparison against unconditional recheck. Within each fresh three-child triplet A is direct, B exact archived old selector, C exact new selector. Every arm loads the same six source modules and both selector modules. K logical cap 4096 per request, nine cells (three series × whole/cone/suspended), 12 triplets/cell and balanced six order permutations twice. Parent budget 120 seconds and child timeout 20 seconds. In each child, cold one eight-request stream, eight warmup streams, thirty-two timed streams, separate frozen-output no-op replay/consumption. Measurements include input construction, native binding and evidence, selector overhead and equal CRC/tick/decision consumption, separate prep/cold/warm/parent/no-op telemetry and Linux ru_maxrss KiB. No overhead subtraction. Independent full preflight 72×3 exact outputs and actual route/cap/receipt checks; timed stream CRC/tick/decided only, representative raw tuple per child, not separate proof scoring of 82,944 individual requests.

One actual experiment: 108 triplets, 324 measurement children plus one preflight child, 82,944 timed requests (27,648 per arm, 25,344 decided and 2,304 UNKNOWN), 0 missing, 33.869871913 s within 120 s. Linux x86_64 6.18.64, Python 3.12.16; 1 ns advertised wall and CPU clock resolution, not measurement precision. Source/selector payload, harness, cold/warmup included in ru_maxrss, not solver-only memory. Independent static reaggregation of every raw cell and metric agrees with 5,670 reported numerical scalars; no independent second physical experiment. At n=12, bootstrapped 95% median paired intervals are descriptive only; block p95 is nearest-rank maximum of twelve 256-request blocks, not individual latency p95.

The pre-fixed finite screen requires every cell C/A *and* C/B paired-median CI upper ≤ 1.00 for wall, CPU, RSS warm and final; every observed pair RSS ratio ≤ 1.00; A same valid/whole C/A wall upper < .95; and B version/context alternation/suspended C/B wall upper < 1.00. Any failure stops this direction. Report lower-is-better wall ratios by cell, with maximum observed warm RSS ratios (full warm and final CPU/RSS results are in the archives).

<!-- physical-history table:start -->
| cell | wall C/A [95%] | wall C/B [95%] | max RSS C/A | max RSS C/B | screen C/A / C/B |
|---|---|---|---|---|---|
| A_same_valid/whole | 0.401 [0.356, 0.458] | 1.066 [0.988, 1.140] | 1.000265 | 1.000265 | HOLD / HOLD |
| A_same_valid/cone | 0.453 [0.389, 0.582] | 1.041 [0.954, 1.197] | 1.000265 | 1.000265 | HOLD / HOLD |
| A_same_valid/suspended | 0.563 [0.525, 0.609] | 0.986 [0.904, 1.100] | 1.000000 | 1.000795 | PASS / HOLD |
| B_version_context_alternation/whole | 1.074 [0.875, 1.172] | 0.966 [0.878, 1.090] | 1.008287 | 1.000265 | HOLD / HOLD |
| B_version_context_alternation/cone | 1.054 [0.959, 1.100] | 0.991 [0.859, 1.128] | 1.000265 | 1.016986 | HOLD / HOLD |
| B_version_context_alternation/suspended | 0.976 [0.914, 1.115] | 0.956 [0.919, 1.172] | 1.008481 | 1.008481 | HOLD / HOLD |
| C_same_version_mixed/whole | 0.944 [0.827, 1.352] | 1.010 [0.897, 1.266] | 1.000795 | 1.001060 | HOLD / HOLD |
| C_same_version_mixed/cone | 0.944 [0.824, 1.062] | 0.952 [0.886, 1.013] | 1.000000 | 1.000265 | HOLD / HOLD |
| C_same_version_mixed/suspended | 0.842 [0.741, 0.998] | 0.965 [0.857, 1.100] | 1.000265 | 1.016433 | HOLD / HOLD |
<!-- physical-history table:end -->

C/A gate passes **1/9**, A same valid/suspended only. C/B passes **0/9**. All nine C/B timing intervals cross 1. C/B all-pair RSS nonincrease fails every cell. The A whole anchor passes, upper 0.457798 < .95. The pre-designated B alternation/suspended incremental comparison is C/B median 0.956354, interval [0.919477, 1.172391]; upper < 1 fails. C/A timing passes four cells only; seven cells fail the C/A maximum observed RSS nonincrease criterion, and the full C/A screen is one cell. Fixed prospective screen therefore **NO_GO_HOLD**. Predicate reduction did not establish physical non-regression or incremental improvement. Retain the negative result, stop small comparison refinements, no same-condition repeat.

No statistical/product noninferiority, real workload generalization, I/O/SQLite, external authorization, actual product latency, or version adoption is claimed. No new experiment is authorized by this record. Publication of an immutable negative research record does not activate an implementation.

## Evidence and reproduction

The evidence directory [r6 evidence](../evidence/LSA-0-candidate-001-r6/provenance.json) preserves original SHA-256 pins, distinct derivative hashes for public-relative paths, and byte-identical exact artifacts. Key original artifact digests:

| Artifact | Original SHA-256 |
|---|---|
| author functional note | 16976d5e36daaef22877a229ff6cfcc23e66bc5a37b3850e7e246c2c50e681aa |
| independent functional report | 3070c7685c5b2949e3cd319697ba7105336fa6a47a5e276b97718bca2423497c |
| physical plan | 4643c3a0fe140ed1aad0f2ccb6e8164bdef6e99b8778fe57ddb2fd9d5510719f |
| raw physical output | 792304292c470abd2f74f3d369b19e518c4a7131dd4b24cf25d49a93007786c6 |
| full concatenated summary | 15bf76b806689867faacd1a96ee27d30acb273f66026925adce539d84e35ec56 |
| independent static audit | bb1e6e6b0a196a9b013e92d4df487f73b2866ac0f7cbe3f4065cf35a50bc85b3 |
| independent static report | c278d72cd0de80cd1e17d57db92adaf6e4af524a8c5330f1e763a0e7e70270ed |

Read [functional author archive](../evidence/LSA-0-candidate-001-r6/functional-author.md), [independent functional report](../evidence/LSA-0-candidate-001-r6/functional-independent-report.md), [physical plan](../evidence/LSA-0-candidate-001-r6/physical-plan.json), [physical report](../evidence/LSA-0-candidate-001-r6/physical-report.md), and [independent static report](../evidence/LSA-0-candidate-001-r6/physical-independent-report.md). Exact raw/plan/worker/orchestrator/analysis, each four summary-part and manifest, independent per-cell 9 JSON files, and author/payload/functional verification artifacts are fixed in the evidence directory. The archived source, worker and profile scripts are data for historical inspection. Do not rerun timing.

The deterministic audit `python -B -m reproduction.cellxgene_selector_early_exit_history` and its one independent test file reconstruct historical r3 expected rows with existing r3/r4/r5 utilities, check the two frozen selector sources and AST change, preserve earlier artifacts/index entries, verify raw schedule/telemetry and both mandatory gates, and recompute recorded statistics without starting a solver, subprocess, or measurement. It intentionally transforms r5's derived selector-route dispatch to B=old selector and C=new selector instead of using the r5 unconditional-branch raw checker. A historical archive remains valid if a future unrelated live implementation evolves; its original bytes are held under archival SHA pins. Formal independent review of this evidence package is separate from the earlier independent functional/static evidence contributors.

**Acceptance boundary:** This is only a documented proposal with rejected physical evidence. Separate independent formal review and mainline integration evidence are required before publishing any archival change. No adoption or version increase follows from publication.
