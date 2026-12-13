from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from reproduction.platform_replay import compare, main, verify


class PlatformReplay(unittest.TestCase):
    def test_cli_requires_nonblank_targets_before_any_work(self):
        with patch("reproduction.platform_replay.run") as run, patch("reproduction.platform_replay.verify") as verify:
            for argv in ([], ["--verify"], ["--verify", ""], ["--verify", "good", "  "], ["a", "b"]):
                with self.subTest(argv=argv), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                    main(argv)
                self.assertEqual(error.exception.code, 2)
            run.assert_not_called()
            verify.assert_not_called()

    def test_cli_preserves_replay_and_multiple_verifications(self):
        with patch("reproduction.platform_replay.run") as run:
            main(["new replay"])
            run.assert_called_once_with(Path("new replay"))
        saved = {"system": "test", "blas": "test"}
        with patch("reproduction.platform_replay.verify", return_value=saved) as verify:
            with redirect_stdout(StringIO()) as output:
                main(["--verify", "first", "second"])
            self.assertEqual([args.args[0] for args in verify.call_args_list], [Path("first"), Path("second")])
            self.assertEqual(len(output.getvalue().splitlines()), 2)

    def test_saved_archives(self):
        root = Path(__file__).resolve().parents[1] / "results"
        folders = sorted(root.glob("platform-*"))
        self.assertGreaterEqual(len(folders), 2)
        trees = {folder.name: verify(folder, root)["tree"] for folder in folders}
        # The original Windows/Linux pair was produced from one source tree.
        self.assertEqual(trees["platform-win"], trees["platform-linux"])

    def test_drift_rejected(self):
        path = Path(__file__).resolve().parents[1] / "results/platform-linux/role-minimum.json"
        original = json.loads(path.read_bytes())
        for field in ("data", "weights", "correct", "banks"):
            replica = deepcopy(original)
            row = replica[0]["rows"][0]
            if field == "data":
                replica[0]["data"]["held"] = "changed"
            elif field == "weights":
                row["weights"][0][0] += 1e-6
            elif field == "correct":
                row["correct"]["iid"] -= 1
            else:
                replica[0]["setup"]["independent"]["banks"][0] ^= 1
            with self.assertRaises(ValueError):
                compare(original, replica, True)
