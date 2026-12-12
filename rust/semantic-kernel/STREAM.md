# LF admission profile v1 (#31, #19)

The caller pins an admitted schema, facts, retrieval epoch and format per decoder.
Push one byte at a time. Only LF emits a proposal or rejection. No stripping CR,
normalization, EOF completion or recovery before LF. UTF-8 is checked on the
whole frame. Invalid, empty, over-cap and unfinished frames reject. No RNG,
retrieval, future parse or query is available to decoding. Start a fresh
decoder on context change. An event carries no permission.

| Resource | Enforced unit | Exhaustion |
|---|---|---|
| Pending input | cap payload bytes excluding LF, per decoder | discard through LF or EOF, reject once |
| Admission | cap edits per nonempty batch, one version increment | no partial knowledge returned |
| Replay | max_records single-edit transactions, max_bytes each | error, no partial result |
| Position and snapshot version | checked u64 increments | error |
| Inference and proof | existing independent fuel and node limits | UNKNOWN |

Trusted callers bind a checkpoint to the original stream and epoch and retain
the ordered log externally. Replay requires contiguous positions and a trusted
end. It does not authenticate substituted records or reconstruct multi-edit
transactions. Keep their original batch boundaries and call admit again.
Invalidate all dependent caches on change. Recompute downstream history from
genesis after withdrawal unless an earlier unaffected checkpoint is known.
Use UNKNOWN on missing records. Equal snapshots and equal epoch are deliberately
interchangeable. The epoch is a caller assertion, never parsed from input.

For the test profile the existing compiler fixture fixes domain, schema and
ground rules, payload cap 11 for parent(a,b), one edit per replay step.
No external spill. Vec capacity, retained proposals, input rate, revisions,
caller log, simultaneous snapshots, RAM and wall time have no global cap.
Deployment must separately bound these. No OS isolation claim.
