import unittest
from unittest.mock import patch

from reproduction import ancestor_closure_supervised_dev as dev


class SupervisedComparisonTests(unittest.TestCase):
    def test_default_and_cap_reject_before_spawn(self):
        with patch.object(dev, "capture") as child:
            self.assertEqual(dev.compare(14, executable="fixture"), "OFF")
            self.assertEqual(dev.compare(13, enabled=True, executable="fixture"), "UNKNOWN")
            child.assert_not_called()

    def test_authority_comparison_is_exact(self):
        body = b'{"facts":[[["ancestor","a","b"],[1]],[["ancestor","a","c"],[1,3]],[["ancestor","b","c"],[3]]],"operator":"ancestor-closure-v1"}'
        frame = b"LS99BODY1B" + len(body).to_bytes(4, "big") + body
        with patch.object(dev, "capture", return_value=frame) as child:
            self.assertEqual(dev.compare(14, enabled=True, executable="fixture"), "MATCH")
            child.assert_called_once()
        with patch.object(dev, "capture", return_value=frame[:-1]):
            self.assertEqual(dev.compare(14, enabled=True, executable="fixture"), "MISMATCH")
