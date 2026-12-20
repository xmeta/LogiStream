"""Discoverable regression for the finite single-connection settlement fixture."""
from contextlib import redirect_stdout
from io import StringIO
import unittest

from reproduction.aoe_sqlite_handoff_settlement_dev import demonstration


class SqliteHandoffSettlementTests(unittest.TestCase):
    def test_fixed_receipt_and_handoff_share_one_transaction(self):
        self.assertTrue(__debug__, "run this fixture without -O; its internal checks use assert")
        out = StringIO()
        with redirect_stdout(out):
            demonstration()
        self.assertEqual(
            out.getvalue(),
            "rollback=2/2 rejects=10/10 success=1 duplicates=1 charged-logical-units=2\n",
        )
