"""Additional boundary checks for the fixed synthetic R05 preflight."""
import unittest

from reproduction.r05_attribution_preflight_dev import _fixture, compare, run


class R05AttributionPreflightTests(unittest.TestCase):
    def test_public_runner_reports_all_fixed_cases(self):
        self.assertEqual(run(), {
            "typed_aux_only": "matched",
            "unknown_aux_only": "matched",
            "one_arm_input": "arms",
            "one_arm_teacher": "arms",
            "one_arm_ignore": "arms",
            "one_arm_loss_bits": "arms",
            "common_reorder": "fixture",
            "common_drop": "fixture",
            "common_ignore": "fixture",
        })

    def test_auxiliary_teacher_label_requires_integer_type(self):
        c0, c1 = _fixture()
        c1["slots"][0]["teacher"][1] = 91.0
        self.assertEqual(compare(c0, c1), (False, "label"))

    def test_same_shape_shift_map_change_is_not_an_auxiliary_edit(self):
        c0, c1 = _fixture()
        c1["slots"][0]["loss_from_input"][1] = 0
        self.assertEqual(compare(c0, c1), (False, "arms"))

    def test_shared_wrong_weight_dtype_fails_the_fixed_reference(self):
        c0, c1 = _fixture()
        c0["weight_dtype"] = c1["weight_dtype"] = "f16"
        self.assertEqual(compare(c0, c1), (False, "fixture"))
