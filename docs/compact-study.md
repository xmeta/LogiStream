# Fixed-model recall and checked reachability study

Base d65a7d5. Freeze before measurement. Use the existing CPU environment and
original generated inputs only. No new training budget beyond refitting the
five archived role seeds, 100 updates each. Retain the original model and
solver as references. Keep failed trials and distinguish follow-up experiments.

## Recall

For the fixed two-role, eight-key, eight-output recall task compare

1. Original 16 by 16 state per role.
2. Left multiplication by the final linear layer, 8 by 16 per role.
3. Also project onto the eight possible queries, 8 by 8 per role.

Keep output bias outside recurrence. Require identical class decisions,
finite outputs and absolute logit discrepancy at most 1e-4. Report actual
worst error, including failures. No certification outside measured inputs.
Use new generator seeds 700000 + 10 * fit seed + condition index, 128
episodes each for IID, held, swap, random labels, long, 128 writes,
512 writes and repeated overwrites. Fixed CPU thread, float32, same fitted
weights. Check every output class, no retuning. Compare the exact dictionary
where latest write is the task. Measure construction, retained model bytes,
state bytes per stream, wall time at batch 1 and 128 for 8 and 128 writes,
median and p95 after warmup (11 paired repeats per seed, rotate order).
Count tensor storage separately from transient workspace and process peak.
Prefer smaller state when output conditions hold, total retained tensor
storage falls and median batch time improves by >=10% in each workload.
Independent repetition before use. No change to training, language model,
adaptive outputs, history or proof checker.

## Inference

On the exact eight-person parent graph, compare direct full Horn search
with a query-directed shortest witness and independent root verification.
Test all queries on all three-person graphs, all eight-person queries on
fresh fixed sparse, dense, cyclic, disconnected and empty graphs and
withdrawals. Include self-reachability via nonempty cycles. Reject schema
changes and invalid budgets. No answer on truncated negative search.
Use an independent closure oracle. Require zero wrong status or false
acceptance at sufficient budgets. Compare proof nodes, attempts (different
units), checks, paired p50/p95 wall time with construction costs and recheck
over the 20 integration inputs and larger graph suite. Keep as a separate
API if budget semantics differ. A speed claim requires >=10% median savings
in both suites and unchanged outcomes. No general Horn or OS resource claim.
