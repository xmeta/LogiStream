# Synthetic backlink (development only)

Two cards keep exactly the same summary and block. The trust-side fixture
selects the same original. With the backlink, the existing #95 restore
checks the block against the original; the fixture also checks the RID,
version, byte range and digest. Without the backlink, the result is UNKNOWN
without attempting restore. Neither case modifies the original or block.

TRACEABLE is byte-level traceability, not a claim that the summary is true
or meaningful. This adds no codec, storage, authorization, or runtime
integration, and makes no performance or overall #432 acceptance claim.
