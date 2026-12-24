"""Exercise only the public compiler evaluation CLI startup boundary."""
import argparse
import ast
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


class SelfTestReached(Exception):
    pass


def startup(optimize, argv):
    source = Path(__file__).resolve().parents[1] / "reproduction" / "compiler_eval.py"
    tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    main = functions["main"]

    # Retain the real parser and startup statements through the first self-test
    # call. Never import or execute the evaluation module or its test bodies.
    for i, statement in enumerate(main.body):
        if (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call)
                and isinstance(statement.value.func, ast.Name)
                and statement.value.func.id == "self_test"):
            main.body = main.body[:i + 1]
            break
    else:
        raise AssertionError("compiler evaluation startup self-test call not found")

    def self_test():
        raise SelfTestReached

    scope = {"argparse": argparse, "Path": Path, "self_test": self_test}
    prefix = ast.Module(body=[functions["require"], main], type_ignores=[])
    exec(compile(prefix, str(source), "exec", optimize=optimize), scope)
    with patch.object(sys, "argv", ["compiler_eval", *argv]):
        scope["main"]()


class CompilerEvalStartupTests(unittest.TestCase):
    def test_default_mode_reaches_self_test(self):
        with self.assertRaises(SelfTestReached):
            startup(0, [])

    def test_optimized_mode_is_rejected_before_self_test(self):
        with self.assertRaisesRegex(
            ValueError, "^compiler evaluation requires assertions; disable Python optimization$"
        ):
            startup(1, [])

    def test_help_remains_available(self):
        outputs = []
        for optimize in (0, 1):
            with self.subTest(optimize=optimize), redirect_stdout(StringIO()) as output, \
                    redirect_stderr(StringIO()) as error:
                with self.assertRaises(SystemExit) as caught:
                    startup(optimize, ["--help"])
                self.assertEqual(caught.exception.code, 0)
                self.assertEqual(error.getvalue(), "")
                self.assertIn("usage:", output.getvalue())
                outputs.append(output.getvalue())
        self.assertEqual(outputs[0], outputs[1])
