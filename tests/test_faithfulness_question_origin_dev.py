"""Public synthetic #77/#71 control; not a panel run or a language score."""
from hashlib import sha256
from itertools import product
import unittest

from logistream.core.faithfulness import ACCEPT, NONDERIVED, UNSUPPORTED, translate
from logistream.core.semantic_core import Snapshot
from reproduction.faithfulness_eval import run_system, semantic


PERSONS = frozenset({"mira", "reno"})
QUERIES = (("likes", "mira", "reno"), ("likes", "reno", "mira"))
FACTS = (
    ("lojban", "la .mira. prami la .reno.",
     ("xu la .mira. prami la .reno.", "xu la .reno. prami la .mira.")),
    ("japanese", "ミラはレノを愛している。",
     ("ミラはレノを愛していますか？", "レノはミラを愛していますか？")),
)
BASE = Snapshot(0, frozenset(), tuple((q, (("prami", *q[1:]),)) for q in QUERIES))


class QuestionOriginControl(unittest.TestCase):
    def test_raw_question_role_and_caller_ir_are_independent(self):
        for language, fact, questions in FACTS:
            found = {}
            for q_raw, q_ir in product(questions, QUERIES):
                with self.subTest(language=language, text=q_raw, ir=q_ir):
                    # Deliberately put raw question text in a descriptor slot
                    # (normally a direction label), not an official panel row.
                    sem = semantic("frontend", {"language": language, "text": fact,
                                                 "question": q_raw, "query": q_ir}, PERSONS)
                    verdict, _ = run_system(BASE, sem)
                    found[q_raw, q_ir] = sem, verdict
                    self.assertEqual(verdict.provenance, sem.provenance)
                    self.assertEqual(sem.provenance.query_origin, "caller")
                    self.assertEqual(sem.provenance.source_sha256, sha256(fact.encode()).hexdigest())
                    self.assertNotEqual(sem.provenance.source_sha256,
                                        sha256(q_raw.encode()).hexdigest())
                    if language == "japanese":
                        self.assertEqual((sem.readings, verdict.status), ((), UNSUPPORTED))
                    else:
                        self.assertEqual(sem.readings[0].premises,
                                         frozenset({("prami", "mira", "reno")}))
                        self.assertEqual((sem.readings[0].query, verdict.proposition), (q_ir, q_ir))
                        self.assertEqual(verdict.status, ACCEPT if q_ir == QUERIES[0] else NONDERIVED)
                        if q_ir == QUERIES[1]:
                            self.assertEqual(verdict.reason, "not derivable (not false)")
            for q_ir in QUERIES:
                self.assertEqual(found[questions[0], q_ir], found[questions[1], q_ir])

    def test_fact_frame_cannot_substitute_for_raw_question_channel(self):
        for language, fact, questions in FACTS:
            for question in questions:
                for text in (question, fact + "\n" + question):
                    with self.subTest(language=language, text=text):
                        sem = translate(language, text.encode(), PERSONS, QUERIES[0])
                        verdict, formals = run_system(BASE, sem)
                        self.assertEqual((sem.readings, formals, verdict.status),
                                         ((), (), UNSUPPORTED))
                        self.assertEqual(sem.provenance.source_sha256,
                                         sha256(text.encode()).hexdigest())
                        self.assertEqual(sem.provenance.query_origin, "caller")
