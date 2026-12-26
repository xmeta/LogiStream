import contextlib
import copy
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reproduction import review_coverage as rc

HEAD = "a" * 40
EXPECTED = {"claim:LS-A": "OBSERVED: x", "finding:F-A": "title", "document:docs/a.md": "b" * 40}


def record():
    return {"schema_version": 1, "commit": HEAD, "reviewer": "reviewer", "authors": ["author"], "score": None,
            "items": [{"id": k, "what": v, "state": "CHECKED", "note": "read"} for k, v in EXPECTED.items()]}


class ReviewRecordTests(unittest.TestCase):
    def setUp(self):
        for name, value in (("current_commit", HEAD), ("items", EXPECTED)):
            p = patch.object(rc, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def reject(self, change, message):
        data = record()
        change(data)
        with self.assertRaisesRegex(ValueError, message):
            rc.check(Path("."), data)

    def test_complete_record(self):
        data = record()
        data["score"] = 80
        self.assertEqual(rc.check(Path("."), data), [])
        data["items"][2].update(state="OUT_OF_SCOPE", note="language only")
        data["score"] = None
        self.assertEqual(rc.check(Path("."), data), [])

    def test_unchecked_items_are_provisional_and_block_a_score(self):
        data = record()
        data["items"][1].update(state="UNCHECKED", note="")
        self.assertEqual(rc.check(Path("."), data), ["finding:F-A"])
        self.reject(lambda d: (d["items"][1].update(state="UNCHECKED"), d.update(score=80)), "score is not allowed")

    def test_score_is_a_number_for_the_whole_list(self):
        for score in (True, float("nan"), float("inf"), {}, "", "80", -5, 101, 10 ** 400):
            with self.subTest(score=score):
                self.reject(lambda d: d.update(score=score), "score: null or a number")

        def skip(count):
            def change(data):
                data["score"] = 100
                for row in data["items"][:count]:
                    row["state"] = "OUT_OF_SCOPE"
            return change
        for count in (1, 2, 3):
            self.reject(skip(count), f"while {count} items are out of scope")

    def test_items_cannot_be_dropped_or_altered(self):
        self.reject(lambda d: d["items"].pop(1), "missing, first: .*finding:F-A")
        self.reject(lambda d: d["items"].append(copy.deepcopy(d["items"][0])), "duplicate")
        self.reject(lambda d: d["items"][0].update(what="SUPPORTED: x"), "description differs")
        self.reject(lambda d: d["items"][0].update(id="claim:LS-B"), "unknown review item")

    def test_every_decision_needs_a_note(self):
        for state in ("CHECKED", "OUT_OF_SCOPE"):
            self.reject(lambda d: d["items"][0].update(state=state, note=" "), "claim:LS-A: note")
        self.reject(lambda d: d["items"][0].update(state="PASS"), "state must be")

    def test_version_and_people(self):
        self.reject(lambda d: d.update(commit="b" * 40), "but the checkout is")
        self.reject(lambda d: d.update(reviewer=""), "reviewer")
        self.reject(lambda d: d.update(authors=[]), "authors")
        self.reject(lambda d: d.update(reviewer=" Author"), "must not be an author")


class ReviewListTests(unittest.TestCase):
    def test_list_covers_the_records_and_is_repeatable(self):
        with patch.object(rc, "git", side_effect=lambda root, *a: "\n".join(
                f"{i:040x} subject" for i in range(rc.RECENT)) if a[0] == "log" else "false"):
            first, second = rc.items(rc.ROOT), rc.items(rc.ROOT)
        self.assertEqual(list(first.items()), list(second.items()))
        registry = json.loads((rc.ROOT / rc.REGISTRY).read_text(encoding="utf-8"))
        data = json.loads((rc.ROOT / rc.FINDINGS).read_text(encoding="utf-8"))
        documents = json.loads((rc.ROOT / rc.DOCUMENTS).read_text(encoding="utf-8"))["documents"]
        expected = ({f"claim:{r['id']}" for r in registry["claims"]}
                    | {f"{kind}:{r['id']}" for r in data["findings"] for kind in ("finding", "rerun")}
                    | {f"counterexample:{r['id']}:{c['id']}" for r in data["findings"] for c in r["counterexamples"]}
                    | {f"document:{p}" for p in documents})
        self.assertLessEqual(expected, set(first))
        questions = sum(len(c["open"]) for c in data["capabilities"])
        self.assertEqual(sum(k.startswith("open:") for k in first), questions)
        self.assertEqual(sum(k.startswith("commit:") for k in first), rc.RECENT)

    def test_log_lines_that_are_not_commits_are_refused(self):
        with patch.object(rc, "git", side_effect=lambda root, *a: "gpg: Signature made today" if a[0] == "log"
                          else "false"), self.assertRaisesRegex(ValueError, "commit in git log"):
            rc.items(rc.ROOT)

    def test_log_is_read_without_user_settings_or_unicode_line_breaks(self):
        calls = []

        def git(root, *args):
            calls.append(args)
            return "a" * 40 + " one\u2028subject" if args[0] == "log" else "false"
        with patch.object(rc, "git", side_effect=git):
            self.assertEqual(rc.items(rc.ROOT)["commit:" + "a" * 40], "one\u2028subject")
        self.assertIn("--no-show-signature", calls[0])

    def test_questions_on_the_same_issue_are_all_listed(self):
        load = rc._load_json

        def doubled(path, where):
            data = load(path, where)
            if where == rc.FINDINGS:
                questions = data["capabilities"][0]["open"]
                questions.append({**questions[0], "question": "second question"})
            return data
        with patch.object(rc, "build"), patch.object(rc, "_load_json", side_effect=doubled), \
                patch.object(rc, "git", side_effect=lambda root, *a: "a" * 40 + " x" if a[0] == "log" else "false"):
            listed = rc.items(rc.ROOT)
        self.assertTrue(any("second question" in what for what in listed.values()))

    def test_uncommitted_changes_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            def run(*args):
                subprocess.run(["git", "-C", tmp, "-c", "user.name=x", "-c", "user.email=x@example.invalid", *args],
                               check=True, capture_output=True)
            run("init")
            path = Path(tmp) / "a"
            path.write_text("1", encoding="utf-8")
            run("add", "a")
            run("commit", "-m", "x")
            self.assertRegex(rc.current_commit(Path(tmp)), "^[0-9a-f]{40}$")
            path.write_text("2", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "uncommitted or untracked"):
                rc.current_commit(Path(tmp))
            path.write_text("1", encoding="utf-8")
            rc.current_commit(Path(tmp))
            run("config", "status.showUntrackedFiles", "no")
            (Path(tmp) / "json.py").write_text("", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "uncommitted or untracked"):
                rc.current_commit(Path(tmp))

    def test_exit_codes(self):
        data = record()
        with tempfile.TemporaryDirectory() as tmp, patch.object(rc, "current_commit", return_value=HEAD), \
                patch.object(rc, "items", return_value=EXPECTED):
            path = Path(tmp) / "review.json"

            def run(mode):
                out = io.StringIO()
                with patch("sys.argv", ["x", mode, str(path)]), contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(out):
                    return rc.main(), out.getvalue()

            self.assertEqual(run("--new")[0], 0)
            self.assertEqual(run("--new")[0], 1)  # Never overwrite a record.
            self.assertEqual(run("--check")[0], 1)  # No reviewer yet.
            path.write_text(json.dumps(data), encoding="utf-8")
            code, text = run("--check")
            self.assertEqual(code, 0)
            self.assertIn("3 checked, 0 out of scope", text)
            self.assertIn("not a judgement of scientific validity", text)
            data["items"][0].update(state="OUT_OF_SCOPE")
            path.write_text(json.dumps(data), encoding="utf-8")
            code, text = run("--check")
            self.assertEqual(code, 0)
            self.assertIn("LIMITED COVERAGE: 2 checked, 1 out of scope", text)
            data["items"][0].update(state="UNCHECKED")
            path.write_text(json.dumps(data), encoding="utf-8")
            code, text = run("--check")
            self.assertEqual(code, 3)
            self.assertIn("PROVISIONAL: 1 of 3", text)


if __name__ == "__main__":
    unittest.main()
