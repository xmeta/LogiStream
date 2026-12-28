from dataclasses import replace
import unittest
from unittest.mock import patch

from reproduction.recheck_admission import Admission, profile, _key
from reproduction.recheck_admission_dev import CAP, form, inputs, preflight


class AdmissionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cells = list(inputs())
        cls.case = form(cls.cells[0][2][0])

    def test_pinned_quality_and_capacity_control(self):
        self.assertEqual(len(self.cells), 12)
        for name, mode, specs, expected in self.cells:
            with self.subTest(series=name, mode=mode):
                _, stats = preflight(specs, mode, expected)
                self.assertEqual(stats["four"]["fallbacks"], 0)
                self.assertEqual(stats["four"]["attempts"], dict(A=7, B=5, C=2, D=0)[name[0]])
                if name.startswith("B"):
                    self.assertEqual(stats["blind"]["fallbacks"], 7)
                    self.assertEqual(stats["one"]["attempts"], 0)

    def test_wrong_binding_and_invalid_proof_never_answer_directly(self):
        router = Admission("whole", 4)
        good = router.request(self.case, CAP)
        for bad in (replace(good, binding=b"other"),
                    replace(good, allow=replace(good.allow, certificate=(1,)))):
            router._entries[_key(self.case)] = bad
            with patch.object(profile, "evaluate", wraps=profile.evaluate) as generate:
                answer = router.request(self.case, CAP)
                self.assertEqual(replace(answer, used=good.used), good)
                self.assertEqual(generate.call_args.args[1], CAP - (answer.used - good.used))
        self.assertEqual(router.fallbacks, 2)
        self.assertGreater(answer.used, good.used)

    def test_hit_still_checks_and_exhaustion_evicts(self):
        router = Admission("suspended", 1)
        router.request(self.case, CAP)
        with patch.object(profile, "recheck", wraps=profile.recheck) as check:
            answer = router.request(self.case, 1)
            check.assert_called_once()
        self.assertEqual((answer.status, answer.allow, answer.deny), ("UNKNOWN", None, None))
        self.assertLessEqual(answer.used, 1)
        self.assertFalse(router._entries)

    def test_untrusted_shape_cannot_trigger_key_comparison(self):
        class Trap(str):
            def __eq__(self, other):
                raise AssertionError("unexpected comparison")

        router = Admission("cone", 1)
        router.request(self.case, CAP)
        for invalid in (replace(self.case, schema=Trap(self.case.schema)),
                        replace(self.case, profile_complete=1)):
            self.assertEqual(router.request(invalid, CAP).status, "UNKNOWN")
        self.assertEqual(router.attempts, 0)
        with self.assertRaises(ValueError):
            router.request(self.case, True)
        self.assertEqual(len(router._entries), 1)

    def test_refresh_changes_victim(self):
        cases = list(map(form, self.cells[-1][2][:5]))
        router = Admission("whole", 4)
        for i in (0, 1, 2, 3, 0, 4):
            router.request(cases[i], CAP)
        self.assertEqual(list(router._entries), [_key(cases[i]) for i in (2, 3, 0, 4)])

    def test_recorded_blocks(self):
        from reproduction.check_recheck_admission import check, load
        for run in (1, 2):
            rows = load(run)
            check(rows, self.cells)
            rows[0]["wall_cpu_ns"].pop()
            with self.assertRaises(ValueError):
                check(rows, self.cells)
