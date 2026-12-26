"""Archive diagnostics with synthetic fixtures; no saved results are read."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from reproduction import audit_package as package


def run_synthetic(failure=None):
    names = ("integration-first.json", "integration.json", "integration-reviewed.json")
    folder = Path("synthetic-audit")
    files = {"role.jsonl": b'{"seed": 11, "lm": false, "weights": "fixture"}\n'}
    for name in names:
        row = dict(seed=11, tip="synthetic", identity="fixture", expected="VERIFIED",
                   status="VERIFIED", checked=True)
        record = dict(weights={"role": "fixture"}, rows=[row], replay=[
            {"error": 1}] * (45 if name == names[0] else 0))
        if (name, failure) == (names[0], "historical failure changed"):
            record["replay"] = []
        elif (name, failure) == (names[1], "model mismatch"):
            record["weights"]["role"] = "different"
        elif (name, failure) == (names[2], "invalid answer"):
            row["status"] = "UNKNOWN"
        files[name] = json.dumps(record).encode()
    pins = {name: hashlib.sha256(files[name]).hexdigest() for name in names}

    def read(path):
        return files[path.relative_to(folder).as_posix()]

    with patch.object(package, "RUNS", pins), patch.object(Path, "read_bytes", autospec=True,
            side_effect=read), patch.multiple(package, check=lambda _: None,
            scenario=lambda _: ((), ""), reconstruct=lambda _: (SimpleNamespace(identity="fixture"), "synthetic"),
            reachable=lambda *_: True, parse=lambda *_: None, summary=lambda *_: None):
        package.audit(folder)


class PackageDiagnosticsTests(unittest.TestCase):
    def test_synthetic_failures_name_the_archive(self):
        cases = (("integration-first.json", "historical failure changed"),
                 ("integration.json", "model mismatch"),
                 ("integration-reviewed.json", "invalid answer"))
        for name, reason in cases:
            with self.subTest(name=name), redirect_stdout(StringIO()):
                with self.assertRaises(ValueError) as caught:
                    run_synthetic(reason)
                self.assertEqual(str(caught.exception), f"{name}: {reason}")
