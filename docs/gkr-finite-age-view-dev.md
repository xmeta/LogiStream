# Finite caller-selected GKR age view (#90)

The local `AgeView` pins an existing GKR Store and a tuple of caller-selected
UTC age queries. Each later cut must be the same Store's strict append of
the earlier view cut. Source rows are validated and copied with the existing
replay contract; no new source or persistence format is used. A rejected
update reports UNKNOWN. A read returns no cell under an expired or
different pin. This fixture assumes a cooperative, single, quiescent owner.

The initial view evaluates all supplied cells with the normal evaluator.
After an append, the selector uses potential reads, not existing successful
evidence: a missing birth fact can become available. Age facts, exceptions,
and their withdrawals select matching entities, inclusive knowledge
days and the target's half-open valid interval. A withdrawal may target an
earlier insertion in the same valid append. Rule changes select every query
visible at their knowledge cut, even before rule effectiveness. This can
reevaluate unrelated cells. Unioning changes can also refresh a cell whose
final value and trace do not change; this is not a minimal invalidation set.

At most 128 stored rows and 128 unique queries are accepted. The supported
profile is UTC birth-date facts, completed-years age rules, integer age
exceptions, and their retractions. This bound keeps interval pruning away
from scan-budget exhaustion with the fixed evaluator budget of 10,000.
Other histories, invalid pins and rewritten prefixes are not evaluated
by the incremental route. The current public evaluator still handles
contradictions as UNKNOWN. Matching includes result, trust, rule,
dependencies and original cited rows, not just the age.

Only selected queries are re-evaluated, but prefix validation and cloning,
selector work and indexing still cost resources. There is no speed,
resource, persistence, concurrency, production or #90/#92 acceptance claim.
