"""The first process's derived state cannot supply the restored answers."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reproduction import gkr_cold_rebuild_dev as cold, gkr_correction_routes_dev as routes
from reproduction import gkr_process_restore_dev as restore_dev


ROOT = Path(__file__).resolve().parents[1]


def _worker(arm, archive, mode, *options):
    return subprocess.run(
        [sys.executable, "-B", "-m", "reproduction.gkr_process_restore_dev",
         arm, str(archive), mode, *options, *cold.CURRENT_IDS],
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

    def test_same_raw_bytes_do_not_determine_same_day_commit_boundaries(self):
        raw = b"\n".join(cold.RAW) + b"\n"
        digest = sha256(raw).hexdigest()
        for arm in routes.ROUTES:
            with self.subTest(arm=arm), TemporaryDirectory() as root:
                archive = Path(root) / "source.ndjson"
                archive.write_bytes(raw)

                def restore(ends, selected):
                    proc = _worker(arm, archive, "restore-cut", digest, ends, str(selected))
                    self.assertEqual(proc.returncode, 0, proc.stderr)
                    result = json.loads(proc.stdout)
                    self.assertEqual(result["raw_sha256"], digest)
                    self.assertEqual(result["commit_ends"], list(map(int, ends.split(","))))
                    self.assertEqual(result["restored_ids"], list(cold.CURRENT_IDS[:selected]))
                    self.assertEqual(result["current"], result["reread"])
                    return result

                # The same-day withdrawal and replacement may be atomic or split.
                atomic, split = restore("2,4", 4), restore("2,3,4", 4)
                self.assertEqual((atomic["generation"], split["generation"]), (2, 3))
                self.assertEqual(atomic["current"], split["current"])
                self.assertEqual(atomic["current"]["value"], 25)
                middle = restore("2,3,4", 3)
                self.assertEqual(middle["generation"], 2)
                self.assertEqual(middle["old"]["value"], 26)
                now = middle["current"]
                self.assertEqual((now["status"], now["value"], now["deps"], now["sources"]),
                                 ("UNKNOWN", None, ["r", "u"], ["spec", "audit"]))

                # An uncommitted prefix and an altered same-ID archive must not answer.
                rejected = _worker(arm, archive, "restore-cut", digest, "2,4", "3")
                self.assertNotEqual(rejected.returncode, 0)
                self.assertIn("expected a committed archive cut", rejected.stderr)
                self.assertEqual(rejected.stdout, "")
                archive.write_bytes(raw.replace(b'"corrected"', b'"other source"'))
                altered = _worker(arm, archive, "restore-cut", digest, "2,3,4", "4")
                self.assertNotEqual(altered.returncode, 0)
                self.assertIn("archive bytes differ", altered.stderr)
                self.assertEqual(altered.stdout, "")

    def test_reject_invalid_or_substituted_boundaries(self):
        raw = b"\n".join(cold.RAW) + b"\n"
        digest = sha256(raw).hexdigest()
        with TemporaryDirectory() as root:
            archive = Path(root) / "source.ndjson"
            archive.write_bytes(raw)

            for ends in ((2, 2, 4), (2, 3), (2, 4, 3, 4), (True, 2, 4), (2, 4.0), (3, 4)):
                with self.subTest(ends=ends), self.assertRaises(ValueError):
                    restore_dev.replay_archive("direct", archive, cold.CURRENT_IDS,
                                               cut=(digest, ends, ends[-1]))
            with self.assertRaises(ValueError):
                restore_dev.main("direct", archive, "restore-cut", digest, "2,3,4", 3.5,
                                 *cold.CURRENT_IDS)
            # Same bytes, ID order, commit count and final answer; wrong first cut.
            rows = tuple(map(cold._decode, cold.RAW))
            substituted = (rows[:1], rows[1:2], rows[2:])
            with patch.object(restore_dev, "_batches", return_value=substituted):
                with self.assertRaisesRegex(RuntimeError, "restored commit boundaries"):
                    restore_dev.replay_archive("direct", archive, cold.CURRENT_IDS,
                                               cut=(digest, (2, 3, 4), 4))
