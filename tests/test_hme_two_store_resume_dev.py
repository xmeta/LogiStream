import unittest
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from logistream.core.ledger import GENESIS, Ledger, Record
from reproduction.hme_two_store_dev import TwoStore
from reproduction.hme_two_store_resume_dev import resume


class ResumeTests(unittest.TestCase):
    def test_role_remap_restart_and_genuine_suffix_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = "parent(a,b)", "parent(b,a)"
            records = (Record(a, "original", 1), Record(a, "operator", 2, "ADMIT", 1),
                       Record(b, "original", 3), Record(b, "operator", 4, "ADMIT", 3),
                       Record(a, "operator", 5, "RETRACT", 1),
                       Record(a, "operator", 6, "ADMIT", 1))
            path = root / "source.sqlite"
            source = Ledger(path)
            old_tip = source.append(GENESIS, records[:4])
            router = TwoStore(source, root / "derived")
            old_key = router.key(old_tip, "forward")
            self.assertEqual(router.deliver(old_tip, old_key, 0, 1, records[0]), "applied")
            router.switch()
            key = router.key(old_tip, "forward")
            self.assertEqual(router.shard("forward"), 1)
            for pos in range(1, 5):
                self.assertEqual(router.deliver(old_tip, key, 1, pos, records[pos-1]), "applied")
            for pos in range(1, 3):
                rev = router.key(old_tip, "reverse")
                self.assertEqual(router.deliver(old_tip, rev, 0, pos, records[pos-1]), "applied")
            self.assertEqual(router.read(old_tip, key, allowed=True, budget=2), ("VERIFIED", True, (1,)))
            tip = source.append(old_tip, records[4:])
            router.close()
            source.close()

            subprocess.run([sys.executable, "-B", "-E", "-S", "-c",
                "import sys; from logistream.core.ledger import Ledger; "
                "from reproduction.hme_two_store_resume_dev import resume; "
                "ledger=Ledger(sys.argv[1]); "
                "owner=resume(ledger,sys.argv[2],tip=sys.argv[3],generation=2); "
                "key=owner.key(sys.argv[3],'forward'); "
                "assert owner.read(sys.argv[3],key,allowed=True,budget=2)==('VERIFIED',False,(1,)); "
                "owner.close(); ledger.close()", str(path), str(root / "derived"), tip],
                check=True)
            source = Ledger(path)
            foreign = Ledger(":memory:")
            self.addCleanup(source.close)
            self.addCleanup(foreign.close)
            ft = foreign.append(GENESIS, (replace(records[0], source="other"), *records[1:]))
            paths = tuple(root / "derived" / n for n in ("left.sqlite", "right.sqlite"))
            before = tuple(p.read_bytes() for p in paths)
            with self.assertRaises(ValueError):
                resume(foreign, root / "derived", tip=ft, generation=2)
            self.assertEqual(tuple(p.read_bytes() for p in paths), before)
            resumed = resume(source, root / "derived", tip=tip, generation=2)
            self.addCleanup(resumed.close)
            key, reverse = (resumed.key(tip, role) for role in ("forward", "reverse"))
            self.assertEqual(resumed.read(tip, old_key, allowed=True, budget=2), ("UNKNOWN", False, ()))
            self.assertEqual(resumed.read(tip, key, allowed=True, budget=2), ("VERIFIED", False, (1,)))
            self.assertEqual(resumed.read(tip, reverse, allowed=True, budget=2), ("VERIFIED", False, (3,)))
            self.assertEqual(resumed.deliver(tip, key, 1, 6, records[5]), "gap")
            self.assertEqual(resumed.deliver(tip, key, 1, 4, records[3]), "duplicate")
            self.assertEqual(resumed.deliver(tip, key, 0, 5, records[4]), "rejected")
            self.assertEqual(resumed.deliver(tip, key, 1, 5, records[4]), "applied")
            self.assertEqual(resumed.read(tip, key, allowed=True, budget=2), ("VERIFIED", False, (1,)))
            self.assertEqual(resumed.deliver(tip, key, 1, 6, records[5]), "applied")
            self.assertEqual(resumed.read(tip, key, allowed=True, budget=2), ("VERIFIED", True, (1,)))
            self.assertEqual(resumed.read(tip, reverse, allowed=True, budget=2), ("VERIFIED", False, (3,)))
            self.assertEqual(resumed.deliver(tip, reverse, 0, 2, records[1]), "duplicate")
            for pos in range(3, 7):
                self.assertEqual(resumed.deliver(tip, reverse, 0, pos, records[pos-1]), "applied")
                expected = ("VERIFIED", pos == 6, (3,))
                self.assertEqual(resumed.read(tip, reverse, allowed=True, budget=2), expected)
                self.assertEqual(resumed.read(tip, key, allowed=True, budget=2), ("VERIFIED", True, (1,)))
            resumed.close()
            source.close()

    def test_distinct_files_with_no_current_delivery_are_valid(self):
        with TemporaryDirectory() as tmp:
            source = Ledger(":memory:")
            self.addCleanup(source.close)
            root = Path(tmp) / "derived"
            a = Record("parent(a,b)", "original", 1)
            b = Record("parent(b,a)", "original", 3)
            records = (a, Record(a.raw, "operator", 2, "ADMIT", 1),
                       b, Record(b.raw, "operator", 4, "ADMIT", 3))
            tip = source.append(GENESIS, records)
            router = TwoStore(source, root)
            key = router.key(tip, "forward")
            self.assertEqual(router.deliver(tip, key, 0, 1, a), "applied")
            router.switch()
            router.close()
            paths = [root / name for name in ("left.sqlite", "right.sqlite")]
            before = [p.read_bytes() for p in paths]
            self.assertFalse(paths[0].samefile(paths[1]))
            router = resume(source, root, tip=tip, generation=2)
            try:
                for role, rid in (("forward", 1), ("reverse", 3)):
                    with self.subTest(role=role):
                        key = router.key(tip, role)
                        self.assertEqual(router.read(tip, key, allowed=True, budget=2),
                                         ("VERIFIED", False, (rid,)))
            finally:
                router.close()
            self.assertEqual([p.read_bytes() for p in paths], before)

    def test_same_file_under_two_names_is_not_a_two_store_fixture(self):
        with TemporaryDirectory() as tmp:
            source = Ledger(":memory:")
            self.addCleanup(source.close)
            root = Path(tmp) / "derived"
            tip = source.append(GENESIS, (Record("parent(a,b)", "original", 1),))
            router = TwoStore(source, root)
            router.switch()
            router.close()
            left, right = (root / name for name in ("left.sqlite", "right.sqlite"))
            right.unlink()
            right.hardlink_to(left)
            before = left.read_bytes()
            self.assertTrue(left.samefile(right))
            with self.assertRaisesRegex(ValueError, "distinct shard files"):
                opened = resume(source, root, tip=tip, generation=2)
                opened.close()
            self.assertEqual((left.read_bytes(), right.read_bytes()), (before, before))

    def test_missing_database_is_not_created(self):
        with TemporaryDirectory() as tmp:
            source = Ledger(":memory:")
            root = Path(tmp) / "derived"
            r = Record("parent(a,b)", "original", 1)
            tip = source.append(GENESIS, (r,))
            router = TwoStore(source, root)
            router.close()
            missing = root / "right.sqlite"
            missing.unlink()
            with self.assertRaises(sqlite3.OperationalError):
                resume(source, root, tip=tip, generation=1)
            self.assertFalse(missing.exists())
            source.close()

    def test_wrong_support_at_same_prefix_leaves_rows_unchanged(self):
        with TemporaryDirectory() as tmp:
            source = Ledger(":memory:")
            root = Path(tmp) / "derived"
            r = Record("parent(a,b)", "original", 1)
            tip = source.append(GENESIS, (r, Record(r.raw, "operator", 2, "ADMIT", 1)))
            router = TwoStore(source, root)
            key = router.key(tip, "forward")
            self.assertEqual(router.deliver(tip, key, 0, 1, r), "applied")
            with router.db[0]:
                router.db[0].execute("UPDATE projection SET supports='[1]'")
            router.close()
            before = (root / "left.sqlite").read_bytes()
            with self.assertRaises(ValueError):
                resume(source, root, tip=tip, generation=1)
            self.assertEqual((root / "left.sqlite").read_bytes(), before)
            source.close()
