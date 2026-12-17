# v0.2 §10.16–17 archived-value audit

From the repository root run `python -B -E -S -m reproduction.audit_sections_1016_1017 .`. For the focused tests run `python -B -E -S -m unittest tests.test_audit_sections_1016_1017` from the same root. The optional audit pins the original paper and the four archived JSON files from public commit `2e50fdc6dc4077bd18d26985807f9ecbe89b5bd7`. It reports each matched physical line/column and fails on a mismatch. It does not run the experiments or change any existing checker, artifact, registry decision, or CI workflow definition. The added unit tests are included in normal discovery.

| Table header | Archive selectors, operations and units |
|---|---|
| L1205 | Transition edit band, 120 observations each; mean events/combines, and full input count. Checkpoint replay includes the edited block and remainder: N − floor(index/B)·B, not the edit index itself |
| L1213 | Stored payload modes in bytes; reduced keys replace the full key array, not the other event arrays |
| L1224 | Five recorded build values per method, one per seed (seeds 3200–3204), copied into each seed's 36 edit rows; require the copies to agree before taking the five-value median. Pool 60 edit timings per band for the edit median; both in ms |
| L1236 | Ten observations per residual; means of error, per-record relative error ×100, and bound |
| L1255 | Method and input, 120 edits per cell group (dense pooled 480); mean payload /1024 KiB, visits and raw event count |
| L1274 | Non-null rank counts in 160 block boundaries per input per safe method; aggregate denominator 800 |
| L1285 | Input, local8, first block at the same initial state/error, ten seeds per input/column; mean input_bound (P16), bound (P18), and observed error |
| L1294 | Input and method, five builds and 120 pooled edits; build/edit median ms and mean payload KiB |
| L1318 | Input and method, 80 pooled block timings per column; median ms |

Grouping and pooling are explicit rules that reproduce these displays; the paper does not prescribe every aggregation order or rounding convention. Decimals are parsed directly; the display check uses fixed precision and round-half-even, including 448.125→448.12. “Approximately zero” in the percentage column means absolute magnitude <0.0005 percentage points, the half-unit of the adjacent three-decimal column (there is no claimed rounding rule in the original for this qualitative label). Transition edit indices may repeat; grouping is by seed/band or seed/method/band and whole duplicate archive rows are rejected; the later archives carry explicit row keys. Cell comparisons do not select a tolerance after the fact. For the two prose maxima at L1283, the printed decimals agree under upward rounding, but this is a compatible convention, not a rule specified by the paper, so they are listed separately as unverified displays. This is neither execution-version identification, proof checking, performance replication, nor an adoption decision.
