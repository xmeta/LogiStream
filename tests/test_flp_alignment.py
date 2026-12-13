"""Hand-written synthetic --explain shapes, not output from a live parser."""
from dataclasses import replace
from hashlib import sha256
import unittest

from reproduction.flp_alignment import Alignment, Observation, PINS, align
from reproduction.lean_preflight import Target, generate
from tests.test_lean_preflight import A, B, P, Q, S, T

HEADER = b"id\tbytes\tsource\tir\tlean\n"
INNER = b"lo du'u brode kei cu nibli lo du'u brodi kei"
SOURCE = b"lo du'u broda kei cu nibli lo du'u " + INNER + b" kei"
TSV = (HEADER + b"0\t8..13\tbroda\tAtom(0)\tP0\n"
       b"1\t43..48\tbrode\tAtom(1)\tP1\n"
       b"2\t70..75\tbrodi\tAtom(2)\tP2\n"
       b"3\t35..79\t" + INNER + b"\tArrow(1, 2)\t(P1 -> P2)\n"
       b"4\t0..83\t" + SOURCE + b"\tArrow(0, 3)\t(P0 -> (P1 -> P2))\n")
OBS = Observation(PINS, SOURCE, TSV)
LOCAL = Alignment(PINS, sha256(SOURCE).hexdigest(), sha256(generate(P, T).envelope).hexdigest(),
                  ((0, A), (1, B), (2, Q)))


class FlpTests(unittest.TestCase):
    def check(self, reason, approved=LOCAL, observation=OBS, target=T, profile=P):
        v = align(profile, target, approved, observation)
        self.assertEqual((v.reason, v.confidence), (reason, "UNKNOWN"))
        if reason != "AlignedOnly":
            self.assertEqual((v.occurrences, v.evidence_sha256), ((), ""))
        return v

    def test_local_binding_only(self):
        v = self.check("AlignedOnly")
        self.assertEqual(v.occurrences, ((0, 8, 13, 0, A), (1, 43, 48, 1, B), (2, 70, 75, 2, Q)))
        self.assertEqual(len(v.evidence_sha256), 64)
        self.assertEqual(v, self.check("AlignedOnly", replace(LOCAL, slots=LOCAL.slots[::-1])))

    def test_repeated_symbol_distinct_occurrences(self):
        t = Target(S, A, (A,), "identity")
        source = b"lo du'u broda kei cu nibli lo du'u broda kei"
        rows = (HEADER + b"0\t8..13\tbroda\tAtom(0)\tP0\n1\t35..40\tbroda\tAtom(0)\tP0\n"
                b"2\t0..44\t" + source + b"\tArrow(0, 1)\t(P0 -> P0)\n")
        local = Alignment(PINS, sha256(source).hexdigest(), sha256(generate(P, t).envelope).hexdigest(),
                          ((0, A),))
        v = self.check("AlignedOnly", local, Observation(PINS, source, rows), t)
        self.assertEqual(v.occurrences, ((0, 8, 13, 0, A), (1, 35, 40, 0, A)))
        self.check("Mismatch", local, Observation(PINS, source, rows.replace(b"35..40", b"8..13")), t)

    def test_no_guessing(self):
        self.check("NoMapping", None)
        for slots in ((), ((0, A),), ((True, A),), ((3, A),), ((0, ("parent", "a", "x")),)):
            self.check("NoMapping", replace(LOCAL, slots=slots))
        for slots in (((0, A), (0, B)), ((0, A), (1, A)), ((0, A), (0, A))):
            self.check("Ambiguous", replace(LOCAL, slots=slots))
        self.check("Mismatch", replace(LOCAL, slots=((0, B), (1, A), (2, Q))))

    def test_corrupt_or_unsupported(self):
        for data in (TSV[:-1], TSV + TSV, TSV.replace(b"8..13", b"8..14"),
                     TSV.replace(b"1\t43", b"0\t43"), TSV.replace(b"broda", b"brode"),
                     TSV.replace(b"Atom(0)", b"Atom(1)"), TSV.replace(b"P2", b"P1"),
                     TSV.replace(b"Arrow(0, 3)", b"Arrow(0, 1)")):
            self.check("Mismatch", observation=replace(OBS, explanation=data))
        left = b"lo du'u " + INNER + b" kei cu nibli lo du'u broda kei"
        self.check("Mismatch", replace(LOCAL, source_sha256=sha256(left).hexdigest()),
                   replace(OBS, source=left))
        self.check("Exhausted", observation=replace(OBS, source=b"a"*4097))
        self.check("Exhausted", observation=replace(OBS, explanation=b"a"*65537))

    def test_context_swap(self):
        for i in range(len(PINS)):
            pins = PINS[:i] + ("other",) + PINS[i+1:]
            self.check("WrongRevision", observation=replace(OBS, pins=pins))
            self.check("WrongRevision", replace(LOCAL, pins=pins))
        self.check("WrongBinding", observation=replace(OBS, source=SOURCE + b" "))
        for t in (replace(T, assumptions=(B, A)), replace(T, assumptions=(A, A, B)),
                  replace(T, query=B), replace(T, snapshot=replace(S, version=2))):
            self.check("WrongBinding", target=t)
        for p in (replace(P, issuer="a"*32), replace(P, policy=2), replace(P, theory=5),
                  replace(P, lean_version="4.42.0")):
            # A theory change also requires a new generated witness name.
            t = replace(T, witness=f"LogiStream.T{p.theory}.rule_0")
            self.check("WrongBinding", profile=p, target=t)
