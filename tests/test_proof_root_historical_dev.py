"""#206: reopen one ledger; historical evidence never becomes current."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from logistream.core.ledger import GENESIS, Ledger
from logistream.core.snapshot_txn import admit, retract
from reproduction import proof_root_layouts_dev as layouts
from reproduction import proof_root_manifest_dev as m
from tests.test_proof_root_manifest_dev import A, AB, AC, BOTH, GOAL, PREFIX, RULES


class HistoricalProofRoots(unittest.TestCase):
    def test_same_persistent_ledger_three_generations(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "source.sqlite"
            with closing(Ledger(path)) as writer:
                first = writer.append(GENESIS, PREFIX)
                old = dict(query=GOAL, rules=RULES, roots=BOTH)
                frames = {kind: layouts.encode(kind, ledger=writer, tip=first, **old)
                          for kind in layouts.Layout}
                original = m.encode(writer, first, **old)
                # Same ground facts at every cut, different source activations.
                next_roots = (m.Root(AB.rule, (m.Origin(1, 8), AB.origins[1])),
                              m.Root(AC.rule, (m.Origin(1, 8), AC.origins[1])))
                second = writer.append(first, (retract(A, 1), admit(A, 1)))
                second_frames = {kind: layouts.encode(
                    kind, ledger=writer, tip=second, query=GOAL, rules=RULES, roots=next_roots)
                    for kind in layouts.Layout}
                current = writer.append(second, (retract(A, 1), admit(A, 1)))
            current_roots = (m.Root(AB.rule, (m.Origin(1, 10), AB.origins[1])),
                             m.Root(AC.rule, (m.Origin(1, 10), AC.origins[1])))
            with closing(Ledger(path)) as reader:
                self.assertEqual(reader.read(current)[0].facts,
                                 reader.read(current, len(PREFIX))[0].facts)
                history = dict(history_version=len(PREFIX), history_digest=first)
                common = dict(ledger=reader, tip=current, query=GOAL, rules=RULES,
                              expected_roots=BOTH)
                self.assertIs(m.compare(original, **common, **history), m.Match.SAME)
                for kind, frame in frames.items():
                    with self.subTest(kind=kind):
                        def read(candidate=frame, kwargs=common, **selection):
                            return layouts.decode(kind, candidate, **kwargs, **selection)
                        self.assertEqual(read(**history), layouts.Decoded(m.Match.SAME, BOTH))
                        self.assertEqual(read(), layouts.Decoded(m.Match.INVALID_EXPECTATION))
                        self.assertEqual(read(kwargs=dict(common, expected_roots=current_roots)),
                                         layouts.Decoded(m.Match.DIFFERENT))
                        self.assertEqual(read(kwargs=dict(common, tip=first)),
                                         layouts.Decoded(m.Match.HISTORY_UNAVAILABLE))
                        self.assertEqual(read(kwargs=dict(common, tip=second), **history),
                                         layouts.Decoded(m.Match.HISTORY_UNAVAILABLE))
                        self.assertEqual(read(history_version=len(PREFIX), history_digest=second),
                                         layouts.Decoded(m.Match.HISTORY_UNAVAILABLE))
                        self.assertEqual(read(history_version=len(PREFIX) + 2, history_digest=first),
                                         layouts.Decoded(m.Match.HISTORY_UNAVAILABLE))
                        self.assertEqual(read(history_version=True, history_digest=first),
                                         layouts.Decoded(m.Match.INVALID_EXPECTATION))
                        self.assertEqual(read(history_version=len(PREFIX)),
                                         layouts.Decoded(m.Match.INVALID_EXPECTATION))
                        self.assertEqual(read(second_frames[kind], **history),
                                         layouts.Decoded(m.Match.DIFFERENT))
                        self.assertEqual(read(
                            second_frames[kind], kwargs=dict(common, expected_roots=next_roots),
                            history_version=len(PREFIX) + 2, history_digest=second),
                            layouts.Decoded(m.Match.SAME, next_roots))
                # A corrupt suffix cannot be ignored even if both prefix pins are intact.
                with reader.db:
                    reader.db.execute("UPDATE events SET payload='{}' WHERE n=?", (len(PREFIX) + 4,))
                self.assertIs(m.compare(original, **common, **history), m.Match.HISTORY_UNAVAILABLE)
                for kind, frame in frames.items():
                    self.assertEqual(layouts.decode(kind, frame, **common, **history),
                                     layouts.Decoded(m.Match.HISTORY_UNAVAILABLE))
