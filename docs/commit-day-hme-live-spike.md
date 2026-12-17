# Current commit, knowledge day and HME receipt (Refs #358)

This optional development test joins existing fixed-profile checks on one
synthetic SQLite file. The #400 fixture is the only writer of canonical
raw records and matching commit annotations. A #389 receiver stays
alive while the committed view is read again through a separate read-only
connection at receipt. The native proof and public-principal visibility
checks, actual HME candidate, native receipt settlement and projection
still run. The caller fixes the pin, expected current commit cut and
knowledge day independently of the native reply.

Raw record 1 is admitted, withdrawn and readmitted. At the final committed
cut, the older knowledge day and the current day can both give true
answers. The older answer depends on ADMIT at position 2; only the answer
bound to the current ADMIT at position 4, with the intervening withdrawal,
is eligible. A comparison of single and split transactions keeps the raw
bytes and tip equal and distinguishes a logical prefix at 2 from a real
commit boundary. The development contract binds only this one fixed
original and uses the #400 profile's dependency ID, source and trust tuple.

Seven serial receipt traces cover current, older knowledge, stale pin,
missing commit boundary, undelivered support, visibility loss and
withdrawn waiting permission. Each original native reply uses two
logical visits and is charged once. In the delivery-gap and visibility
branches the same live receiver is kept after retirement: delivering
the missing record or restoring public visibility does not revive the
old response or charge it again. Only a genuine fresh response to a new
attempt of the same logical request projects, spending two more once.
Crossed old/new replies do not charge or project.

An additional 2×2 grid varies the first receipt’s knowledge day and
whether the publication moves S→T→S before receipt. Four original arrivals,
four repeats, and three new arrivals plus three repeats are compared
(14 rows, distinct from the original traces). An independent pure replay
of each prefix derives the raw digest, one-fact publication IDs and epochs,
historical support, disposition, projection and balances without using
the receiver or its outputs. It compares the real receipt-time read count
separately from a read-only historical observation. An early rejection
must not inherit the previous receipt's evidence. Flattening the epoch
in only one observed row is detected even when the publication ID is unchanged.
The expected knowledge date is fixed by the trace, not read back from the
receiver. Recorded and expected calendar dates are compared in full,
including the actual date and cut passed to each reopened lookup. The
observer lookup and receipt-time gate calls are logged separately; a
short-circuited gate has no recorded call arguments. The
comparison checks types as well as values, so an integer cannot replace
true and a float cannot replace an integer fee or publication generation.

Run `python -B -m unittest tests.test_commit_day_hme_live_spike -v` with a
writable directory for temporary SQLite files. The read restart here is
not a receiver restart or durable settlement. This is not forced native
cancellation, acceptance of an in-flight old native generation, unknown
fee accounting, external authorization, concurrency, performance or
overall acceptance of #358.
