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
        folders = sorted(p.parent for p in root.glob("platform-*/**/manifest.json"))
        manifests = {folder.relative_to(root).as_posix(): verify(folder, root) for folder in folders}
        # The original Windows/Linux pair was produced from one source tree.
        self.assertEqual(manifests["platform-win"]["tree"], manifests["platform-linux"]["tree"])
        # The archived matrix run keeps all 18 OS x CPU x Python combinations from one tree.
        matrix = {k: m for k, m in manifests.items() if k.startswith("platform-matrix/")}
        self.assertEqual(len(matrix), 18)
        self.assertEqual(len({m["tree"] for m in matrix.values()}), 1)
        self.assertEqual({(m["machine"].lower() in ("arm64", "aarch64")) for m in matrix.values()}, {True, False})

    def test_matrix_result_classes(self):
        root = Path(__file__).resolve().parents[1] / "results"

        def signature(folder, archived=False):
            out = []
            for name in ("role-controls", "role-minimum"):
                runs = json.loads((folder / f"{name}.json").read_bytes())
                runs = runs["runs"] if archived else runs
                out.append([(run["routes"], [row["weights"] for row in run["rows"]]) for run in runs])
            return json.dumps(out)

        matrix = {p.name: signature(p) for p in sorted((root / "platform-matrix").iterdir())}
        self.assertEqual(len(set(matrix.values())), 7)  # docs/platform-replay.md
        self.assertEqual(matrix["ubuntu-24.04-py3.13.5"], signature(root / "platform-linux"))
        self.assertEqual(matrix["windows-2025-py3.14"], signature(root / "platform-win"))
        self.assertEqual(matrix["windows-2025-py3.14"], signature(root, archived=True))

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
