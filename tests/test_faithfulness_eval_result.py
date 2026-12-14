"""Check #77's committed archive identity, never replay the evaluation in CI."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]

# Registered inputs at 75aa95693c04c05ed5e9e0559dfdcd17036ea4eb.
# Archive as submitted in dcdf2c94c0da5766e3e9e1898619a0e3bd7552d2.
# Use fixed Git blob IDs so shallow checkouts need no historical objects.
BLOBS = {
    "docs/faithfulness-eval-protocol.md": "5637c2047dd3be62200c57ef67a3f8b5825a3887",
    "reproduction/faithfulness_panel.py": "9c60ffeef50d92f6bc95b5fd400a945886c16a22",
    "reproduction/faithfulness_eval.py": "a8cf79440f6c1881fe954c4af38e26ad870ace0c",
    "results/faithfulness-eval-v1.json": "4ff9159552437cc3581c61159b97849b82bf48ba",
}


class FaithfulnessEvalResult(unittest.TestCase):
    def test_archive(self):
        metadata = subprocess.check_output(
            ["git", "ls-tree", "-z", "HEAD", "--", *BLOBS], cwd=ROOT
        )
        self.assertCountEqual(
            metadata.split(b"\0"),
            [f"100644 blob {oid}\t{path}".encode("ascii") for path, oid in BLOBS.items()]
            + [b""],
        )
