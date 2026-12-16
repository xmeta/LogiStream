"""Opt-in coordinate trace for the fixed public paper, not acceptance."""
import argparse
import hashlib
import json
from pathlib import Path

from .audit_atoms import coordinate
from .audit_paper import (
    Audit, BASE, PAPER_BLOB, REGISTRY_BLOB, FAIL_CLOSED, check,
    package_json, pinned_input_bytes,
)
from .inputs import repo_root

DATA = Path(__file__).with_name("audit_residual_data.json")
PIN = "50bcdc8a6fe97406f31b0bba2075e7d173c11708afa1e4ec2af088014edf24a0"


def payload():
    check(DATA.is_file() and not DATA.is_symlink(), "RESIDUAL_PATH")
    with DATA.open("rb") as stream:
        raw = stream.read(524289)
    check(len(raw) <= 524288 and hashlib.sha256(raw).hexdigest() == PIN, "RESIDUAL_DIGEST")
    return json.loads(raw)


def index(rows, name):
    result = {row[0]: row[1:] for row in rows}
    check(len(result) == len(rows), name)
    return result


class Residual:
    def __init__(self, audit, data):
        self.audit = audit
        check(data["source"] == [BASE, PAPER_BLOB, REGISTRY_BLOB], "RESIDUAL_VERSION")
        self.theory = index(data["theory"], "DUPLICATE_THEORY")
        self.lines = index(data["non"], "DUPLICATE_LINE")
        self.clauses = index(data["clauses"], "DUPLICATE_CLAUSE")
        self.tables = index(data["tables"], "DUPLICATE_TABLE")
        self.guards = index(data["guards"], "DUPLICATE_GUARD")
        coords = {coordinate(x) for x in audit.atoms.values()}
        expected = {x["key"]: (n, x["span"]) for n, opts in audit.atom_groups.items() for x in opts
                    if (n, tuple(x["span"]) if x["span"] is not None else None, None) not in coords}
        check(self.theory.keys() == expected.keys(), "THEORY_SET")
        def located(n):
            return type(n) is int and 0 < n <= len(audit.lines) and audit.lines[n-1].strip()
        for key, (line, span, state, ref, reason, missing, provenance) in self.theory.items():
            check((line, span) == expected[key] and reason and state in
                  {"ATOM", "NOT_STANDALONE", "EXISTING_SEMANTIC_TRACE", "NEEDS_ADJUDICATION"}, "THEORY_LOCATION")
            if state == "ATOM":
                check(ref is None and missing in {"DESCRIPTION_ONLY", "DECLARED_SCOPE_ONLY",
                     "NO_INDIVIDUAL_EVIDENCE"}, "THEORY_EVIDENCE")
            elif state == "NOT_STANDALONE":
                kind, value = ref
                target = self.theory.get(value) if kind == "THEORY_ATOM" else None
                check((kind == "LINE" and located(value) and value != line) or
                      (target and value != key and target[2] == "ATOM" and target[1]), "THEORY_PARENT")
            elif state == "EXISTING_SEMANTIC_TRACE":
                check((ref[0] == "ATOMS" and all(k in audit.atoms for k in ref[1:])) or
                      (ref[0] == "PROPOSITION" and any(
                          ref[1:] == [f"P-{p['number']}", p["line"]] for p in audit.propositions)), "THEORY_TRACE")
            else:
                check(ref is None and provenance, "THEORY_ATTRIBUTION")
        excluded = {v[0] for v in self.theory.values()}
        check(self.lines.keys() == {n for n in range(1, len(audit.lines)+1)
              if located(n) and n not in audit.data_rows and n not in audit.table_markup
              and n not in audit.atoms_by_line and n not in excluded}, "LINE_SET")
        for n, (state, refs, reason) in self.lines.items():
            check(state in {"PART", "METADATA", "EXISTING", "REFERENCE", "MIXED"} and reason, "LINE_STATUS")
            if isinstance(refs, list):
                check(all(located(x[0] if isinstance(x, list) else x) and
                          (x[0] if isinstance(x, list) else x) != n for x in refs), "LINE_PARENT")
        check(self.clauses.keys() == {n for n, v in self.lines.items() if v[0] == "MIXED"}, "CLAUSE_SET")
        for n, (clauses,) in self.clauses.items():
            end = 0
            for start, stop, state, reason in clauses:
                check(start == end and start < stop and reason and state in {"EXISTING", "ATOM"}, "CLAUSE_SPAN")
                end = stop
            check(end == len(audit.lines[n-1].strip()), "CLAUSE_END")
        check(self.tables.keys() == audit.tables.keys(), "TABLE_SET")
        self.rows = {}
        for header, (meta, rows) in self.tables.items():
            by_line = index(rows, "DUPLICATE_ROW")
            check(by_line.keys() == {n for n, h in audit.data_rows.items() if h == header}, "ROW_SET")
            width = len(audit.tables[header])
            source = meta.get("source")
            eid = None
            registered = meta["mode"] == "REGISTERED_TABLE_REPROJECTION"
            if registered:
                eid = source["evidence_id"]
                check(eid in audit.scope["table_scopes"][str(header)]["exact_evidence_ids"], "TABLE_EVIDENCE")
                report = audit.evidence[eid]
                check(source["saved_snapshot"] == report["snapshot"] and any(
                      [art[k] for k in ("path", "blob_sha", "execution_commit", "version_source")] ==
                      [source[k] for k in ("path", "blob", "execution_commit", "execution_source")]
                      for art in report["artifacts"]), "TABLE_EXECUTION_PIN")
            elif source:
                check(source["evidence_id"] is None and source["execution_commit"] is None,
                      "ARCHIVE_NOT_EXECUTION")
            for n, (refs, selector, cells) in by_line.items():
                check(len(cells) == width == len(meta["roles"]) and all(map(located, refs)), "ROW_WIDTH")
                cells = [list(c) for c in cells]
                for cell in cells:
                    state, reason_id, binding, parents = cell
                    check(type(reason_id) is int and 0 <= reason_id < len(data["cell_reasons"]), "CELL_REASON")
                    reason = data["cell_reasons"][reason_id]
                    cell[1] = reason
                    check(state in {"PARENT_CONDITION", "SCOPED_REPORT", "SAVED_NOT_EXECUTION",
                          "DESIGN_NOT_EXECUTION", "ANALYSIS_NOT_MEASUREMENT", "CITATION_ONLY",
                          "EXPLICIT_NO_MEASUREMENT", "UNCONFIRMED", "HISTORICAL_STATUS",
                          "REGISTERED_REPROJECTION"} and reason and all(map(located, parents)), "CELL_STATUS")
                    check((binding is None and state != "REGISTERED_REPROJECTION") or
                          (registered and binding == eid and state == "REGISTERED_REPROJECTION"), "CELL_EVIDENCE")
                self.rows[n] = (header, refs, selector, cells)

    def lookup(self, n, c=None, key=None):
        old = self.audit.lookup(n, c, key)
        if c is not None:
            h, refs, selector, cells = self.rows[n]
            state, reason, evidence, parents = cells[c-1]
            residual = {"status": state, "reason": reason, "registered_evidence": evidence,
                        "source_lines": sorted(set(refs + parents)), "selector": selector,
                        "header_line": h, "column": c, "table": self.tables[h][0],
                        "prior_gate_role": ("TABLE_AUDIT_HISTORY_ONLY; individual cell-selector agreement not established here"
                            if self.tables[h][0]["mode"] == "ARCHIVE_VALUE_MATCH_NOT_RERUN" else None)}
        elif key is not None:
            residual = self.theory.get(key)
            check(residual is None or residual[0] == n, "THEORY_WRONG_LINE")
        else:
            residual = {"line": self.lines.get(n), "clauses": self.clauses.get(n),
                        "guard": self.guards.get(n), "theory": {k:v for k,v in self.theory.items() if v[0] == n}}
        return {"existing": old, "residual": residual, "scientific_acceptance": FAIL_CLOSED}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", nargs="?", type=Path, default=repo_root())
    p.add_argument("--line", type=int)
    opts = p.add_mutually_exclusive_group()
    opts.add_argument("--column", type=int)
    opts.add_argument("--atom")
    p.add_argument("--require-accepted", action="store_true")
    ns = p.parse_args(argv)
    check(ns.line is not None or (ns.column is None and ns.atom is None), "LINE_REQUIRED")
    r = Residual(Audit(*pinned_input_bytes(ns.root), package_json("audit_manifest.json")), payload())
    result = r.lookup(ns.line, ns.column, ns.atom) if ns.line is not None else {
          "theory_locations": len(r.theory), "non_table_lines": len(r.lines), "tables": len(r.tables),
          "cells": sum(len(row[-1]) for row in r.rows.values()), "scientific_acceptance": FAIL_CLOSED,
          "counts": "source coordinates, not distinct verified propositions"}
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 3 if ns.require_accepted else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        raise SystemExit(f"audit blocked: {exc}")
