"""Standalone #77 development intake check; the CLI uses synthetic rows only."""

import argparse
import json

EXPECTED_IDS = ("public-fixture-1", "public-fixture-2", "public-fixture-3")
SYNTHETIC_SLOTS = ("synthetic-annotation-a", "synthetic-annotation-b")


def shape_error(expected_ids, rows):
    """Return None for a complete submission; otherwise a reason code only."""
    if (
        type(expected_ids) not in (list, tuple)
        or not expected_ids
        or any(type(key) is not str or not key for key in expected_ids)
    ):
        return "invalid-expected-ids"
    expected = set(expected_ids)
    if len(expected) != len(expected_ids):
        return "duplicate-expected-id"
    if type(rows) is not list:
        return "invalid-rows"
    seen = set()
    for row in rows:
        if type(row) is not dict or type(row.get("id")) is not str or not row["id"]:
            return "invalid-row-id"
        key = row["id"]
        if key not in expected:
            return "unexpected-id"
        if key in seen:
            return "duplicate-id"
        if "readings" not in row:
            return "missing-readings"
        if set(row) != {"id", "readings"}:
            return "unexpected-row-field"
        if type(row["readings"]) is not list:
            return "invalid-readings"
        seen.add(key)
    if seen != expected:
        return "missing-id"
    return None


def pair_shape_error(submissions):
    """Check two fixed synthetic slots; slot labels do not identify people."""
    if type(submissions) is not list:
        return "invalid-submissions"
    seen = set()
    for entry in submissions:
        if type(entry) is not dict or set(entry) != {"slot", "rows"}:
            return "invalid-submission"
        slot = entry["slot"]
        if type(slot) is not str or slot not in SYNTHETIC_SLOTS:
            return "unexpected-slot"
        if slot in seen:
            return "duplicate-slot"
        error = shape_error(EXPECTED_IDS, entry["rows"])
        if error is not None:
            return error
        seen.add(slot)
    if seen != set(SYNTHETIC_SLOTS):
        return "missing-slot"
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check intake shape on built-in synthetic examples only."
    )
    parser.parse_args(argv)
    a, b, c = ({"id": key, "readings": []} for key in EXPECTED_IDS)
    cases = (
        ("complete", [a, b, c], None),
        ("missing_id", [a, b], "missing-id"),
        ("duplicate_replacement", [a, b, b], "duplicate-id"),
        ("missing_readings", [a, b, {"id": EXPECTED_IDS[2]}], "missing-readings"),
    )
    observed = {name: shape_error(EXPECTED_IDS, rows) for name, rows, _ in cases}
    passed = all(observed[name] == expected for name, _, expected in cases)
    print(json.dumps({"synthetic_only": True, "checks": observed, "passed": passed},
                     sort_keys=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
