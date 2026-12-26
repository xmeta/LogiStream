"""Synthetic reports for the binding replication count validator."""
from itertools import product
import unittest

from reproduction.binding_replication_analysis import _validate
from reproduction.binding_replication_panel import CELLS, SEEDS


def synthetic_rows(groups):
    rows = []
    for cell, method, seed, normalized, novel in product(
            CELLS, ("rule", "direct", "position"), SEEDS, (False, True), (False, True)):
        forms = CELLS[cell]["novel" if novel else "train"]
        size = 4 * len(forms)
        rows.append(dict(cell=cell, method=method, seed=seed, normalized=normalized, novel=novel,
                         per_pair=[len(forms)] * groups, correct=len(forms) * groups,
                         wrong=0, abstain=(size - len(forms)) * groups, n=size * groups,
                         per_form={str(form): [1] * groups for form in forms}))
    return rows


class PerFormCountTests(unittest.TestCase):
    def test_each_form_has_one_count_per_group(self):
        groups = 2
        rows = synthetic_rows(groups)
        self.assertEqual(len(_validate(rows, groups)), len(rows))
        target = next(r for r in rows if len(r["per_form"]) > 1)
        form = next(iter(target["per_form"]))
        for counts in ([1], [1, 1, 1]):
            with self.subTest(length=len(counts)):
                target["per_form"][form] = counts
                with self.assertRaisesRegex(ValueError, "^bad counts$"):
                    _validate(rows, groups)
