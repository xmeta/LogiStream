"""#79: the main ruleset template and the read-back check (offline, no GitHub access)."""
import copy
from pathlib import Path
import unittest

from reproduction import main_gate as g

ROOT = Path(__file__).resolve().parents[1]


def live(rs, **extra):
    out = copy.deepcopy(rs)
    out.update({"id": 1}, **extra)
    return out


class Template(unittest.TestCase):
    def setUp(self):
        self.rs = g.ruleset()

    def test_template_satisfies_check(self):
        self.assertEqual(g.problems([live(self.rs)], "main"), [])

    def test_template_names_main_explicitly(self):
        self.assertEqual(self.rs["conditions"]["ref_name"]["include"], ["refs/heads/main"])

    def test_required_checks_match_template(self):
        names = [c["context"] for r in self.rs["rules"] if r["type"] == "required_status_checks"
                 for c in r["parameters"]["required_status_checks"]]
        self.assertEqual(sorted(names), sorted(g.REQUIRED_CHECKS))

    def test_required_jobs_match_their_pins(self):
        self.assertEqual(g.pinned_problems(ROOT), [])

    def test_required_checks_run_on_every_pull_request(self):
        """Each required job is in exactly one workflow, with no condition that can skip or rename it."""
        for name in g.REQUIRED_CHECKS:
            homes = []
            for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
                text = wf.read_text(encoding="utf-8")
                try:
                    jobs = g.parse_mapping(text).get("jobs") or {}
                except g.UnsupportedYAML:  # unreadable here: must not even mention the job
                    self.assertNotIn(f"\n  {name}:", text, wf.name)
                    continue
                if name in jobs:
                    homes.append(wf)
            self.assertEqual(len(homes), 1, name)
            self.assertEqual(g.workflow_problems(homes[0].read_text(encoding="utf-8"), name), [], name)

    def test_path_filtered_jobs_are_not_required(self):
        for f, job in (("platform-matrix.yml", "replay"), ("self-retrieval-ci.yml", "verify")):
            text = (ROOT / ".github" / "workflows" / f).read_text(encoding="utf-8")
            self.assertTrue(g.workflow_problems(text, job))
            self.assertNotIn(job, g.REQUIRED_CHECKS)


GOOD = """name: X
on:
  push:
    branches: [main]
  pull_request:
    branches: [main]
permissions:
  contents: read
jobs:
  build:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - run: echo ok
        if: always()
"""


class Workflows(unittest.TestCase):
    def test_good(self):
        self.assertEqual(g.workflow_problems(GOOD, "build"), [])

    def test_job_keys_that_skip_rename_or_split(self):
        for line in ("    if: false\n", "    name: other\n", "    needs: lint\n",
                     "    continue-on-error: true\n",
                     "    strategy:\n      matrix:\n        os: [a, b]\n"):
            text = GOOD.replace("    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-24.04\n" + line)
            self.assertTrue(g.workflow_problems(text, "build"), line)

    def test_trigger_filters(self):
        for old, new in (("  pull_request:\n    branches: [main]\n", "  pull_request:\n    branches: [main]\n    types: [opened]\n"),
                         ("  pull_request:\n    branches: [main]\n", "  pull_request:\n    branches: [main]\n    paths:\n      - src/**\n"),
                         ("  pull_request:\n    branches: [main]\n", "  pull_request:\n    branches: [main]\n    paths-ignore: [docs/**]\n"),
                         ("  pull_request:\n    branches: [main]\n", "  pull_request:\n    branches: [dev]\n"),
                         ("  pull_request:\n    branches: [main]\n", "  workflow_dispatch:\n")):
            self.assertTrue(g.workflow_problems(GOOD.replace(old, new), "build"), new)

    def test_missing_job(self):
        self.assertTrue(g.workflow_problems(GOOD, "test"))

    def test_step_conditions(self):
        self.assertEqual(g.workflow_problems(GOOD, "build"), [])  # GOOD has a step with if: always()
        for line in ("        if: false\n", "        if: github.event_name == 'push'\n",
                     "        continue-on-error: true\n"):
            text = GOOD.replace("      - run: echo ok\n", "      - run: echo ok\n" + line)
            self.assertTrue(g.workflow_problems(text, "build"), line)

    def test_branches_as_block_list(self):
        one = GOOD.replace("  pull_request:\n    branches: [main]\n", "  pull_request:\n    branches:\n      - main\n")
        self.assertEqual(g.workflow_problems(one, "build"), [])
        two = one.replace("      - main\n", "      - main\n      - dev\n")
        self.assertTrue(g.workflow_problems(two, "build"))
        mapping = GOOD.replace("  pull_request:\n    branches: [main]\n", "  pull_request:\n    branches:\n      main: x\n")
        self.assertTrue(g.workflow_problems(mapping, "build"))

    def test_unsupported_yaml_fails_closed(self):
        merge = GOOD.replace("jobs:\n", "x-defaults: &defaults\n  if: false\njobs:\n").replace(
            "    runs-on: ubuntu-24.04\n", "    <<: *defaults\n    runs-on: ubuntu-24.04\n")
        for text in (merge,
                     GOOD.replace("    runs-on: ubuntu-24.04\n", "    runs-on: *runner\n"),
                     GOOD.replace("  build:\n", "  build: &b\n"),
                     GOOD.replace("    runs-on: ubuntu-24.04\n", "    runs-on: !!str ubuntu\n"),
                     GOOD.replace("    runs-on: ubuntu-24.04\n", "    env: {A: 1}\n    runs-on: ubuntu-24.04\n"),
                     "---\n" + GOOD,
                     GOOD.replace("    runs-on: ubuntu-24.04\n", "\truns-on: ubuntu-24.04\n")):
            found = g.workflow_problems(text, "build")
            self.assertTrue(found and "unsupported YAML" in found[0], text)

    def test_block_scalar_lines_are_not_keys(self):
        text = GOOD.replace("      - run: echo ok\n", "      - run: |\n          if: false\n          echo ok\n")
        self.assertEqual(g.workflow_problems(text, "build"), [])
        steps = g.parse_mapping(text)["jobs"]["build"]["steps"]
        self.assertEqual(steps[1]["run"], {"<block scalar>": "|", "lines": ["  if: false", "  echo ok"]})

    def test_file_digest_sees_what_the_reader_drops(self):
        """Comment lines, blank lines and trailing spaces inside a script change the pin."""
        import tempfile
        base = GOOD.replace("      - run: echo ok\n", "      - run: |\n          cat <<EOF\n          data\n          EOF\n")
        variants = (base.replace("          data\n", "          # data\n          data\n"),
                    base.replace("          data\n", "          data\n\n"),
                    base.replace("          data\n", "          data  \n"),
                    base.replace("permissions:", "# note\npermissions:"))
        with tempfile.TemporaryDirectory() as d:
            def digest(text):
                p = Path(d) / "w.yml"
                p.write_text(text, encoding="utf-8")
                return g.file_digest(p)
            ref = digest(base)
            for v in variants:
                # the structural reader cannot tell these apart, the file digest can
                self.assertEqual(g.parse_mapping(v), g.parse_mapping(base), v)
                self.assertNotEqual(digest(v), ref, v)


def run(name, conclusion="success", app=g.GITHUB_ACTIONS_APP_ID, status="completed"):
    return {"name": name, "status": status, "conclusion": conclusion, "app": {"id": app}}


class CheckRuns(unittest.TestCase):
    def test_all_succeeded(self):
        self.assertEqual(g.check_run_problems([run(n) for n in g.REQUIRED_CHECKS]), [])

    def test_failed_skipped_running_missing_or_other_app(self):
        names = list(g.REQUIRED_CHECKS)
        runs = [run(names[0], "failure"), run(names[1], "skipped"),
                run(names[2], None, status="in_progress"), run(names[3], app=1)]
        self.assertEqual(len(g.check_run_problems(runs)), 4)
        self.assertEqual(len(g.check_run_problems([])), len(names))


class Negatives(unittest.TestCase):
    def setUp(self):
        self.rs = live(g.ruleset())

    def rule(self, rs, kind):
        return next(r for r in rs["rules"] if r["type"] == kind)

    def test_nothing(self):
        self.assertEqual(len(g.problems([], "main")), 3 + len(g.REQUIRED_CHECKS))

    def test_default_branch_pattern(self):
        rs = live(self.rs, conditions={"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}})
        self.assertEqual(g.problems([rs], "main"), [])
        self.assertTrue(g.problems([rs], "dev"))
        self.assertTrue(g.problems([rs], None))

    def test_not_active(self):
        for mode in ("evaluate", "disabled"):
            self.assertTrue(g.problems([live(self.rs, enforcement=mode)], "main"))

    def test_tag_target(self):
        self.assertTrue(g.problems([live(self.rs, target="tag")], "main"))

    def test_bypass_hidden_or_present(self):
        hidden = live(self.rs)
        del hidden["bypass_actors"]
        self.assertIn("bypass list not visible", g.problems([hidden], "main")[0])
        open_ = live(self.rs, bypass_actors=[{"actor_type": "RepositoryRole", "actor_id": 5}])
        self.assertIn("allows bypass", g.problems([open_], "main")[0])

    def test_ref_conditions(self):
        for names in ({"include": ["refs/heads/dev"], "exclude": []},
                      {"include": ["~DEFAULT_BRANCH"], "exclude": ["refs/heads/main"]},
                      {"include": ["refs/heads/ma*"], "exclude": []}, {}):
            rs = live(self.rs, conditions={"ref_name": names})
            self.assertTrue(g.problems([rs], "main"), names)

    def test_weak_pull_request_rule(self):
        for key, value in (("required_approving_review_count", 0),
                           ("dismiss_stale_reviews_on_push", False),
                           ("require_last_push_approval", False)):
            rs = live(self.rs)
            self.rule(rs, "pull_request")["parameters"][key] = value
            self.assertEqual(len(g.problems([rs], "main")), 1, key)

    def test_check_from_other_app_or_missing(self):
        rs = live(self.rs)
        checks = self.rule(rs, "required_status_checks")["parameters"]["required_status_checks"]
        checks[0]["integration_id"] = 1
        del checks[1]["integration_id"]
        checks.pop()
        self.assertEqual(len(g.problems([rs], "main")), 3)

    def test_missing_push_rules(self):
        rs = live(self.rs)
        rs["rules"] = [r for r in rs["rules"] if r["type"] not in ("deletion", "non_fast_forward")]
        self.assertEqual(len(g.problems([rs], "main")), 2)

    def test_split_over_two_rulesets(self):
        a, b = live(self.rs), live(self.rs, id=2)
        a["rules"] = [r for r in a["rules"] if r["type"] != "required_status_checks"]
        b["rules"] = [r for r in b["rules"] if r["type"] == "required_status_checks"]
        self.assertEqual(g.problems([a, b], "main"), [])
        del b["bypass_actors"]
        self.assertEqual(len(g.problems([a, b], "main")), 1 + len(g.REQUIRED_CHECKS))


if __name__ == "__main__":
    unittest.main()
