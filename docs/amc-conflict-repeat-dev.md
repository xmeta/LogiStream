# Repeated conflict comparison with explicit raw fallback

This is one fixed UTC, synthetic development diagnostic for #96. Two
distinct observations share a source label and conflict at the first
knowledge cut. One is withdrawn at the second cut, leaving a supported
NO_RESPONSE and the withdrawal receipt. The raw owner and pin are fixed.
The test hand-pins the two raw outcomes independently of any candidate;
the runtime uses full GKR pin/bind/replay on the source and each new Store.

C1 reverses the two same-day facts, keeping the later withdrawal last.
C2 consumes that actual C1 and normalizes same-day presentation order.
Both reconstructions must preserve all typed origin rows by their distinct
IDs and reproduce the answers. The candidate's actual AMC job must already
be structurally validated, but that is not proof of semantic completeness.
Losing either the opposing observation or the withdrawal or declaring an
incomplete mapping cannot pass the semantic preflight. A defect confined
to C2 also cannot pass.

READY is only a preflight response; it does not commit the AMC job or call
a publisher. ORIGINAL returns the separately checked raw replay, never the
untrusted derived answer. If the fixed trusted original is unavailable or
cannot be pinned and replayed, UNKNOWN has no answer. The test does not
establish a production publication hook, durable recovery, general
equivalence, Lean certification, natural-language semantics or #96 acceptance.

Run `python -m unittest tests.test_amc_conflict_repeat_fallback_dev`.

A four-row contrast adds another opposition with the same source and value
but a distinct ID. Withdrawal clears only its target; conflict persists
and the withdrawal ID remains in the later replay dependencies. Either
stage dropping the second opposition is refused even where the verdict
still reads UNKNOWN. The trusted policy and operator versions and the
item tier, rationale and Unknown epistemic status are fixed by this probe;
a structurally valid job cannot promote the epistemic status or transplant
another version. These are synthetic fixtures, not a general transform API.
