"""Normal Reference discovery: CLI contract always, full fixed fixture when available."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from reproduction.paper_trace.audit_paper import PAPER, REGISTRY, probe_fixed_root, repo_root

ROOT=repo_root()

def cli(*args):
    return subprocess.run(
        [sys.executable,"-B","-m","reproduction.paper_trace.audit_paper",*map(str,args)],
        cwd=ROOT,capture_output=True,text=True,encoding="utf-8",timeout=30,
    )

class PaperTraceEntryTests(unittest.TestCase):
    def test_checkout_lookup_or_explicit_revision_refusal(self):
        state=probe_fixed_root(ROOT)
        result=cli("--line","1411","--atom","L1411-C58-120")
        if state=="FIXED":
            self.assertEqual(result.returncode,0,result.stderr)
            x=json.loads(result.stdout)
            self.assertEqual(x["atom_scope"]["matched"]["key"],"L1411-C58-120")
            self.assertEqual(x["scientific_acceptance"],"NOT_ESTABLISHED")
        else:
            self.assertEqual(result.returncode,1)
            self.assertIn(state,result.stderr)
            self.assertEqual(result.stdout,"")

    def test_cli_invalid_arguments_before_source_read(self):
        result=cli("--column","2")
        self.assertEqual(result.returncode,1)
        self.assertIn("COLUMN_OR_ATOM_REQUIRES_LINE",result.stderr)
        forbidden=cli("--manifest","unapproved.json")
        self.assertEqual(forbidden.returncode,2)
        self.assertIn("unrecognized arguments",forbidden.stderr)

    def test_another_or_missing_checkout_is_explicitly_refused(self):
        with tempfile.TemporaryDirectory() as scratch:
            root=Path(scratch)
            a=cli(root,"--line","1")
            self.assertEqual(a.returncode,1)
            self.assertIn("INPUT_MISSING:"+PAPER,a.stderr)
            for rel in (PAPER,REGISTRY):
                path=root/rel;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(b"not the pinned public revision\n")
            b=cli(root,"--line","1")
            self.assertEqual(b.returncode,1)
            self.assertIn("PAPER_BLOB",b.stderr)
            self.assertEqual(b.stdout,"")

    def test_acceptance_is_not_readiness(self):
        state=probe_fixed_root(ROOT)
        result=cli("--require-accepted")
        if state=="FIXED":
            self.assertEqual(result.returncode,3,result.stderr)
            self.assertEqual(json.loads(result.stdout)["scientific_acceptance"],"NOT_ESTABLISHED")
        else:
            self.assertEqual(result.returncode,1)
            self.assertIn(state,result.stderr)
            self.assertEqual(result.stdout,"")

def load_tests(loader, standard_tests, pattern):
    # A different checkout must prove the CLI refuses it, not run exact-source
    # research fixtures against a new paper or report a false positive.
    if probe_fixed_root(ROOT)=="FIXED":
        from reproduction.paper_trace import test_fixed_review
        standard_tests.addTests(loader.loadTestsFromModule(test_fixed_review))
    return standard_tests
