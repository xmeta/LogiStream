"""#69 step 3: the decision rules, on made-up runs (no task is built, nothing is measured)."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from reproduction import neural_crossover_decide as D
from reproduction import neural_crossover_methods as M
from reproduction import neural_crossover_tasks as nc

SPLIT = "dev"
N = nc.PER_CONDITION[SPLIT]
NAMES = [n for n, _, _ in nc.conditions()]
REPS = 400


def run(method, r, ns, undecided=(), wrong=(), abnormal=None, unreached=(), prepare=0):
    """A run's record as neural_crossover_run writes it: ``ns`` per query, the queries in
    ``undecided`` UNKNOWN, those in ``wrong`` decided against the true answer."""
    rows = []
    for k in range(N):
        if k in unreached:
            continue
        gold = "VERIFIED" if k % 2 else "NONDERIVED"
        other = "NONDERIVED" if k % 2 else "VERIFIED"
        status = "UNKNOWN" if k in undecided else (other if k in wrong else gold)
        rows.append({"kind": "query", "index": k, "gold": gold, "status": status, "ns": ns,
                     "timeout": False, "false_acceptance": status not in ("UNKNOWN", gold)})
    return {"method": method, "round": r, "position": 0, "rows": rows, "abnormal": abnormal,
            "prepare_ns": prepare, "restart_ns": 0, "queries": N,
            "decided": sum(q["status"] != "UNKNOWN" for q in rows),
            "timeouts": 0, "over_limit": 0, "false_acceptances": sum(q["false_acceptance"] for q in rows),
            "unreached": len(unreached), "penalty_ns": D.QUERY_NS * len(unreached),
            "measured_query_ns": sum(q["ns"] for q in rows), "restarts": 0, "restart_failures": 0,
            "restart_unfinished": 0}


def rows(ns, special=None):
    """All 20 conditions; ``ns[method]`` per query; ``special[(cond, method, round)]`` replaces
    a run (as keyword arguments to ``run``)."""
    special = special or {}
    setting = {"schema": 1, "methods": sorted(M.METHODS), "rounds": 5, "limit": N, "seed": 0, "budget": 16}
    out = []
    for c in NAMES:
        base = nc.index_range(c, SPLIT).start
        runs = []
        for m in M.METHODS:
            for r in range(5):
                kw = {"ns": ns[m], **special.get((c, m, r), special.get((None, m, r), {}))}
                s = run(m, r, **kw)
                for q in s["rows"]:
                    q["index"] += base
                runs.append(s)
        out.append({"environment": {"e": 1}, "settings": setting, "condition": c,
                    "indices": list(nc.index_range(c, SPLIT)), "runs": runs})
    return out


FAST = {m: 10 ** 6 for m in M.METHODS}  # 1 ms everywhere


def with_guided(ns_guided, ns_other=10 ** 6):
    return {m: (ns_guided if m in D.GUIDED else ns_other) for m in M.METHODS}


def every(method, **kw):
    return {(None, method, r): kw for r in range(5)}


class Rules(unittest.TestCase):
    def test_much_slower_guided_methods_refute_h1(self):
        out = D.decide(rows(with_guided(10 ** 7)), seed=1, reps=REPS)
        self.assertEqual(out["H1"]["verdict"], "REFUTED")
        self.assertEqual(len(out["H1"]["inferior"]), 40)
        self.assertTrue(all(x["learning"] == "not established" for x in out["H1b"]))

    def test_faster_and_deciding_more_supports_h1(self):
        # the controls leave a fifth of the queries undecided; the guided ones decide all, in half
        # the time per query
        lost = set(range(0, N, 5))
        special = {**every("S-demand", undecided=lost), **every("S-cut", undecided=lost)}
        out = D.decide(rows(with_guided(5 * 10 ** 5), special), seed=1, reps=REPS)
        self.assertEqual(out["H1"]["verdict"], "SUPPORTED")
        self.assertEqual(len(out["H1"]["superior_to_both"]), 40)
        p = out["pairs"][0]["H1"][0]
        self.assertEqual((p["b"], p["c"]), (len(lost), 0))
        self.assertLess(p["ratio"][1], D.SUPERIOR_RATIO)

    def test_faster_alone_is_not_enough_at_200_problems(self):
        """With no discordant pairs, the decision-rate interval at n = 200 does not reach -1
        point, so no pair is superior; nor inferior: H1 stays UNRESOLVED."""
        out = D.decide(rows(with_guided(5 * 10 ** 5)), seed=1, reps=REPS)
        self.assertEqual(out["H1"]["verdict"], "UNRESOLVED")
        p = out["pairs"][0]["H1"][0]
        self.assertEqual(p["verdict"], "unresolved")
        self.assertLess(p["difference"][0], -D.MARGIN)

    def test_false_acceptance_of_a_control_invalidates_h1(self):
        special = {("C05", "S-cut", 2): {"wrong": {7}}}
        out = D.decide(rows(with_guided(10 ** 7), special), seed=1, reps=REPS)
        self.assertEqual(out["invalid"], ["S-cut"])
        self.assertEqual(out["H1"]["verdict"], "INVALID")

    def test_false_acceptance_of_a_guided_method_excludes_it_everywhere(self):
        special = {("G", "N-guided", 0): {"wrong": {3}}}
        out = D.decide(rows(with_guided(10 ** 7), special), seed=1, reps=REPS)
        self.assertEqual(out["invalid"], ["N-guided"])
        self.assertEqual(len(out["H1"]["excluded"]), 20)
        # the other 20 pairs are inferior, but an excluded pair is not, so H1 is not REFUTED
        self.assertEqual((out["H1"]["verdict"], len(out["H1"]["inferior"])), ("UNRESOLVED", 20))
        self.assertTrue(all(x["verdict"] == "excluded" for x in out["H1b"] if x["method"] == "N-guided"))
        # no comparison with an INVALID method carries a verdict that could be read off it
        for p in out["pairs"]:
            for x in p["H1"] + p["H1b"] + p["H2"]:
                if p["method"] == "N-guided":
                    self.assertEqual((x["verdict"], x["invalid"]), ("excluded", ["N-guided"]))
                    self.assertNotIn("ratio", x)

    def test_an_invalid_heuristic_or_rust_method_is_never_compared(self):
        special = {("C02", "H-order", 0): {"wrong": {4}}, ("C02", "S-rust", 0): {"wrong": {4}}}
        out = D.decide(rows(with_guided(10 ** 7), special), seed=1, reps=REPS)
        self.assertEqual(out["invalid"], ["H-order", "S-rust"])
        self.assertEqual(out["H1"]["verdict"], "REFUTED")
        self.assertEqual(out["H2"]["verdict"], "INVALID")
        for p in out["pairs"]:
            self.assertEqual(p["H2"][0]["verdict"], "excluded")
            if p["method"] == "N-guided":
                self.assertEqual(p["H1b"][0]["verdict"], "excluded")
        self.assertTrue(all(x["verdict"] == "excluded" for x in out["H1b"] if x["method"] == "N-guided"))

    def test_a_missing_control_is_never_beaten(self):
        lost = set(range(0, N, 5))
        special = {**every("S-demand", undecided=lost), **every("S-cut", undecided=lost)}
        for r in (1, 4):  # two abnormal runs of S-demand on C03
            special[("C03", "S-demand", r)] = {"undecided": lost, "abnormal": "run timeout"}
        out = D.decide(rows(with_guided(5 * 10 ** 5), special), seed=1, reps=REPS)
        c03 = [p for p in out["pairs"] if p["condition"] == "C03"]
        self.assertTrue(all(p["H1"][0]["verdict"] == "missing" for p in c03))
        self.assertNotIn(("N-guided", "C03"), [tuple(x) for x in out["H1"]["superior_to_both"]])
        self.assertEqual(out["H1"]["verdict"], "SUPPORTED")  # the other 38 pairs
        self.assertEqual(len(out["H1"]["superior_to_both"]), 38)

    def test_one_abnormal_run_is_not_missing(self):
        special = {("C03", "S-demand", 1): {"abnormal": "exit -9", "unreached": set(range(150, N))}}
        out = D.decide(rows(with_guided(10 ** 7), special), seed=1, reps=REPS)
        s = out["conditions"]["C03"]["S-demand"]
        self.assertEqual((s["missing"], s["abnormal_runs"], s["events"]["unreached"]), (False, 1, 50))
        self.assertEqual(out["H1"]["verdict"], "REFUTED")

    def test_deciding_nothing(self):
        none = set(range(N))
        out = D.decide(rows(FAST, every("N-guided", undecided=none)), seed=1, reps=REPS)
        p = next(x for x in out["pairs"] if x["method"] == "N-guided")["H1"][0]
        self.assertEqual((p["verdict"], p["reason"]), ("inferior", "the guided method decided nothing"))
        both = {**every("N-guided", undecided=none), **every("S-demand", undecided=none)}
        out = D.decide(rows(FAST, both), seed=1, reps=REPS)
        p = next(x for x in out["pairs"] if x["method"] == "N-guided")["H1"][0]
        self.assertEqual(p["verdict"], "unresolved")
        # a control that decides nothing: the ratio is 0, the decision rate decides
        out = D.decide(rows(FAST, every("S-demand", undecided=none)), seed=1, reps=REPS)
        p = next(x for x in out["pairs"] if x["method"] == "N-guided")["H1"][0]
        self.assertEqual((p["ratio_point"], p["ratio"], p["verdict"]), (0.0, (0.0, 0.0), "superior"))

    def test_time_adds_preparation_and_the_unreached_penalty(self):
        special = {("C00", "S-cut", r): {"prepare": 10 ** 9, "abnormal": "exit 1" if r == 0 else None,
                                         "unreached": {0} if r == 0 else ()} for r in range(5)}
        out = D.decide(rows(FAST, special), seed=1, reps=REPS)
        s = out["conditions"]["C00"]["S-cut"]
        # query 0 is unreached in one round only: its median stays 1 ms
        self.assertEqual(s["prepare_ns"], 10 ** 9)
        self.assertAlmostEqual(s["ms_per_decided"], (1e9 + N * 1e6) / N / 1e6)

    def test_seed_fixes_the_result(self):
        r = rows(with_guided(10 ** 7))
        a, b = D.decide(r, seed=7, reps=REPS), D.decide(copy.deepcopy(r), seed=7, reps=REPS)
        self.assertEqual(json.dumps(D._finite(a), sort_keys=True), json.dumps(D._finite(b), sort_keys=True))


class Load(unittest.TestCase):
    def file(self, rs):
        path = Path(tempfile.mkdtemp()) / "runs.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rs), encoding="utf-8")
        return path

    def test_accepts_a_complete_record(self):
        rs, digest = D.load(self.file(rows(FAST)), SPLIT)
        self.assertEqual((len(rs), len(digest)), (20, 64))

    def test_accepts_a_recorded_restart(self):
        rs = rows(FAST)
        s = rs[0]["runs"][0]
        s["rows"] += [{"kind": "restart_start", "index": 0}, {"kind": "restart", "index": 0, "ns": 5}]
        s.update(restart_ns=5, restarts=1)
        D.load(self.file(rs), SPLIT)

    def test_refuses_incomplete_or_inconsistent_records(self):
        good = rows(FAST)

        def broken(f):
            rs = copy.deepcopy(good)
            f(rs)
            return rs

        def first_run(rs):
            return rs[0]["runs"][0]
        cases = {
            "a condition missing": lambda rs: rs.pop(),
            "four rounds": lambda rs: [r["settings"].update(rounds=4) for r in rs],
            "fewer problems": lambda rs: [r["settings"].update(limit=100) for r in rs],
            "a method missing": lambda rs: [r["settings"].update(methods=sorted(M.METHODS)[1:]) for r in rs],
            "other indices": lambda rs: rs[3].update(indices=rs[3]["indices"][1:] + [99999]),
            "a run missing": lambda rs: rs[0]["runs"].pop(),
            "normal end, query missing": lambda rs: first_run(rs)["rows"].pop(),
            "decided miscounted": lambda rs: first_run(rs).update(decided=1),
            "false acceptance hidden": lambda rs: first_run(rs)["rows"][0].update(
                status="VERIFIED" if first_run(rs)["rows"][0]["gold"] == "NONDERIVED" else "NONDERIVED"),
            "penalty miscounted": lambda rs: first_run(rs).update(penalty_ns=5),
            "unfinished restart": lambda rs: first_run(rs).update(restart_unfinished=1),
            "two environments": lambda rs: rs[5].update(environment={"e": 2}),
            "two true answers": lambda rs: [q.update(gold="VERIFIED" if q["gold"] == "NONDERIVED" else "NONDERIVED",
                                                     status="VERIFIED" if q["gold"] == "NONDERIVED" else "NONDERIVED")
                                            for q in rs[0]["runs"][3]["rows"][:1]],
            "negative time": lambda rs: first_run(rs)["rows"][0].update(ns=-1),
            "fractional time": lambda rs: first_run(rs)["rows"][0].update(ns=1.5),
            "a flag that is not a bool": lambda rs: first_run(rs)["rows"][0].update(timeout=0),
            "interrupted but decided": lambda rs: (first_run(rs)["rows"][0].update(timeout=True),
                                                    first_run(rs).update(timeouts=1)),
            "late but decided": lambda rs: (first_run(rs)["rows"][0].update(over_limit=True),
                                             first_run(rs).update(over_limit=1)),
            "measured time miscounted": lambda rs: first_run(rs).update(measured_query_ns=1),
            "preparation not a count": lambda rs: first_run(rs).update(prepare_ns=None),
            "restart time without a restart": lambda rs: first_run(rs).update(restart_ns=7),
            "restart miscounted": lambda rs: (first_run(rs)["rows"].append({"kind": "restart_start", "index": 0}),
                                              first_run(rs)["rows"].append({"kind": "restart", "index": 0, "ns": 5}),
                                              first_run(rs).update(restart_ns=5)),
            "restart started, never ended": lambda rs: first_run(rs)["rows"].append(
                {"kind": "restart_start", "index": 0}),
        }
        for name, f in cases.items():
            with self.assertRaises(D.Refused, msg=name):
                D.load(self.file(broken(f)), SPLIT)

    def test_the_command_writes_finite_json(self):
        path = self.file(rows(FAST, every("N-guided", undecided=set(range(N)))))
        out = path.parent / "decision.json"
        D.main([str(path), "--split", "dev", "--seed", "3", "--reps", "200", "--out", str(out)])
        doc = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(doc["seed"], 3)
        self.assertIsNone(doc["conditions"]["C00"]["N-guided"]["ms_per_decided"])
        with self.assertRaises(SystemExit):
            D.main([str(path), "--split", "test", "--seed", "3", "--out", str(out)])
        with self.assertRaises(SystemExit):
            D.main([str(path), "--split", "dev", "--seed", "3", "--reps", "0", "--out", str(out)])


if __name__ == "__main__":
    unittest.main()
