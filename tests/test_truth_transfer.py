from io import BytesIO
import unittest
from zipfile import ZipFile

from logistream.experiments.truth_transfer import answer, compile_truth, normalize
from logistream.experiments.unary_transfer import Unsupported
from reproduction.truth_transfer import evaluate, outcome, trials

FICTION = "Every blickpus is a daxpus. Daxpuses are not shiny. Daxpuses are wugpuses. Wren is a blickpus."


def verdict(question, query, expanded=True):
    return answer(*compile_truth(question, query, expanded), "scan")[0]


class TruthTransfer(unittest.TestCase):
    def test_true_false_and_abstain_need_proofs(self):
        for expanded in (False, True):
            self.assertEqual(verdict(FICTION, "True or false: Wren is shiny.", expanded), "FALSE")
            self.assertEqual(verdict(FICTION, "True or false: Wren is not shiny.", expanded), "TRUE")
            self.assertEqual(verdict(FICTION, "True or false: Wren is a wugpus.", expanded), "TRUE")
            # Not derivable either way: no closed-world negation.
            self.assertEqual(verdict(FICTION, "True or false: Wren is wooden.", expanded), "ABSTAIN")

    def test_conflict_is_not_an_answer(self):
        question = "Every dax is shiny. Every dax is not shiny. Wren is a dax."
        self.assertEqual(verdict(question, "True or false: Wren is shiny."), "CONFLICT")

    def test_g3_compounds_numerals_hyphens_and_plurals(self):
        question = "Each red number is a big number. Big numbers are not odd-looking. 12 is a red number."
        self.assertEqual(verdict(question, "True or false: 12 is odd-looking."), "FALSE")
        self.assertEqual(verdict(question, "True or false: 12 is a big number."), "TRUE")
        with self.assertRaises(Unsupported):
            compile_truth(question, "True or false: 12 is odd-looking.", False)
        cats = "Cats are felines. Every feline is warm-blooded. Tom is a cat."
        self.assertEqual(verdict(cats, "True or false: Tom is warm-blooded."), "TRUE")
        self.assertEqual(verdict(cats, "True or false: Tom is not a feline."), "FALSE")
        # A plural adjective-like predicate stays an adjective unless its singular is a noun here.
        self.assertIn("Every cat is nervous", normalize("Cats are nervous. Tom is a cat.", "Tom"))
        self.assertIn("Every cat is a feline", normalize("Cats are felines. Every feline is big. Tom is a cat.", "Tom"))

    def test_g4_singularises_plural_subjects(self):
        question = ("Cats are felines. Felines are carnivores. Carnivores are mammals. "
                    "Mammals are not cold-blooded. Boxes are crates. Tom is a cat.")
        # G3 turns "felines" into "felin" and cannot link the chain; it abstains rather than errs.
        self.assertEqual(verdict(question, "True or false: Tom is cold-blooded."), "ABSTAIN")
        self.assertEqual(verdict(question, "True or false: Tom is cold-blooded.", "g4"), "FALSE")
        self.assertEqual(verdict(question, "True or false: Tom is a mammal.", "g4"), "TRUE")
        self.assertIn("Every box is crates", normalize(question, "Tom", "g4"))
        fiction = "Jompuses are vumpuses. Vumpuses are not dull. Wren is a jompus."
        self.assertEqual(verdict(fiction, "True or false: Wren is dull.", "g4"), "FALSE")

    def test_unsupported_frames(self):
        for query in ("Prove: Wren is shiny.", "True or false: Wren is shiny or dull."):
            with self.subTest(query=query), self.assertRaises(Unsupported):
                compile_truth(FICTION, query, True)
        with self.assertRaises(Unsupported):
            compile_truth("Some daxes are shiny. Wren is a dax.", "True or false: Wren is shiny.", True)

    def test_evaluate_scores_and_withdrawal(self):
        row = evaluate(FICTION, "True or false: Wren is shiny.", True)
        self.assertEqual((row["scan"]["answer"], row["demand"]["answer"], row["stale"]), ("FALSE", "FALSE", 0))
        self.assertEqual(outcome(row, "False"), "correct")
        self.assertEqual(outcome(row, "True"), "wrong")
        self.assertEqual(outcome(evaluate(FICTION, "Prove: x.", True), "True"), "unsupported")

    def test_log_parser_keeps_only_the_test_question(self):
        log = ("Q: Every dax is shiny. Wren is a dax. True or false: Wren is shiny.\r\n"
               "A: Wren is a dax. Every dax is shiny. Wren is shiny. True\r\n\r\n"
               f"Q: {FICTION} True or false: Wren is shiny.\nA:\n\n"
               "Predicted answer: Wren is shiny.\nMore text. True\n\n"
               "Expected answer: Wren is a blicket. Daxes are not shiny. Wren is not shiny. False\n"
               "n: 1, (beta prior) mean: 0.5\n\n"
               "Q: Every dax is a wug. Wren is a dax. True or false: Wren is a wug.\nA:\n\n"
               "Predicted answer:\n\nExpected answer: Wren is a wug. True\n")
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("x.log", log)
        with ZipFile(buffer) as archive:
            got = list(trials(archive, "x"))
        self.assertEqual(got, [(FICTION, "True or false: Wren is shiny.", "False", "True"),
                               ("Every dax is a wug. Wren is a dax.", "True or false: Wren is a wug.", "True", None)])


if __name__ == "__main__":
    unittest.main()
