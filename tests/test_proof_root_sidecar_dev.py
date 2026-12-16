"""Reopen one shared sidecar against both representations of a fixed workset."""
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, retract
from reproduction import proof_root_layouts_dev as frames
from reproduction import proof_root_manifest_dev as manifest
from reproduction import proof_root_sidecar_dev as sidecar
from tests.test_proof_root_manifest_dev import A, B1, BOTH, C1, GOAL, PREFIX, RULES


def _bytes(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":")).encode("ascii")


class ProofSidecar(unittest.TestCase):
    def test_shared_sidecar_is_rederived_from_reopened_frames_and_ledger(self):
        with TemporaryDirectory() as directory:
            p = Path(directory)
            source = p / "source.sqlite"
            meta = p / "derived.json"
            with closing(Ledger(source)) as writer:
                previous = writer.append(GENESIS, PREFIX)
                for mode in frames.Layout:
                    (p / f"{mode.name}.old").write_bytes(frames.encode(
                        mode, ledger=writer, tip=previous, query=GOAL, rules=RULES, roots=BOTH))
                current = writer.append(previous, (retract(A, 1), admit(A, 1)))
                a2 = manifest.Origin(1, 8)
                current_roots = (manifest.Root(0, (a2, B1)), manifest.Root(1, (a2, C1)))
                for mode in frames.Layout:
                    (p / f"{mode.name}.now").write_bytes(frames.encode(
                        mode, ledger=writer, tip=current, query=GOAL, rules=RULES,
                        roots=current_roots))
            exact = {
                "current": current, "historical": [len(PREFIX), previous],
                "reverse": [
                    [1, 2, [[previous, 0], [previous, 1]]],
                    [1, 8, [[current, 0], [current, 1]]],
                    [3, 4, [[previous, 0], [current, 0]]],
                    [5, 6, [[previous, 1], [current, 1]]],
                ],
            }

            def policy(mode, ledger):
                return dict(ledger=ledger, tip=current, query=GOAL, rules=RULES,
                            history_version=len(PREFIX), history_digest=previous,
                            historical_frame=(p / f"{mode.name}.old").read_bytes(),
                            historical_roots=BOTH,
                            current_frame=(p / f"{mode.name}.now").read_bytes(),
                            current_roots=current_roots)

            with closing(Ledger(source)) as producer:
                meta.write_bytes(sidecar.canonical(frames.Layout.FLAT,
                                                   **policy(frames.Layout.FLAT, producer)))
            for mode in frames.Layout:
                with self.subTest(mode=mode), closing(Ledger(source)) as reader:
                    bound = policy(mode, reader)
                    data = meta.read_bytes()
                    self.assertEqual(data, _bytes(exact))
                    self.assertTrue(sidecar.matches(data, mode, **bound))
                    self.assertEqual(sidecar.canonical(mode, **bound), data)
                    self.assertFalse(sidecar.matches(
                        data, mode, **dict(bound, current_frame=bound["historical_frame"])))
                    self.assertFalse(sidecar.matches(
                        data, mode, **dict(bound, historical_frame=bound["current_frame"])))
                    self.assertIsNone(sidecar.canonical(mode, **dict(
                        bound, history_version=None, history_digest=None,
                        historical_frame=bound["current_frame"], historical_roots=current_roots)))
                    stale_version = dict(exact, current=previous)
                    entries = exact["reverse"]
                    incomplete = dict(exact, reverse=entries[:-1])
                    duplicate = dict(exact, reverse=[*entries, entries[-1]])
                    stale_origin = dict(exact, reverse=[entries[0],
                                        [1, 2, entries[1][2]], *entries[2:]])
                    duplicate_hit = dict(exact, reverse=[
                        [1, 2, [*entries[0][2], entries[0][2][0]]], *entries[1:]])
                    for invalid in (stale_version, incomplete, duplicate, stale_origin,
                                    duplicate_hit):
                        meta.write_bytes(_bytes(invalid))
                        self.assertFalse(sidecar.matches(meta.read_bytes(), mode, **bound))
                    meta.write_bytes(data)
