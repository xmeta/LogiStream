# Research registry / #104

`registry.json` is a versioned initial registry for selected current-status claims.
The six sections (architecture, hypotheses, claims, experiments, acceptance,
paper_mapping) are one JSON document to keep cross-reference changes atomic.
JSON avoids adding a YAML parser dependency. The historical paper and results
are not rewritten. The [v0.2 status supplement](../docs/LogiStream_Research_Status.md)
is a partial bridge, not a complete revised paper.

Run from the repository root, with Python 3.13 and no third-party dependencies:

```sh
python -m reproduction.verify_research_registry
python -m unittest tests.test_research_registry -v
```

Update contract: keep stable IDs and distinguish a research hypothesis's decision
from a component's implementation/adoption status. Add scoped evidence before
changing a decision; record the report's observed repository snapshot and Git blob
SHA (not the experiment's execution commit). The report must itself identify the
experiment version and link underlying results. CI checks current evidence bytes
against pinned blob SHA, not the ancestry or existence of the snapshot commit;
use a clean LF checkout for byte-exact comparison. If an evidence report changes,
review the change, retain the previous committed version, and update its pin and
affected claims explicitly. Do not silently overwrite prior experimental results.
Issue numbers are positive unique identifiers within each record; the offline
gate does not check live GitHub status. Policy and unexecuted proposals may
reference Issues rather than evidence. Update the mapped Markdown marker, status
and exact claim sentence alongside each registry change. The rest of the paper
remains subject to semantic review. A green gate is not proof of scientific truth,
complete paper coverage, genuine independent approval or formal acceptance.
Do not adopt untested mechanisms based on this registry.

When extending the registry, retain the exact-head CI / independent reviewer /
main regression / Issue synchronization contract. The full revised paper and
comprehensive claim mapping remain follow-up work under #104.
