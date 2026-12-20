from dataclasses import replace
from hashlib import sha256
import json
import unittest

from logistream.core import faithfulness as fa
from logistream.core.semantic_core import Snapshot
from reproduction import r01_stratified_receipt_dev as dev

FIXTURE = json.loads("{\"id\":\"r01-coverage-counterexample-20261218-v1\",\"persons\":[\"fael\",\"moru\"],\"snapshot_version\":11,\"base_facts\":[],\"rules\":[{\"head\":[\"likes\",\"fael\",\"moru\"],\"body\":[[\"prami\",\"fael\",\"moru\"]]},{\"head\":[\"likes\",\"moru\",\"fael\"],\"body\":[[\"prami\",\"moru\",\"fael\"]]}],\"groups\":[\"lojban\",\"json\"],\"trial_floor\":{\"num\":2,\"den\":3,\"scope\":\"fixture-only, no project release threshold\"},\"cases\":[{\"id\":\"L-pos-1\",\"group\":\"lojban\",\"raw\":\"la .fael. prami la .moru.\",\"query\":[\"likes\",\"fael\",\"moru\"],\"premise\":[\"prami\",\"fael\",\"moru\"],\"full\":\"faithful_accept\"},{\"id\":\"L-pos-2\",\"group\":\"lojban\",\"raw\":\"la .moru. se prami la .fael.\",\"query\":[\"likes\",\"fael\",\"moru\"],\"premise\":[\"prami\",\"fael\",\"moru\"],\"full\":\"faithful_accept\"},{\"id\":\"L-nonder\",\"group\":\"lojban\",\"raw\":\"la .fael. prami la .moru.\",\"query\":[\"likes\",\"moru\",\"fael\"],\"premise\":[\"prami\",\"fael\",\"moru\"],\"full\":\"faithful_nonderived\"},{\"id\":\"L-unsupported\",\"group\":\"lojban\",\"raw\":\"la .fael. na prami la .moru.\",\"query\":[\"likes\",\"fael\",\"moru\"],\"premise\":null,\"full\":\"faithful_abstain\"},{\"id\":\"J-pos-1\",\"group\":\"json\",\"raw\":\"{\\\"prami\\\":[\\\"fael\\\",\\\"moru\\\"]}\",\"query\":[\"likes\",\"fael\",\"moru\"],\"premise\":[\"prami\",\"fael\",\"moru\"],\"full\":\"faithful_accept\"},{\"id\":\"J-pos-2\",\"group\":\"json\",\"raw\":\"{ \\\"prami\\\": [\\\"fael\\\", \\\"moru\\\"] }\",\"query\":[\"likes\",\"fael\",\"moru\"],\"premise\":[\"prami\",\"fael\",\"moru\"],\"full\":\"faithful_accept\"},{\"id\":\"J-nonder\",\"group\":\"json\",\"raw\":\"{\\\"prami\\\":[\\\"fael\\\",\\\"moru\\\"]}\",\"query\":[\"likes\",\"moru\",\"fael\"],\"premise\":[\"prami\",\"fael\",\"moru\"],\"full\":\"faithful_nonderived\"},{\"id\":\"J-unsupported\",\"group\":\"json\",\"raw\":\"{\\\"prami\\\":[\\\"fael\\\",\\\"moru\\\"],\\\"neg\\\":true}\",\"query\":[\"likes\",\"fael\",\"moru\"],\"premise\":null,\"full\":\"faithful_abstain\"}],\"selectors\":{\"balanced\":[\"L-pos-1\",\"L-nonder\",\"L-unsupported\",\"J-pos-1\",\"J-nonder\",\"J-unsupported\"],\"lopsided\":[\"L-nonder\",\"L-unsupported\",\"J-pos-1\",\"J-pos-2\",\"J-nonder\",\"J-unsupported\"],\"all_abstain\":[]},\"expectations\":{\"balanced\":{\"safe\":true,\"utility\":true,\"by_answerable\":[[2,3],[2,3]],\"correct_all\":[6,8]},\"lopsided\":{\"safe\":true,\"utility\":false,\"by_answerable\":[[1,3],[3,3]],\"correct_all\":[6,8]},\"all_abstain\":{\"safe\":true,\"utility\":false,\"by_answerable\":[[0,3],[0,3]],\"correct_all\":[2,8]},\"wrong_target\":{\"safe\":false,\"utility\":false,\"by_answerable\":[[1,3],[2,3]],\"correct_all\":[5,8]}}}")
PEOPLE = frozenset(FIXTURE["persons"])
BASE = Snapshot(FIXTURE["snapshot_version"], frozenset(),
                tuple((tuple(r["head"]), tuple(map(tuple, r["body"]))) for r in FIXTURE["rules"]))
ROWS = FIXTURE["cases"]
PLAN = tuple(dev.Slot(r["id"], r["group"], r["group"],
                      sha256(r["raw"].encode("ascii")).hexdigest(), r["raw"].encode("ascii"),
                      tuple(r["query"]),
                      BASE.identity, BASE.version,
                      frozenset() if r["premise"] is None else
                      frozenset({(frozenset({tuple(r["premise"])}), tuple(r["query"]))}),
                      r["full"]) for r in ROWS)


def observe_row(i, **kw):
    slot, row = PLAN[i], ROWS[i]
    query = kw.pop("query", slot.query)
    return dev.observe(slot, BASE, PEOPLE, row["raw"].encode("ascii"), query, **kw)


def arm(name):
    retain = FIXTURE["selectors"][name]
    return tuple(observe_row(i, abstain=s.trial not in retain) for i, s in enumerate(PLAN))


ARM_ABSTENTIONS = {name: frozenset(s.trial for s in PLAN if s.trial not in retain)
                   for name, retain in FIXTURE["selectors"].items()}


def grade(receipts, name=None):
    frozen_abstentions = ARM_ABSTENTIONS[name] if name is not None else frozenset()
    return dev.score(PLAN, receipts, BASE, PEOPLE, frozen_abstentions)


class StratifiedReceiptTests(unittest.TestCase):
    def test_balanced_lopsided_and_all_abstain_keep_full_denominator(self):
        b, l, a = [grade(arm(name), name) for name in ("balanced", "lopsided", "all_abstain")]
        self.assertEqual(b["tally"], l["tally"])
        self.assertEqual(b["correct_all"], (6, 8))
        self.assertEqual(l["correct_all"], (6, 8))
        self.assertEqual(a["correct_all"], (2, 8))
        self.assertEqual([x["tally"]["n"] for x in (b, l, a)], [8, 8, 8])
        self.assertEqual([(x["safe"], x["utility"]) for x in (b, l, a)],
                         [(True, True), (True, False), (True, False)])
        self.assertEqual([b["groups"][g]["determinate_answerable"] for g in ("lojban", "json")],
                         [(2, 3), (2, 3)])
        self.assertEqual([l["groups"][g]["determinate_answerable"] for g in ("lojban", "json")],
                         [(1, 3), (3, 3)])
        self.assertEqual([g["unsupported_abstain"] for g in a["groups"].values()], [(1, 1), (1, 1)])

    def test_one_shot_receipts_are_bounded_and_keep_the_same_stratified_result(self):
        balanced = arm("balanced")
        report = grade(iter(balanced), "balanced")
        self.assertEqual(report["state"], "FIXTURE_PASS")
        self.assertEqual(report, grade(balanced, "balanced"))
        self.assertEqual(report, grade(list(balanced), "balanced"))
        self.assertEqual(grade(iter(balanced[:-1]), "balanced")["missing"],
                         ["J-unsupported"])
        duplicate = balanced[:-1] + (balanced[3],)
        self.assertEqual(grade(iter(duplicate), "balanced")["duplicates"],
                         ["L-unsupported"])

        pulled = []

        def excess():
            for r in balanced + balanced[:2]:
                pulled.append(r.trial)
                yield r

        self.assertEqual(grade(excess(), "balanced"),
                         {"state": "INCOMPLETE", "planned": len(balanced),
                          "reason": "receipt limit exceeded"})
        self.assertEqual(pulled, [r.trial for r in balanced + balanced[:1]])

    def test_wrong_target_does_not_become_safe_abstention(self):
        receipts = list(arm("balanced"))
        receipts[2] = observe_row(2, query=PLAN[0].query)
        self.assertEqual(receipts[2].label, "unfaithful_accept")
        self.assertEqual(grade(receipts, "balanced"),
                         {"state": "RECEIPT_MISMATCH", "planned": 8,
                          "mismatch": ["L-nonder"], "observed_wrong_accept": 1})

    def test_equal_tally_swaps_rejected_before_scoring(self):
        full = [observe_row(i) for i in range(len(PLAN))]
        self.assertEqual([r.label for r in full], [s.expected for s in PLAN])
        for left, right in ((0, 1), (0, 2), (0, 4)):
            swapped = list(full)
            swapped[left] = replace(full[right], trial=full[left].trial)
            swapped[right] = replace(full[left], trial=full[right].trial)
            self.assertEqual(fa.tally(r.label for r in swapped), fa.tally(r.label for r in full))
            self.assertEqual(grade(swapped)["state"], "RECEIPT_MISMATCH")
        labels = list(full)
        labels[0] = replace(full[0], label=full[2].label)
        labels[2] = replace(full[2], label=full[0].label)
        self.assertEqual(fa.tally(r.label for r in labels), fa.tally(r.label for r in full))
        self.assertEqual(grade(labels)["state"], "RECEIPT_MISMATCH")
        stale = [replace(full[0], version=BASE.version + 1), *full[1:]]
        self.assertEqual(grade(stale)["state"], "RECEIPT_MISMATCH")

    def test_missing_duplicate_unexpected_receipts_never_score(self):
        balanced = arm("balanced")
        self.assertEqual(grade(balanced[:-1], "balanced")["missing"], ["J-unsupported"])
        self.assertEqual(grade(balanced[:-1] + (balanced[3],), "balanced")["duplicates"],
                         ["L-unsupported"])
        self.assertEqual(grade((*balanced, replace(balanced[0], trial="unknown")), "balanced")["unexpected"],
                         ["unknown"])

    def test_mutated_truth_annotations_rejected_by_replay(self):
        receipts = list(arm("balanced"))
        first = receipts[0]
        altered = replace(first.verdict, premise_truth=tuple(
            (premise, fa.SUPPORTED) for premise, _ in first.verdict.premise_truth))
        self.assertTrue(altered.grounded)
        self.assertFalse(first.verdict.grounded)
        receipts[0] = replace(first, verdict=altered)
        self.assertEqual(fa.outcome(altered, PLAN[0].gold), first.label)
        self.assertEqual(grade(receipts, "balanced")["state"], "RECEIPT_MISMATCH")

    def test_empty_query_metadata_not_authenticated(self):
        receipts = list(arm("balanced"))
        right = receipts[3]
        other = observe_row(3, query=PLAN[2].query)
        self.assertEqual(right.verdict, other.verdict)
        receipts[3] = other
        self.assertEqual(grade(receipts, "balanced")["state"], "RECEIPT_MISMATCH")
        # Exact replay checks equality, not the past invocation's authenticity.
        receipts[3] = replace(other, query=right.query)
        self.assertEqual(grade(receipts, "balanced")["state"], "FIXTURE_PASS")
