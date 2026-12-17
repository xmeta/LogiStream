"""Opt-in coordinate trace for the fixed public paper, not acceptance."""
import argparse
import hashlib
import json
import re
from pathlib import Path

from .audit_atoms import coordinate
from .audit_paper import (
    Audit, BASE, PAPER_BLOB, REGISTRY_BLOB, FAIL_CLOSED, check,
    package_json, pinned_input_bytes, split_cells,
)
from .inputs import repo_root

DATA = Path(__file__).with_name("audit_residual_data.json")
PIN = "ea715ba6e731cdf92b262fb9a35f9a19bdf1f8dc363e125d87cef63111f4e67d"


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


# Administrative roles are not validation states. Specific columns with
# research meaning override the coarse display/metric role in the table index.
# Positions are zero-based Unicode spans after trimming the physical cell.
COMPONENT_LOCATIONS = {
    (1721, 3): (
        ("BIASED_FIXED_BANK_REPORT", 0, 11, "HISTORICAL_REPORT", "REPORTED_EXECUTION_UNVERIFIED", "Prior counterexample under biased input; not the separate E-ROLE conditions."),
        ("FIXED_PARTITION_POLICY", 11, 21, "NEXT_POLICY", "POLICY_AS_WRITTEN", "Do not default to fixed role partitions; not a new adoption decision."),
    ),
    (1722, 2): (
        ("COST_AND_INFORMATION_LIMIT", 0, 22, "FALSIFICATION_CONDITION", "DESIGN_AS_WRITTEN", "Compilation and information loss may exceed the gain."),
        ("CYCLIC_KEY_SUMMARY_COUNT", 22, 34, "HISTORICAL_REPORT", "REPORTED_EXECUTION_UNVERIFIED", "Cyclic keys did not reduce the number of summaries."),
        ("PARTIAL_TABLE_CHANGED_QUERY", 35, 51, "HISTORICAL_REPORT", "REPORTED_EXECUTION_UNVERIFIED", "Zero answer rate is limited to the old partial table on changed queries."),
    ),
}
CITATIONS = {(72, 2): (53, 54), (90, 2): (2, 3, 4, 5, 8), (91, 2): (6, 9),
             (92, 2): (10, 11, 12), (93, 2): (13,), (94, 2): (14, 15, 16, 17),
             (95, 2): (18, 19), (96, 2): (7, 20)}


def validate_cell_grounding(line, column, raw, dimensions):
    at = (line, column)
    actual = tuple(int(n) for group in re.findall(r"\[([0-9]+(?:\s*,\s*[0-9]+)*)\]", raw)
                   for n in group.split(","))
    if line in (*range(68, 74), *range(90, 97)):
        check(actual == CITATIONS.get(at, ()) == tuple(dimensions["citation_numbers"]),
              "CITATION_CELL_MISMATCH")
    else:
        check(not dimensions["citation_numbers"], "CITATION_WRONG_CELL")
    found = []
    for part in dimensions["components"]:
        source = part["source"]
        start, stop = source["span"]
        check(source["line"] == line and source["column"] == column
              and 0 <= start < stop <= len(raw) and raw[start:stop].strip(),
              "COMPONENT_SOURCE")
        found.append((part["component_id"], start, stop, part["role"], part["evidence_state"], part["scope"]))
        check(part["evidence_id"] is None, "COMPONENT_EVIDENCE_PROMOTION")
        expected_exclusion = ["E-ROLE"] if part["component_id"] == "BIASED_FIXED_BANK_REPORT" else []
        check(part["excluded_evidence_ids"] == expected_exclusion, "COMPONENT_EVIDENCE_SCOPE")
    check(tuple(found) == COMPONENT_LOCATIONS.get(at, ()), "COMPONENT_ORDER_OR_SCOPE")


def cell_dimensions(header, line, column, column_role, state, raw):
    evidence = {
        "CITATION_ONLY": "CITATION_CONTEXT_ONLY",
        "DESIGN_NOT_EXECUTION": "DESIGN_AS_WRITTEN",
        "ANALYSIS_NOT_MEASUREMENT": "ANALYSIS_AS_WRITTEN",
        "UNCONFIRMED": "UNCONFIRMED",
        "SCOPED_REPORT": "REPORT_AS_WRITTEN",
        "SAVED_NOT_EXECUTION": "SAVED_SELECTOR_NOT_EXECUTION",
        "REGISTERED_REPROJECTION": "REGISTERED_REPROJECTION",
        "EXPLICIT_NO_MEASUREMENT": "EXPLICIT_NO_MEASUREMENT",
        "HISTORICAL_STATUS": "HISTORICAL_STATUS_NOT_REASSESSED",
        "PARENT_CONDITION": "CONTEXT_NOT_A_RESULT",
    }[state]
    role = {"C": "CONDITION_OR_CONTEXT", "M": "METRIC_OR_EFFECT",
            "F": "FORMULA", "N": "COUNT_OR_CONTROL", "X": "COMPOSITE_FIELD"}.get(
                column_role, "TABLE_FIELD")
    parts = []
    if header == 66 and column == 2:
        role = "COMPARISON_BACKGROUND"
        evidence = "CITATION_CONTEXT_ONLY" if line == 72 else "BACKGROUND_NOT_VERIFIED"
        state = "CITATION_ONLY" if line == 72 else "UNCONFIRMED"
    if header in {66, 88} and column == 3:
        role = "COMPARISON_ROLE" if header == 66 else "RESEARCH_DESIGN_OR_HYPOTHESIS"
        evidence = "DESIGN_AS_WRITTEN"
        state = "DESIGN_NOT_EXECUTION"
    if header == 1718 and column > 1:
        role = "FALSIFICATION_CONDITION" if column == 2 else "NEXT_POLICY"
        evidence = "DESIGN_AS_WRITTEN"
        state = "DESIGN_NOT_EXECUTION"
        for identifier, start, stop, role_name, state_name, scope in COMPONENT_LOCATIONS.get((line, column), ()):
            parts.append({"component_id": identifier, "source": {"line": line, "column": column, "span": [start, stop]},
                          "role": role_name, "evidence_state": state_name, "scope": scope, "evidence_id": None,
                          "excluded_evidence_ids": ["E-ROLE"] if identifier == "BIASED_FIXED_BANK_REPORT" else []})
        if parts:
            role, evidence, state = "MIXED", "SEE_COMPONENTS", "MIXED_SCOPE"
    dimensions = {"role": role, "evidence_state": evidence, "components": parts,
                  "citation_numbers": list(CITATIONS.get((line, column), ()))}
    validate_cell_grounding(line, column, raw, dimensions)
    return state, dimensions


LINE_ROLES = {
    "DESIGN_CONTRAST", "SCOPE_LIMIT", "LIMITED_REPORTED_ACCEPTANCE", "FIGURE_DESIGN",
    "STUDY_SETUP", "HISTORICAL_REPORT", "STUDY_DESIGN", "HISTORICAL_REPORTED_SETUP",
    "SEPARATE_AUDIT_DESIGN", "SEPARATE_AUDIT_REPORT", "A_COMPARATOR_DESIGN",
    "A_HISTORICAL_REPORT", "B_COMPARATOR_DESIGN", "B_HISTORICAL_REPORT", "STATISTICAL_PLAN",
    "PROVISIONAL_CRITERION",
}


def scoped_line_links(lines, heading, links):
    prior = max((n for n in range(1, heading+1)
                 if re.match(r"^#{1,2} ", lines[n-1])), default=1)
    end = next((n for n in range(prior+1, len(lines)+1)
                if re.match(r"^#{1,2} ", lines[n-1])), len(lines)+1)
    seen = set()
    for line, role in links:
        check(type(line) is int and prior < line < end and line not in seen and role in LINE_ROLES
              and lines[line-1].strip() and not lines[line-1].lstrip().startswith(("##", "```")),
              "LINE_REFERENCE_SCOPE")
        if line == heading:
            check(role == "FIGURE_DESIGN", "LINE_REFERENCE_SELF")
        seen.add(line)
    return [{"line": line, "role": role} for line, role in links]


class Residual:
    def __init__(self, audit, data):
        self.audit = audit
        check(data["source"] == [BASE, PAPER_BLOB, REGISTRY_BLOB], "RESIDUAL_VERSION")
        self.theory = index(data["theory"], "DUPLICATE_THEORY")
        self.lines = index(data["non"], "DUPLICATE_LINE")
        self.clauses = index(data["clauses"], "DUPLICATE_CLAUSE")
        self.tables = index(data["tables"], "DUPLICATE_TABLE")
        self.guards = index(data["guards"], "DUPLICATE_GUARD")
        self.line_roles = {}
        for n, links in data["line_roles"]:
            check(n in self.lines and n not in self.line_roles, "LINE_ROLE_LOCATION")
            self.line_roles[n] = scoped_line_links(audit.lines, n, links)
        self.theory_roles = {}
        for key, links in data["theory_roles"]:
            check(key in self.theory and key not in self.theory_roles and self.theory[key][2] == "ATOM"
                  and self.theory[key][3] is None, "THEORY_ROLE_LOCATION")
            check(all(type(line) is int and 0 < line <= len(audit.lines) and audit.lines[line-1].strip()
                      and role in {"PAPER_FORMULA", "ATTRIBUTION_NOT_ATTESTED", "SUFFICIENT_CONDITIONS",
                                   "CONDITIONAL_FORMULA", "THEORY_CONTEXT_NOT_IMPLEMENTATION",
                                   "CONDITIONAL_LOGICAL_STATEMENT"} for line, role in links), "THEORY_ROLE_CONTEXT")
            self.theory_roles[key] = [{"line": line, "role": role} for line, role in links]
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
            source_cell = split_cells(self.audit.lines[n-1])[c-1]
            state, dimensions = cell_dimensions(h, n, c, self.tables[h][0]["roles"][c-1], state, source_cell)
            residual = {"status": state, **dimensions, "reason": reason, "registered_evidence": evidence,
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
        return {"existing": old, "residual": residual, "scientific_acceptance": FAIL_CLOSED,
                "reference_roles": (self.theory_roles.get(key, []) if key else self.line_roles.get(n, []))
                    if c is None else []}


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
