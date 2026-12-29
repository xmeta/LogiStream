"""#79: the main ruleset template and the read-back check (offline, no GitHub access)."""
import copy
from pathlib import Path
import re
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
        self.assertEqual(g.problems([live(self.rs)]), [])

    def test_required_checks_match_template(self):
        names = [c["context"] for r in self.rs["rules"] if r["type"] == "required_status_checks"
                 for c in r["parameters"]["required_status_checks"]]
        self.assertEqual(sorted(names), sorted(g.REQUIRED_CHECKS))

    def test_required_checks_run_on_every_pull_request(self):
        """Each required job exists in a workflow that runs on pull_request to main without paths."""
        found = {}
        for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
            text = wf.read_text(encoding="utf-8")
            on = text.split("\njobs:", 1)[0]
            pr = re.search(r"\n  pull_request:\n((?:    .*\n)*)", on)
            unfiltered = pr is not None and "paths" not in pr.group(1)
            for job in re.findall(r"^  ([A-Za-z0-9_-]+):\s*$", text.split("\njobs:", 1)[1], re.M):
                found[job] = found.get(job, False) or unfiltered
        for name in g.REQUIRED_CHECKS:
            self.assertTrue(found.get(name), name)


class Negatives(unittest.TestCase):
    def setUp(self):
        self.rs = live(g.ruleset())

    def rule(self, rs, kind):
        return next(r for r in rs["rules"] if r["type"] == kind)

    def test_nothing(self):
        self.assertEqual(len(g.problems([])), 3 + len(g.REQUIRED_CHECKS))

    def test_not_active(self):
        for mode in ("evaluate", "disabled"):
            self.assertTrue(g.problems([live(self.rs, enforcement=mode)]))

    def test_tag_target(self):
        self.assertTrue(g.problems([live(self.rs, target="tag")]))

    def test_bypass_hidden_or_present(self):
        hidden = live(self.rs)
        del hidden["bypass_actors"]
        self.assertIn("bypass list not visible", g.problems([hidden])[0])
        open_ = live(self.rs, bypass_actors=[{"actor_type": "RepositoryRole", "actor_id": 5}])
        self.assertIn("allows bypass", g.problems([open_])[0])

    def test_ref_conditions(self):
        for names in ({"include": ["refs/heads/dev"], "exclude": []},
                      {"include": ["~DEFAULT_BRANCH"], "exclude": ["refs/heads/main"]},
                      {"include": ["refs/heads/ma*"], "exclude": []}, {}):
            rs = live(self.rs, conditions={"ref_name": names})
            self.assertTrue(g.problems([rs]), names)

    def test_weak_pull_request_rule(self):
        for key, value in (("required_approving_review_count", 0),
                           ("dismiss_stale_reviews_on_push", False),
                           ("require_last_push_approval", False)):
            rs = live(self.rs)
            self.rule(rs, "pull_request")["parameters"][key] = value
            self.assertEqual(len(g.problems([rs])), 1, key)

    def test_check_from_other_app_or_missing(self):
        rs = live(self.rs)
        checks = self.rule(rs, "required_status_checks")["parameters"]["required_status_checks"]
        checks[0]["integration_id"] = 1
        del checks[1]["integration_id"]
        checks.pop()
        self.assertEqual(len(g.problems([rs])), 3)

    def test_missing_push_rules(self):
        rs = live(self.rs)
        rs["rules"] = [r for r in rs["rules"] if r["type"] not in ("deletion", "non_fast_forward")]
        self.assertEqual(len(g.problems([rs])), 2)

    def test_split_over_two_rulesets(self):
        a, b = live(self.rs), live(self.rs, id=2)
        a["rules"] = [r for r in a["rules"] if r["type"] != "required_status_checks"]
        b["rules"] = [r for r in b["rules"] if r["type"] == "required_status_checks"]
        self.assertEqual(g.problems([a, b]), [])
        del b["bypass_actors"]
        self.assertEqual(len(g.problems([a, b])), 1 + len(g.REQUIRED_CHECKS))


if __name__ == "__main__":
    unittest.main()
