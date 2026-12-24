"""Local, label-blind compiler bridge and strict aggregate scorer.

Development fixture only in CI. Never pass a private evaluation corpus to
public CI or print per-case records from an independent run.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess

VERSION = "semantic-atom-eval-v1"
ROOT = Path(__file__).resolve().parents[1]
SHA = re.compile(r"[0-9a-f]{64}")
GIT = re.compile(r"[0-9a-f]{40}")
ATOM = re.compile(r"(ancestor|likes|parent|prami)\([a-z][a-z0-9_]*,[a-z][a-z0-9_]*\)")
CONTEXTS = {"symmetric", "asymmetric", "missing"}
ERRORS = {"InputLimit", "Syntax", "UnsupportedPredicate", "MissingSignature",
          "UnknownConstant", "TypeMismatch"}
STATUSES = {"VERIFIED", "NONDERIVED", "UNKNOWN"}
MAX_CASES = 10000
MAX_FILE = 64 * 1024 * 1024


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def strict_object(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, "duplicate JSON key")
        obj[k] = v
    return obj


def read_json(path):
    require(path.stat().st_size <= MAX_FILE, "file too large")
    raw = path.read_bytes()
    require(len(raw) <= MAX_FILE, "file too large")
    return json.loads(raw, object_pairs_hook=strict_object,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite JSON"))), raw


def nonempty(value):
    return type(value) is str and bool(value.strip())


def load_cases(path):
    rows, raw = read_json(path)
    require(type(rows) is list and 0 < len(rows) <= MAX_CASES, "case count")
    ids, keys, groups = set(), set(), set()
    for row in rows:
        require(type(row) is dict and set(row) == {
            "id", "group", "context", "format", "source", "expected_atom", "expected_status"
        }, "case fields")
        require(nonempty(row["id"]) and nonempty(row["group"]), "case identity")
        require(row["id"] not in ids, "duplicate ID")
        ids.add(row["id"])
        groups.add(row["group"])
        require(type(row["context"]) is str and row["context"] in CONTEXTS, "context")
        require(row["format"] in ("S", "C"), "format")
        require(type(row["source"]) is str and len(row["source"].encode("utf-8")) <= 4096,
                "source bound")
        key = (row["context"], row["format"], row["source"])
        require(key not in keys, "duplicate input")
        keys.add(key)
        atom, status = row["expected_atom"], row["expected_status"]
        if atom is None:
            require(status == "REJECT", "reject label")
        else:
            require(type(atom) is str and ATOM.fullmatch(atom) is not None, "atom label")
            require(status in ("VERIFIED", "NONDERIVED"), "adequate-budget status label")
    return rows, sha(raw), keys, groups


def check_disjoint(keys, groups, dev_keys, dev_groups):
    require(not (keys & dev_keys or groups & dev_groups), "development overlap")


def check_manifest(manifest, cases_hash, dev_hash, independent, head, tree):
    fields = {"protocol", "split", "cases_sha256", "development_sha256", "head", "tree",
              "annotator", "rights", "freeze_record"}
    require(type(manifest) is dict and set(manifest) == fields, "manifest fields")
    require(manifest["protocol"] == VERSION, "protocol")
    require(manifest["split"] == ("independent" if independent else "development"), "split")
    for key, actual in (("cases_sha256", cases_hash), ("development_sha256", dev_hash)):
        require(type(manifest[key]) is str and SHA.fullmatch(manifest[key]) and
                manifest[key] == actual, "corpus hash")
    for key, actual in (("head", head), ("tree", tree)):
        require(type(manifest[key]) is str and GIT.fullmatch(manifest[key]) and
                manifest[key] == actual, "source identity")
    for key in ("annotator", "rights", "freeze_record"):
        require(nonempty(manifest[key]), "missing declaration")
    # These are declarations, not proof of role separation or authorization.


def parse_result(line):
    fields = line.split("\t")
    if len(fields) == 2 and fields[0] == "REJECT" and fields[1] in ERRORS:
        return None, "REJECT"
    require(len(fields) == 3 and fields[0] == "ACCEPT" and ATOM.fullmatch(fields[1])
            and fields[2] in STATUSES, "malformed bridge output")
    return fields[1], fields[2]


def rate(k, n):
    if n == 0:
        return {"numerator": k, "denominator": n, "rate": None, "wilson95": None}
    p, z = k / n, 1.959963984540054
    d = 1 + z*z/n
    mid = (p + z*z/(2*n))/d
    half = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n))/d
    return {"numerator": k, "denominator": n, "rate": p,
            "wilson95": [max(0., mid-half), min(1., mid+half)]}


def score(rows, actual):
    require(len(rows) == len(actual), "output count mismatch")
    n = len(rows)
    accepted = exact_ir = supported = unsupported = incorrect = correct = answered = wrong_answer = 0
    verified_correct = rejected = unknown = false_accept = false_reject = 0
    for row, (atom, status) in zip(rows, actual):
        expected = row["expected_atom"]
        supported += expected is not None
        unsupported += expected is None
        accepted += atom is not None
        rejected += status == "REJECT"
        unknown += status == "UNKNOWN"
        answered += status in ("VERIFIED", "NONDERIVED")
        exact_ir += expected is not None and atom == expected
        incorrect += atom is not None and atom != expected
        false_accept += expected is None and atom is not None
        false_reject += expected is not None and atom is None
        ok = atom == expected and status == row["expected_status"]
        correct += ok
        verified_correct += ok and status == "VERIFIED"
        wrong_answer += not ok and status in ("VERIFIED", "NONDERIVED")
    return {
        "n": n, "supported": supported, "unsupported": unsupported,
        "false_accept": false_accept, "false_reject": false_reject, "unknown": unknown,
        "compile_coverage": rate(accepted, n),
        "answer_coverage": rate(answered, n),
        "exact_ir": rate(exact_ir, supported),
        "incorrect_acceptance_all": rate(incorrect, n),
        "incorrect_acceptance_accepted": rate(incorrect, accepted),
        "unsupported_acceptance": rate(false_accept, unsupported),
        "abstention": rate(rejected + unknown, n),
        "selective_risk": rate(wrong_answer, answered),
        "correct_outcome_all": rate(correct, n),
        "verified_correct_all": rate(verified_correct, n),
        "finite_contract_pass": supported > 0 and unsupported > 0 and correct == n,
    }


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def run_bridge(rows):
    payload = "".join(
        f'{r["context"]} {r["format"]} {r["source"].encode().hex() or "-"}\n'
        for r in rows)
    result = subprocess.run(
        ["cargo", "+1.85.1", "run", "--locked", "--offline", "--quiet",
         "--manifest-path", str(ROOT / "rust/semantic-kernel/Cargo.toml"),
         "--example", "compiler_eval"], cwd=ROOT, input=payload, text=True,
        capture_output=True, timeout=120)
    # Do not expose stderr/input strings in a public summary.
    require(result.returncode == 0, "bridge failed")
    return [parse_result(line) for line in result.stdout.splitlines()]


def self_test():
    base = [{"expected_atom": "prami(a,b)", "expected_status": "VERIFIED"},
            {"expected_atom": None, "expected_status": "REJECT"},
            {"expected_atom": "prami(b,a)", "expected_status": "NONDERIVED"}]
    good = [("prami(a,b)", "VERIFIED"), (None, "REJECT"), ("prami(b,a)", "NONDERIVED")]
    assert score(base, good)["finite_contract_pass"]
    bad = [("prami(b,a)", "VERIFIED"), ("prami(a,b)", "NONDERIVED"), (None, "REJECT")]
    s = score(base, bad)
    assert not s["finite_contract_pass"] and s["false_accept"] == s["false_reject"] == 1
    assert s["incorrect_acceptance_accepted"]["rate"] == 1
    assert s["selective_risk"]["rate"] == 1
    assert s["correct_outcome_all"]["numerator"] == 0
    assert rate(0, 0)["rate"] is None
    assert not score(base[:1], good[:1])["finite_contract_pass"]
    for line in ["REJECT", "ACCEPT\tprami(a,b)\tFALSE", "REJECT\tOther"]:
        try:
            parse_result(line)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid bridge record accepted")


def self_test_input_guards():
    from tempfile import TemporaryDirectory

    def rejects(fn, reason):
        try:
            fn()
        except ValueError as error:
            assert reason in str(error)
        else:
            raise AssertionError("invalid input accepted: " + reason)

    row = {"id": "one", "group": "group-one", "context": "symmetric", "format": "S",
           "source": "prami(a,b)", "expected_atom": "prami(a,b)",
           "expected_status": "VERIFIED"}
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "cases.json"

        def write(rows):
            path.write_text(json.dumps(rows), encoding="utf-8")

        write([row])
        rows, digest, keys, groups = load_cases(path)
        assert rows == [row] and digest == sha(path.read_bytes())
        check_disjoint(keys, groups, set(), set())
        rejects(lambda: check_disjoint(keys, groups, keys, set()), "development overlap")
        rejects(lambda: check_disjoint(keys, groups, set(), groups), "development overlap")
        manifest = {
            "protocol": VERSION, "split": "independent", "cases_sha256": digest,
            "development_sha256": "b" * 64, "head": "c" * 40, "tree": "d" * 40,
            "annotator": "synthetic test", "rights": "synthetic test",
            "freeze_record": "synthetic test",
        }

        def validate(m):
            check_manifest(m, digest, "b" * 64, True, "c" * 40, "d" * 40)

        validate(manifest)
        for key, value, reason in [
            ("protocol", "wrong", "protocol"), ("split", "development", "split"),
            ("cases_sha256", "0" * 64, "corpus hash"),
            ("development_sha256", "0" * 64, "corpus hash"),
            ("head", "0" * 40, "source identity"), ("tree", "0" * 40, "source identity"),
            ("annotator", "", "missing declaration"), ("rights", None, "missing declaration"),
            ("freeze_record", " ", "missing declaration"),
        ]:
            rejects(lambda: validate({**manifest, key: value}), reason)
        rejects(lambda: validate({k: v for k, v in manifest.items() if k != "tree"}),
                "manifest fields")
        for rows, reason in [
            ([], "case count"), ([row, row], "duplicate ID"),
            ([row, {**row, "id": "two"}], "duplicate input"),
            ([{**row, "expected_status": "UNKNOWN"}], "adequate-budget status label"),
            ([{**row, "expected_atom": None}], "reject label"),
            ([{**row, "context": "invalid"}], "context"),
            ([{**row, "source": "x" * 4097}], "source bound"),
            ([{**row, "expected_atom": "bad(a,b)"}], "atom label"),
        ]:
            write(rows)
            rejects(lambda: load_cases(path), reason)
        path.write_text('{"id":"one","id":"two"}', encoding="utf-8")
        rejects(lambda: read_json(path), "duplicate JSON key")
        path.write_text('[NaN]', encoding="utf-8")
        rejects(lambda: read_json(path), "nonfinite JSON")
        rejects(lambda: score([row], []), "output count mismatch")
        result = score([row], [("prami(a,b)", "UNKNOWN")])
        assert result["unknown"] == 1 and result["abstention"]["rate"] == 1
        assert result["correct_outcome_all"]["rate"] == 0
    print("PASS compiler evaluation guards: 23 rejection checks and UNKNOWN accounting")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    require(__debug__, "compiler evaluation requires assertions; disable Python optimization")
    self_test()
    self_test_input_guards()
    dev, dev_hash, dev_keys, dev_groups = load_cases(ROOT / "reproduction/fixtures/compiler_eval_dev.json")
    head, tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}")
    independent = args.cases is not None or args.manifest is not None
    if independent:
        require(args.cases is not None and args.manifest is not None, "both files required")
        require(not git("status", "--porcelain", "--untracked-files=no"), "tracked changes")
        # Require reviewer files outside checkout; no public CI held-out execution.
        for path in (args.cases, args.manifest):
            require(not path.resolve().is_relative_to(ROOT), "independent file inside repository")
        import os
        require(os.environ.get("CI", "").lower() not in ("true", "1") and
                not os.environ.get("GITHUB_ACTIONS"), "independent mode not allowed in CI")
        rows, digest, keys, groups = load_cases(args.cases)
        check_disjoint(keys, groups, dev_keys, dev_groups)
        manifest, raw_manifest = read_json(args.manifest)
        check_manifest(manifest, digest, dev_hash, True, head, tree)
        manifest_hash = sha(raw_manifest)
    else:
        rows, digest, manifest_hash = dev, dev_hash, None
    result = score(rows, run_bridge(rows))
    print(json.dumps({"protocol": VERSION, "split": "independent" if independent else "development",
                      "head": head, "tree": tree, "cases_sha256": digest,
                      "development_sha256": dev_hash, "manifest_sha256": manifest_hash,
                      "metrics": result}, sort_keys=True))
    if not independent:
        require(result["finite_contract_pass"], "development regression failure")
        print(f"PASS compiler evaluation development: {len(rows)} cases; not held-out")
    elif not result["finite_contract_pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
