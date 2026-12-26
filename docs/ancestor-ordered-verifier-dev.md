# Independent ordered ancestor-body comparator (development only)

This bounded 8×8 bit-row comparator independently recovers exact legacy first-support bytes, not shortest paths. No child result controls trusted input, prefix or work. Each round freezes outer masks; each lexicographic outer pair reads the current inner row before adding its births, and charges the whole current inner relation size. Each cell keeps the immutable support selected at first birth. No per-mismatch nested inner comparison is needed in this representation; this statement is about the logical operation formula, not measured speed or I/O.

Run on a trusted checkout with the four exact dependency blobs and a disposable executable local directory:
```
python3.12 -B -m reproduction.run_ancestor_ordered_verifier_dev --run --scratch /path/to/disposable/scratch
python3.13 -B -m reproduction.run_ancestor_ordered_verifier_dev --run --scratch /path/to/disposable/scratch
```

Fixed scope is strictly sorted positive original IDs 1–127, alphabet a–h, exact i64 cap, fixed ancestor operator and exact bytes. The real SQLite exercise uses the existing Ledger current-tip and historical-prefix replay and existing SnapshotStore checks. The supplied pin is trusted and stable, not taken from the candidate. A properly pinned older body can match after an extension while its normal current visibility answer is UNKNOWN; newer pin, foreign prefix and stale current tip are distinct. Logical rows and body bytes are unchanged. MATCH is a development diagnostic, not authorization or proof of external origin, atomicity, timing, concurrency or a replacement for the original Python authority. Does not enter stage/publish/rebuild or run by default.
