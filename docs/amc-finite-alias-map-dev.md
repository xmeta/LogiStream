# Finite alias-map replay (development only)

For the fixed four-event history and two UTC queries, a caller supplies the original store, its pin, and a trusted bijection from derived IDs to original IDs. Replay decodes the candidate, including the withdrawal target, in original order and compares the full result against the original. Matching values or a shared source label cannot justify collapsing the two opposition records.

READY covers only this reversible fixture; ORIGINAL means reuse the checked original rather than the candidate; UNKNOWN means the required original, mapping or pin is unavailable or out of scope. No general omission, arbitrary C^k, authentication, deployment, or #96 acceptance. The older repeat test covers reorder and omission; this check adds trusted reversible renaming.
