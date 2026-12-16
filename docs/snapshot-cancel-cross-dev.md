# Post-run cancellation across raw and publication changes (Refs #358)

The bounded serial fixture uses one original SQLite ledger, the existing
snapshot and HME receiver, and the native direct parent. The test connects
the existing `cancel_after_run=True` call to the ordinary receiver; the
response, provenance checks, settlement and projection are not replaced.
The oracle is hand-fixed from the six input events, including expected
current and withdrawn publication readings and separate pointer epochs.

| Event | Spent / held / available | Projections |
| --- | --- | --- |
| Allowance above ceiling refused before reserve | 0 / 0 / 12 | 0 |
| Reserve 4, cancel after native execution | 0 / 4 / 8 | 0 |
| Original re-admitted, publication returns to A, position 6 arrives before 5 | 0 / 4 / 8 | 0 |
| Receive the late cancelled response once; reject its repeat | 2 / 0 / 10 | 0 |
| Reissue same request with allowance 1; native budget UNKNOWN settles | 3 / 0 / 9 | 0 |
| Reissue same request with allowance 4: native PUBLISHED while HME still has a gap | 3 / 4 / 5 | 0 |
| A: receive before catch-up, retire even though native result is current | 5 / 0 / 7 | 0 |
| A: apply 5 then 6, reject retired result, reissue again and receive fresh result | 7 / 0 / 5 | 1 |
| B: apply 5 then 6 after native publication but before receipt, then receive the same live result | 5 / 0 / 7 | 1 |

The two branches distinguish the receipt-time HME check from a check only at
offer or native publication. In both, strict replay and current public
support already agree; only the selected HME route's actual catch-up differs.
An old/cancelled or retired reply cannot be used against a reissued key.

The active raw support before and after withdrawal is the same original ID.
Old published A is not evidence of a fresh receipt. Historical B remains
absent even after the raw readmission. Amounts are logical rule visits,
not resource measurements. No concurrency, network delivery, durable
receipts, production authorization, or full #358 acceptance is established.

Run `python -m unittest tests.test_snapshot_cancel_cross_dev`.
