"""One restart in the public correction stream, not a cost comparison."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from reproduction import gkr_comparison_preflight_dev as pre
from reproduction import gkr_correction_attempt_receipt_dev as attempts
from reproduction import gkr_correction_restart_dev as restart
from tests.test_gkr_correction_dev import expected_answer


def _worker(arm, phase, archive):
    return subprocess.run(
        [sys.executable, "-B", "-m", restart.__name__, arm, phase, str(archive)],
        cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=30, check=False)


def _receive(arm, phase, archive, trial_id):
    """Only this Popen endpoint's stdout and exit status are observed."""
    command = [sys.executable, "-B", "-m", restart.__name__, arm, phase, str(archive), trial_id]
    try:
        child = subprocess.Popen(command, cwd=Path(__file__).resolve().parents[1],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
    except OSError:
        return ("start_unconfirmed", None, None)
    with child:
        try:
            output, _ = child.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate()
            return ("incomplete", child.pid, None)
        if child.returncode != 0:
            return ("child_error", child.pid, None)
        try:
            return ("received", child.pid, json.loads(output))
        except ValueError:
            return ("incomplete", child.pid, None)


def _bound_receipt(endpoint, trial_id, phase, raw):
    status, pid, payload = endpoint
    if status != "received":
        raise ValueError(status)
    expected = dict(trial_id=trial_id, phase=phase, pid=pid,
                    archive_sha256=sha256(raw).hexdigest(), commit_ends=[3, 5])
    if (type(payload) is not dict or set(payload) != set(expected) | {"receipt"}
            or not attempts._same({k: payload[k] for k in expected}, expected)):
        raise ValueError("restart endpoint differs from trial handoff")
    return payload["receipt"]


class CorrectionRestart(unittest.TestCase):
    def check_segment(self, arm, receipt, plan):
        commands = tuple(cmd for _, cmd in plan)
        self.assertEqual(receipt["route"], arm)
        self.assertEqual(receipt["input_sha256"], attempts._digest([attempts._SCHEMA, commands]))
        self.assertEqual(receipt["fault_sha256"], pre._NO_FAULT)
        labels = {(g, p, v, k): label for g, p, v, k, label in pre.fixture.CASES}
        work = attempts._expected_work(arm, commands)
        rows = receipt["committed"]
        for i, (row, trial, step, policy) in enumerate(zip(
                rows, receipt["attempts"], plan, work, strict=True)):
            generation, (kind, args) = step
            detail = row["detail"]
            self.assertTrue(attempts._same(
                (row["operation"], row["kind"], row["generation"], row["attempt"]),
                (i, kind, generation, 1)))
            attempts._require_work(detail, policy)
            if kind == "read":
                # Hand-authored truth, not the route's evaluator or a saved answer.
                truth = expected_answer(labels[(generation, *args)], args[1])
                self.assertTrue(attempts._same(detail["answer"], json.loads(json.dumps(truth))))
                calls = int(policy["path"] != "hit")
            else:
                calls = len(policy["refreshed"])
            self.assertTrue(attempts._same(trial, dict(
                operation=i, kind=kind, attempt=1, outcome="committed",
                generation_before=generation - int(kind == "publish"),
                observe_started=calls, observe_returned=calls)))
        return [row["detail"] for row in rows]

    def test_correction_survives_restart_and_the_rest_of_the_same_trial(self):
        plan = tuple(pre._fixed_plan())
        recovery = tuple(plan[i] for i in (0, 4, 8, 5))  # rebuild twice, old/current A
        expected = attempts._encode(pre.fixture.BATCHES[:2])
        for arm in pre.routes.ROUTES:
            with self.subTest(arm=arm), TemporaryDirectory() as root:
                path = Path(root) / "committed.json"
                trial_id = uuid4().hex
                stop = _receive(arm, "stop", path, trial_id)
                first = self.check_segment(arm, _bound_receipt(stop, trial_id, "stop", expected),
                                           plan[:9])
                self.assertEqual(list(Path(root).iterdir()), [path])
                self.assertEqual(path.read_bytes(), expected)
                resume = _receive(arm, "resume", path, trial_id)
                second = self.check_segment(arm, _bound_receipt(resume, trial_id, "resume", expected),
                                            recovery + plan[9:])
                self.assertEqual(path.read_bytes(), expected)
                self.assertEqual((len(first), len(second[:4]), len(second[4:])), (9, 4, 16))
                self.assertEqual([x["answer"]["value"] for x in second[2:4]], [25, 26])
                self.assertEqual(second[2]["path"], "history")
                self.assertEqual(second[3]["path"], {
                    "direct": "direct", "full": "hit", "limited": "hit", "lazy": "miss",
                }[arm])
                if arm == "lazy":
                    # C is unchanged. A retained warm C would make both reads hits.
                    self.assertEqual((first[7]["path"], second[7]["path"]), ("hit", "miss"))

    def test_endpoint_correlation_rejects_identical_receipt_from_another_trial(self):
        with TemporaryDirectory() as root:
            raw = attempts._encode(pre.fixture.BATCHES[:2])
            paths = (Path(root) / "a", Path(root) / "b")
            a, b = uuid4().hex, uuid4().hex
            for trial, path in zip((a, b), paths, strict=True):
                _bound_receipt(_receive("lazy", "stop", path, trial), trial, "stop", raw)
                self.assertEqual(path.read_bytes(), raw)
            endpoint_a = _receive("lazy", "resume", paths[0], a)
            endpoint_b = _receive("lazy", "resume", paths[1], b)
            receipt_a = _bound_receipt(endpoint_a, a, "resume", raw)
            self.assertEqual(receipt_a, _bound_receipt(endpoint_b, b, "resume", raw))
            # Both complete in their own trial. The same semantic receipt cannot
            # be joined by merely selecting the other child's untouched payload.
            with self.assertRaisesRegex(ValueError, "trial handoff"):
                _bound_receipt(endpoint_b, a, "resume", raw)
            # Keep the real endpoint and all of its metadata unchanged.
            with self.assertRaisesRegex(ValueError, "trial handoff"):
                _bound_receipt(endpoint_a, a, "resume", raw + b"\n")
            status, pid, payload = endpoint_a
            # Hold stdout's archive digest and answers fixed, substitute the
            # cut or endpoint identifier at the parent's acceptance boundary.
            for override in (dict(commit_ends=[2, 5]), dict(pid=0), dict(phase="stop")):
                with self.subTest(override=override):
                    with self.assertRaisesRegex(ValueError, "trial handoff"):
                        _bound_receipt((status, pid, payload | override), a, "resume", raw)

    def test_parent_distinguishes_child_error_from_unconfirmed_start(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "missing"
            raw = attempts._encode(pre.fixture.BATCHES[:2])
            trial_id = uuid4().hex
            failed = _receive("lazy", "resume", path, trial_id)
            self.assertGreater(failed[1], 0)
            self.assertIsNone(failed[2])
            with self.assertRaisesRegex(ValueError, "child_error"):
                _bound_receipt(failed, trial_id, "resume", raw)
            with patch.object(sys, "executable", str(path)):
                unconfirmed = _receive("lazy", "resume", path, trial_id)
            self.assertEqual(unconfirmed, ("start_unconfirmed", None, None))
            with self.assertRaisesRegex(ValueError, "start_unconfirmed"):
                _bound_receipt(unconfirmed, trial_id, "resume", raw)

    def test_resume_rejects_regrouped_or_augmented_source_and_hidden_cells(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "committed.json"
            first, second = pre.fixture.BATCHES[:2]
            for changed in ((first, second[:1], second[1:]), (first, second, {"cells": {}})):
                path.write_bytes(attempts._encode(changed))
                failure = _worker("lazy", "resume", path)
                self.assertNotEqual(failure.returncode, 0)
                self.assertIn("retained batches differ", failure.stderr)
                self.assertEqual(failure.stdout, "")

            path.write_bytes(attempts._encode((first, second)))
            with patch.object(restart.restore, "_batches", return_value=(first, second)):
                with self.assertRaisesRegex(ValueError, "must come from the archive"):
                    restart.segment("lazy", "resume", path)

            commit = pre.routes._Replay._commit

            def retain_c(replay, *args):
                commit(replay, *args)
                if replay.state[0] == 2:
                    replay.state[2]["C"] = expected_answer("control", 2)

            with patch.object(pre.routes._Replay, "_commit", retain_c):
                with self.assertRaisesRegex(ValueError, "fixed route cache"):
                    restart.segment("lazy", "resume", path)
