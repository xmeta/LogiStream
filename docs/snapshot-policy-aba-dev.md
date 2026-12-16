# One cut, three decisions (Refs #99)

All rows use one disposable synthetic SQLite store per case with an
unchanged raw tip/watermark. Before staging, explicitly set the relevant
RETENTION to default and the ACL to public. After staging on A, publish B and roll back to
A, whose pointer epoch has now advanced. The held #385 reply is retired and
settled once before closing; its repeat is rejected and it never projects.
It is not transferred to the reopened process/store.

| Additional policy events after staging | Pending publication after reopen | Fixed A reader with the current policy |
| --- | --- | --- |
| None | COMMITTED after normal recheck | VERIFIED |
| Relevant RETENTION changed then restored | REBASE_REQUIRED | VERIFIED |
| Relevant ACL hidden then restored | REBASE_REQUIRED | VERIFIED |
| Relevant ACL remains hidden | REBASE_REQUIRED | UNKNOWN |
| ACL on an unadmitted, unused record | COMMITTED after normal recheck | VERIFIED |
| ACL on a disconnected but admitted record included in the manifest | REBASE_REQUIRED | VERIFIED |

After a successful publication, roll back to A again. Retrying that job
returns the historical already-published receipt while leaving A and the
rollback epoch current. A rejected retry remains rejected.
Fixed-version reading uses current visibility and does not authorize a
staged write. RETENTION events here exercise only conflict detection, not
expiry, retention enforcement, deletion, or authentication. The example
does not claim concurrent cross-process receipt delivery or real durability.

Run `python -m unittest tests.test_snapshot_policy_aba_dev`.
