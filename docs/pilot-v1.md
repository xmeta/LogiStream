# Local finite evaluation plan v1

Owner-delegated scope for #14 #15 #19 #30 #32–36 #37. Freeze before
running. Falsification at small scale, with no claim about deployment,
population superiority or large models. Keep the Phase 0 and 1 gates.
Use reviewer-controlled conformance for #13 (the existing finite schema
cannot demonstrate semantic generalization). Separate reviewer runs and
report all discrepancies. No third-party corpora or weights. Local CPU,
one intra-op thread, float32, installed PyTorch only for optional research.
No paid compute or network. Limit each training process to 15 minutes,
record timeout, OOM and nonfinite losses as failures without replacement.
RAM/RSS sampled or process high-water, no enforced OS memory limit.

* Five paired initializations 11–15. Train each architecture on identical
  ordered synthetic updates (two roles, eight keys, eight values) for 100
  Adam steps, batch 32, length 8, lr .003. Query latest matching value.
  Exclude key 7 in role 1 during training. Evaluation per seed uses
  128 fresh episodes per stratum at length 8, held pair, role swap,
  independent random labels and length 32. Compare role-banked normalized
  delta updates to shared DeltaNet, gated delta with causal short convolution,
  shuffled write roles and one causal Transformer block. Hidden width 16.
  Small models isolate recurrence within CPU budget. Match tokens and
  steps, report parameters and wall time separately. No FLOP equivalence.
  Compare exact latest dictionary. Additional one-step online output
  adaptation on observed updates only and capacity-four slot overrides
  (LRU, novelty, frequency), alone and combined. No future query access
  on writes. No optional mechanism adopted on pilot evidence.
* Byte LM on original short English sentences, disjoint train/eval sentences,
  next-byte cross entropy at 32 and 128 bytes, same five seeds and models,
  30 steps of length 32 batch 8. Report bits/byte and perplexity, prefill
  and full recompute next-token latency. No pretrained or external data.
* Integration on fixed typed ground Horn facts. Compare checked direct
  inference with bounded candidate guidance, retrieval and replay.
  Vary fact order, withdrawal, input length and noise. Use 20 generated
  seeds. Count wrong acceptance, UNKNOWN, coverage, full accuracy, p50/p95
  elapsed time, logical limits, transfer and persistent bytes. Require zero
  wrong acceptances and exact agreement after replay. No compression or
  reuse of nonlinear state unless exact on tested traces (tolerance 1e-6).
* Primary learning contrast role minus shared accuracy at length 8.
  Report paired seed differences, mean and percentile bootstrap (10000
  resamples of seeds, RNG 20261213), descriptive only. All other contrasts
  exploratory, no significance tests or threshold tuning. Require lower
  endpoint above +.02 and no resource regression for consideration.
  Equal quality for system comparisons means identical per-input answers,
  with no increase in false accepts or failures. Require at least 10%
  time improvement without increased storage or peak memory, replicated
  independently, before adoption. Missing evidence leaves baseline in place.
  No deployment of optional optimization #16–18 #20–22 without such proof.
  No test-set feedback into training. Synthetic structural overlap is
  intentional for IID, external validity and semantic novelty remain open.
  Keep raw configuration, per-seed metrics, model identifiers, environment,
  commit/tree, failures and commands. No public weights or private cases.

## Development results (protocol commit efcbdc4, run cbf4852)

From a clean checkout run `python -m reproduction.learning_pilot reproduced/new-run`
with the recorded Python, NumPy, PyTorch and psutil (RSS probe). Run
`python -m reproduction.check_pilot` to audit results/pilot-v1 without torch.
Exact raw hashes identify these files only. Compare counts and training
digests on matched builds, with 1e-6 absolute tolerance for losses.
Wall time and memory vary. Each row below pools 5 × 128 queries per column.

|Model|Recall parameters|IID|Held|Swap|Random|Long|BPB 32 / 128|Training s (both tasks, all seeds)|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|Role|1001|.9953|.9750|.9953|.1375|.9875|5.091 / 5.019|8.24|
|Shared|1001|.8516|.6516|.8344|.1328|.6406|5.003 / 4.938|6.78|
|Gated|1082|.7812|.5828|.7516|.1375|.5641|5.124 / 5.079|8.90|
|Shuffle|1001|.5047|.4422|.5219|.1313|.3953|5.100 / 5.025|7.38|
|Attention|2664|.2922|.2516|.2922|.1422|.1531|5.341 / 5.333|2.23|

Paired IID advantage .14375 [.12031,.16719]. Exact dictionary solves
all non-random recall cases. Role uses twice the matrix state, training
cost increases and shared LM has lower BPB. No adoption. Adaptation added
one correct IID prediction across 640. LRU hit 237/640 long queries.
Novelty here only suppresses unchanged writes, frequency retains counters
over the finite domain. No demonstrated benefit for TTT or slot machinery.
Worker peaks 610–618 MB include interpreter and allocator. LM uses cyclic
windows of two original paragraphs. ASCII uses one high-bit bank in the
role model. No semantic role annotation, broad language inference, strong
optimized baseline, equal-state comparison, 128k or GPU claim.
