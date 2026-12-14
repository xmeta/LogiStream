"""The first process's derived state cannot supply the restored answers."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from reproduction import gkr_cold_rebuild_dev as cold, gkr_correction_routes_dev as routes


ROOT = Path(__file__).resolve().parents[1]


def _worker(arm, archive, mode):
    return subprocess.run(
        [sys.executable, "-B", "-m", "reproduction.gkr_process_restore_dev",
         arm, str(archive), mode, *cold.CURRENT_IDS],
        cwd=ROOT, capture_output=True, check=False, text=True, timeout=30,
    )


class ProcessRestore(unittest.TestCase):
    def test_four_routes_restore_from_retained_bytes_after_warm_process_exits(self):
        for arm in routes.ROUTES:
            with self.subTest(arm=arm), TemporaryDirectory() as root:
                archive = Path(root) / "source.ndjson"
                original = b"\n".join(cold.RAW) + b"\n"
                archive.write_bytes(original)
                warm = _worker(arm, archive, "warm")
                self.assertEqual(warm.returncode, 0, warm.stderr)
                self.assertEqual(json.loads(warm.stdout)["cells"],
                                 {"direct": [], "full": list("ABC"),
                                  "limited": list("ABC"), "lazy": ["A"]}[arm])
                self.assertEqual(list(Path(root).iterdir()), [archive])
                self.assertEqual(archive.read_bytes(), original)

                baseline = _worker(arm, archive, "restore")
                self.assertEqual(baseline.returncode, 0, baseline.stderr)
                self.assertEqual(json.loads(baseline.stdout)["current"]["sources"],
                                 ["spec", "audit", "corrected"])

                # A correction with the same ID and answer value but different
                # source text detects a retained receipt or use of baked-in RAW.
                revised = original.replace(b'"corrected"', b'"retained copy"')
                self.assertNotEqual(revised, original)
                archive.write_bytes(revised)
                completed = _worker(arm, archive, "restore")
                self.assertEqual(completed.returncode, 0, completed.stderr)
                restored = json.loads(completed.stdout)
                old, now = restored["old"], restored["current"]
                self.assertEqual((old["status"], old["value"], old["deps"], old["sources"]),
                                 ("VALUE", 26, ["r", "f0"], ["spec", "original"]))
                self.assertEqual((now["status"], now["value"], now["deps"], now["sources"]),
                                 ("VALUE", 25, ["r", "u", "f1"],
                                  ["spec", "audit", "retained copy"]))
                unchanged = json.loads(baseline.stdout)
                self.assertEqual(unchanged["old"], old)
                self.assertEqual(dict(unchanged["current"], sources=now["sources"]), now)
                self.assertEqual(restored["reread"], now)
                self.assertEqual([path for _, path in restored["reads"]],
                                 {"direct": ["history", "direct", "direct"],
                                  "full": ["history", "hit", "hit"],
                                  "limited": ["history", "hit", "hit"],
                                  "lazy": ["history", "miss", "hit"]}[arm])
                self.assertEqual(archive.read_bytes(), revised)

                archive.write_bytes(b"\n".join(cold.RAW[:-1]) + b"\n")
                missing = _worker(arm, archive, "restore")
                self.assertNotEqual(missing.returncode, 0)
                self.assertIn("archive rows do not match expected ordered ids", missing.stderr)
                self.assertEqual(missing.stdout, "")
