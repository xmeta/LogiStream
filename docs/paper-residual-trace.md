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

For a cell, `role` describes what it does in the paper, separately from
`evidence_state`. Use these fields to distinguish comparator background,
citations, research design, falsification conditions and next policy from
prior reports. If a cell has more than one role, `components` lists the
individual roles and their evidence limits. A legacy counterexample is
a report, not a new run or a current adoption decision.

Citation numbers are scoped to the printed cell and are not independent
verification of the cited source. Mixed clauses give a component ID and a
half-open Unicode span in the trimmed cell. A null evidence ID is intentional;
a listed exclusion warns against borrowing evidence from a different setting.

The short component descriptions and source spans are checked as one
fixed mapping; this guards against copying a neighbouring description, not
against errors in the scientific content of the paper.

Selected non-table corrections return typed reference roles. Reported setup,
observations and design are not interchangeable, and these heading references
stay in the section that contains the claim. A theory or bibliography link
does not validate an implementation or attest an inaccessible original.
