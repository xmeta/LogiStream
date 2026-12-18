# Trusted macro declaration check (development only)

The caller independently fixes the version label, declared facts, goal, and every ordered rule including its full premise list. The offered declaration must match; only the trusted declaration supplies the query for the existing Horn checker. Candidate rule indices are checked, not trusted. The caller sets the cap. Returned ticks count the checker only, not preliminary matching.

The six fixed controls preserve declared-only proof checking and distinguish same-ID rule edits, different goals and unused-rule reorderings before invoking the checker. #249 already tests declared vs ambient facts; the addition here is binding the whole declaration before the existing check. This finite positive ground Horn example is not authentication, a macro compiler, a production adoption, or acceptance of #121.
