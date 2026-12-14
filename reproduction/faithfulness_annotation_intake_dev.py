"""Standalone #77 development intake check; the CLI uses synthetic rows only."""

import argparse
import json

EXPECTED_IDS = ("public-fixture-1", "public-fixture-2", "public-fixture-3")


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
