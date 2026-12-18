from dataclasses import replace
from hashlib import sha256
import unittest

from reproduction.stage_d_run_receipt_dev import linked, Marker, Receipt, Terminal


RUN = "run-a"
KEYS = frozenset({("cell", 0), ("cell", 1)})
START = Marker(RUN, 1, 50)
TERMINALS = (Terminal(Marker(RUN, 2, 51), ("cell", 0)),
             Terminal(Marker(RUN, 3, 52), ("cell", 1)))
OUTPUT = b"[1,2]\n"
END = Receipt(Marker(RUN, 4, 52), sha256(OUTPUT).hexdigest())


class StageDRunReceiptTests(unittest.TestCase):
    def test_same_tick_requires_explicit_sequence(self):
        self.assertTrue(linked(RUN, KEYS, START, TERMINALS, END, OUTPUT))
        # Swap the final event order without changing their shared clock reading.
        premature = replace(END, marker=replace(END.marker, sequence=3))
        late = replace(TERMINALS[1], marker=replace(TERMINALS[1].marker, sequence=4))
        self.assertFalse(linked(RUN, KEYS, START, (TERMINALS[0], late), premature, OUTPUT))

    def test_foreign_receipt_rejected_with_identical_output(self):
        self.assertTrue(linked(RUN, KEYS, START, TERMINALS, END, OUTPUT))
        foreign = replace(END, marker=replace(END.marker, run="run-b"))
        self.assertFalse(linked(RUN, KEYS, START, TERMINALS, foreign, OUTPUT))
