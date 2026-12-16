# Fixed v0.2 residual trace

From an unchanged trusted checkout, run:

```sh
python -m reproduction.paper_trace.audit_residual
python -m reproduction.paper_trace.audit_residual --line 470 --atom L470-C121-153
python -m reproduction.paper_trace.audit_residual --line 484
python -m reproduction.paper_trace.audit_residual --line 1558 --column 8
python -m unittest discover -s reproduction/paper_trace -t . -v
```

The original lookup remains unchanged. This opt-in view pins the same paper and
registry and joins their existing lookup result with a coordinate-specific note.
Prose offsets are half-open Unicode offsets after trimming the line. Table rows,
columns and saved selectors are distinct even when printed values coincide.

A scope note is not a scientific result. A saved snapshot and a registered or
unknown execution version are different. Generated tables and the selected
historical audit have earlier recorded checks (main commit 641ed728cdada109d3e24971468c0322c18b7c9d, Research job 153125979378). The earlier historical check covered 16 tables and 527 cells, not execution provenance. This command does not recalculate saved artifact values. Other saved reports are source
locators, not fresh agreement with printed aggregates or reruns. A structural
parent, draft, unavailable measurement or unresolved attribution is shown as
such. The supplement does not reproduce the original table cells. Notes may identify denominators or conditions.
Counts are source coordinates, not the count of independent technical claims.
The lookup does not certify completeness, truth or acceptance; the explicit
acceptance gate still exits 3. Different paper/registry blobs are refused
before producing results. No network access is needed.

Exit 0 means the query completed, including an unmapped atom (residual null).
For L1099/C2–C6, both saved selections are null; no test field is bound.
