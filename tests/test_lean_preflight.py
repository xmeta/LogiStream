"""Synthetic inert records only. No Lean or foreign proof is executed."""
from dataclasses import replace
from hashlib import sha256
import json
import unittest

from logistream.core.semantic_core import Snapshot
from reproduction.lean_preflight import Profile, Target, audit, generate

A = ("parent", "fun", "c_x")
B = ("parent", "c_x", "x")
Q = ("ancestor", "fun", "x")
P = Profile("1"*32, 7, 9, (A,), ((Q, (A, B)),), "4.35.0", b"mock-tool",
            "a"*40, b"mock-init")
S = Snapshot(1, frozenset((A, B)), P.rules)
T = Target(S, Q, (A, B), "LogiStream.T7.rule_0")


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def record(bundle, deps=(T.witness,), status="clean", **extra):
    return encode(dict(envelope=sha256(bundle.envelope).hexdigest(), status=status,
                       axioms=deps, **extra))


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.bundle = generate(P, T)
        self.report = record(self.bundle)

    def check(self, reason, profile=P, target=T, bundle=None, report=None):
        verdict = audit(profile, target, self.bundle if bundle is None else bundle,
                        self.report if report is None else report)
        self.assertEqual(verdict.confidence, "UNKNOWN")
        self.assertEqual(verdict.reason, reason)
        self.assertFalse(hasattr(verdict, "certificate"))
        return verdict

    def test_positive_records_never_admit(self):
        v = self.check("ConsistentRecordOnly")
        self.assertEqual(v.empirical, (B,))
        self.assertEqual(len(v.evidence), 5)
        self.assertIn(b"C.c_fun", self.bundle.check)
        self.assertIn(b"C.c_c_x", self.bundle.check)
        self.assertIn(b"C.c_x", self.bundle.check)
        for t, deps in [(Target(S, A, (), "LogiStream.T7.ax_0"), ("LogiStream.T7.ax_0",)),
                        (Target(S, Q, (Q,), "identity"), ())]:
            b = generate(P, t)
            self.check("ConsistentRecordOnly", target=t, bundle=b, report=record(b, deps))

    def test_target_identity_order_and_multiplicity(self):
        for change in (dict(query=A), dict(assumptions=(B, A)),
                       dict(assumptions=(A,)), dict(assumptions=(A, B, B))):
            other = replace(T, **change)
            self.check("Mismatch", target=other)
            # Even a matching synthetic report cannot fix a wrong rule type.
            b = generate(P, other)
            self.check("Invalid", target=other, bundle=b, report=record(b))
        self.check("WrongSnapshot", target=replace(T, snapshot=replace(S, version=2)))
        self.check("WrongSnapshot", target=replace(T, snapshot=replace(S, facts=frozenset())))
        for change in (dict(theory=8), dict(issuer="2"*32)):
            self.check("WrongTheory", profile=replace(P, **change))

    def test_pins_and_immutable_bytes(self):
        for change in (dict(policy=1), dict(lean_version="4.36.0"), dict(toolchain=b"other"),
                       dict(init_revision="b"*40), dict(init_content=b"other"),
                       dict(standard=("propext",)), dict(axioms=(B,)), dict(rules=((A, (B,)),))):
            self.check("Mismatch", profile=replace(P, **change))
        for name in ("artifact", "prelude", "check", "envelope"):
            self.check("Mismatch", bundle=replace(self.bundle, **{name: getattr(self.bundle, name)+b" "}))
        env = json.loads(self.bundle.envelope)
        for key in ("statement", "statement_sha256", "wrapper", "theorem", "auditor", "replay"):
            self.check("Mismatch", bundle=replace(self.bundle, envelope=encode(env | {key: "different"})))
        self.check("Mismatch", bundle=replace(self.bundle, envelope=encode(env | {"extra": True})))
        self.check("Invalid", target=replace(T, witness="unresolved"))

    def test_refuse_incomplete_or_unapproved(self):
        for dep in ("sorryAx", "Lean.ofReduceBool", "Lean.trustCompiler", "Candidate.extra",
                    "Classical.choice", "propext", "Quot.sound"):
            self.check("Invalid", report=record(self.bundle, sorted((T.witness, dep))))
        for status in ("error", "unresolved", "warning", "sorry", "VERIFIED"):
            self.check("Invalid", report=record(self.bundle, status=status))
        self.check("Invalid", profile=replace(P, standard=("sorryAx",)))

    def test_untrusted_reports_and_limits(self):
        for data in (b"no axioms", b"{}", self.report[:-1] + b',"status":"clean"}',
                     record(self.bundle, ()), record(self.bundle, approved=True),
                     record(self.bundle, (T.witness, T.witness)), b"["*4095,
                     record(generate(P, replace(T, assumptions=())))):
            self.check("Invalid", report=data)
        for status in ("timeout", "memory", "heartbeats", "io"):
            self.check("Exhausted", report=record(self.bundle, status=status))
        self.check("Exhausted", report=b"x"*65537)
        p = replace(P, limits=replace(P.limits, io_bytes=16))
        self.check("Exhausted", profile=p, bundle=generate(p, T))
