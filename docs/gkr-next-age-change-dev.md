# Finite next change for UTC age (#90)

The development-only schedule fixes a native UTC/Gregorian age query's Store
prefix, knowledge day and context, and varies only the valid day. Specify an
inclusive end, at most 3,660 days from the query. It returns the first later day
that changes the status, value, reason, dependency IDs and cited evidence,
rule, assumptions, trust or kind observable in the native answer. For three
exact native missing/not-effective diagnostics, only the echoed query date is
ignored when comparing meaning. The witnesses preserve the original diagnostics;
the before witness is the previous candidate segment's first day, not
necessarily the preceding calendar day.

The existing finite UTC age profile admits at most 128 rows: supported records
are birth-date facts, completed-years rules, integer exceptions and withdrawals.
For the fixed knowledge cut, potential boundaries are half-open entry/exit,
rule activation, a birth and annual anniversaries (including both existing
Feb 29 policies). Withdrawn targets still contribute boundaries, because a
retired row can contribute withdrawal evidence while it would be relevant.
No filtering by current positive support is assumed. Between consecutive
boundaries, the applicable records, rules and age are fixed. The ordinary
evaluator is called only on candidate dates, at its unchanged budget of 10,000.
Evaluated-day count is a diagnostic, not timing, memory or a resource guarantee.

A missing change is reported only through the specified end. Unsupported input
or stale reservations return UNKNOWN, distinct from an in-range unchanged
native UNKNOWN. The query must belong to the native replay's exact typed subset. The synthetic
oracle also checks that each witness is accepted by the real replay unchanged.
Validation rechecks the actual Store and supplied pin identity;
even a late append outside the fixed knowledge day invalidates the reservation.
This is a cooperative, quiescent, in-process diagnostic, not a credential,
persisted timer or concurrency contract. It reports only what the native
answer observes; for example it does not reconstruct unreported candidate
rule IDs from an ambiguous version diagnostic or parse reason text as evidence.
Partial dates, other attributes, symbolic clocks, scheduling services, and
general #90 acceptance are outside scope.

Run the synthetic oracle with
`python3 -B -m unittest tests.test_gkr_next_age_change_dev`.
