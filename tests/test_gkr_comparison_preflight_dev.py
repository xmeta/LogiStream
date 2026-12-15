from dataclasses import replace
from datetime import date
import unittest
from unittest.mock import ANY, patch

from reproduction import gkr_comparison_preflight_dev as pre


class ComparisonPreflight(unittest.TestCase):
    def test_lanes_match_but_admission_is_not_granted(self):
        report = pre.inspect()
        self.assertEqual(set(report["lanes"]), {"direct", "full", "limited", "lazy"})
        for lane in report["lanes"].values():
            self.assertEqual(lane, {
                "requests": 20, "operations": 25, "full_answers_match": True,
            })
        self.assertEqual(len(report["source_sha256"]), 6)
        self.assertTrue(all(len(digest) == 64 for digest in report["source_sha256"].values()))
        phase = {row["phase"]: row["status"] for row in report["phases"]}
        self.assertEqual(phase["historical_reads"], "PARTIAL")
        self.assertEqual(phase["evict_and_reread"], "MISSING")
        self.assertEqual(report["benchmark"]["admission"], "NO_GO")
        self.assertFalse(report["benchmark"]["equal_resource_budget_established"])
        self.assertIsNone(report["benchmark"]["timing"])
        self.assertIsNone(report["benchmark"]["peak_rss"])
        self.assertEqual(report["benchmark"]["evaluation_rows"], 0)

    def test_changed_provenance_or_attempt_identity_fails_closed(self):
        run = pre.attempts.run

        def corrupt_answer(route):
            data = run(route)
            if route == "lazy":
                read = next(row for row in data["committed"] if row["kind"] == "read")
                read["detail"]["answer"]["sources"] = ("wrong-source",)
            return data

        with patch.object(pre.attempts, "run", side_effect=corrupt_answer):
            with self.assertRaisesRegex(ValueError, "full recomputation"):
                pre.inspect()

        def corrupt_attempt(route):
            data = run(route)
            if route == "limited":
                data["attempts"][0]["attempt"] = 2
            return data

        with patch.object(pre.attempts, "run", side_effect=corrupt_attempt):
            with self.assertRaisesRegex(ValueError, "attempt accounting"):
                pre.inspect()

    def test_all_lanes_cannot_agree_on_stale_ids_or_wrong_schedule(self):
        run = pre.attempts.run

        def stale(route):
            return dict(run(route), input_sha256="0" * 64)

        def unexpected_control(route):
            return dict(run(route), fault_sha256="f" * 64)

        def wrong_generation(route):
            data = run(route)
            data["committed"][0]["generation"] = 2
            return data

        def wrong_committed_attempt(route):
            data = run(route)
            data["committed"][0]["attempt"] = 9
            return data

        for mutant, message in (
            (stale, "fixed input or no-fault identity"),
            (unexpected_control, "fixed input or no-fault identity"),
            (wrong_generation, "fixed committed schedule or attempt"),
            (wrong_committed_attempt, "fixed committed schedule or attempt"),
        ):
            with self.subTest(mutant=mutant), patch.object(pre.attempts, "run", side_effect=mutant):
                with self.assertRaisesRegex(ValueError, message):
                    pre.inspect()

    def test_reordered_equal_unknowns_do_not_pass_fixed_preflight(self):
        original = pre.attempts.run("direct")
        commands = list(pre.attempts._plan())
        i = commands.index(("read", ("A", 2, 5)))
        j = commands.index(("read", ("B", 2, 5)))
        first, second = (original["committed"][k]["detail"]["answer"] for k in (i, j))
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "UNKNOWN")
        commands[i], commands[j] = commands[j], commands[i]
        with patch.object(pre.attempts, "_plan", side_effect=lambda: iter(commands)):
            reordered = pre.attempts.run("direct")
            self.assertEqual(reordered["committed"], original["committed"])
            with self.assertRaisesRegex(ValueError, "fixed input or no-fault identity"):
                pre.inspect()

    def test_post_plan_swap_of_equal_unknowns_including_hits_is_rejected(self):
        read = pre.routes._Replay.read

        def swap(replay, person, valid, known):
            if replay.route == arm and (valid, known) == (2, 5):
                person = {"A": "B", "B": "A"}.get(person, person)
            return read(replay, person, valid, known)

        # Unlike a reordered plan, dispatch can change without changing either digest.
        for arm, path in (("direct", "direct"), ("full", "hit"),
                          ("limited", "hit"), ("lazy", "miss")):
            with self.subTest(arm=arm):
                a, b = pre.attempts.run(arm)["committed"][20:22]
                self.assertEqual(a["detail"], b["detail"])
                self.assertEqual(a["detail"]["answer"]["status"], "UNKNOWN")
                self.assertEqual(a["detail"]["path"], path)
                with patch.object(pre.routes._Replay, "read", swap):
                    with self.assertRaisesRegex(ValueError, "fixed read dispatch"):
                        pre.inspect()

    def test_unchanged_answer_cannot_hide_a_shifted_knowledge_date(self):
        build = pre.routes._query
        dispatch = pre.routes._Replay._read
        # C is unchanged, including its sources, on both knowledge dates.
        current, stale = build("C", 2, 2), build("C", 2, 1)

        def shift_before(*args):
            query = build(*args)
            return stale if query == current else query

        def shift_after(replay, query, valid):
            return dispatch(replay, stale if query == current else query, valid)

        with patch.object(pre.routes, "_query", shift_before):
            with self.assertRaisesRegex(ValueError, "fixed read dispatch"):
                pre.inspect()
        with patch.object(pre.routes._Replay, "_read", shift_after):
            with self.assertRaisesRegex(ValueError, "fixed read evaluation"):
                pre.inspect()

    def test_cache_hit_requires_exactly_one_dispatch(self):
        read = pre.routes._Replay.read

        def altered(replay, person, valid, known):
            if replay.route == "full" and (person, valid, known) == ("B", 2, 5):
                if skip:
                    return replay.state[2][person].copy()
                read(replay, person, valid, known)
            return read(replay, person, valid, known)

        for skip, reason in ((True, "trace"), (False, "dispatch")):
            with self.subTest(skip=skip), patch.object(pre.routes._Replay, "read", altered):
                with self.assertRaisesRegex(ValueError, "fixed read " + reason):
                    pre.inspect()

    def test_fault_must_interrupt_one_dispatch_without_logging_a_read(self):
        read = pre.routes._Replay.read
        fault = (20, "A")
        clean = pre.attempts.run("direct", fault=fault)
        rows = [row for row in clean["attempts"] if row["operation"] == 20]
        self.assertEqual([(r["outcome"], r["observe_started"], r["observe_returned"])
                          for r in rows], [("injected_observe_failure", 1, 0), ("committed", 1, 1)])

        def altered(replay, *args):
            nonlocal first
            if not first or args != ("A", 2, 5):
                return read(replay, *args)
            first = False  # leave the retry untouched
            if mode == "bypass":
                return pre.routes.observe(replay.state[1], pre.routes._query(*args))
            if mode == "fabricate":
                raise pre.attempts._InjectedObserveError
            try:
                return read(replay, *args)
            except pre.attempts._InjectedObserveError:
                replay.trace[-1]["reads"].append(("A", "direct"))
                raise

        for mode, reason in (("bypass", "evaluation"), ("fabricate", "failure"),
                             ("append", "failure")):
            first = True
            with self.subTest(mode=mode), patch.object(pre.routes._Replay, "read", altered):
                with self.assertRaisesRegex(ValueError, "fixed read " + reason):
                    pre.attempts.run("direct", fault=fault)

    def test_only_this_attempts_injected_instance_can_trigger_retry(self):
        observe = pre.routes.observe
        target = pre.routes._query("A", 2, 5)

        def external_failure(store, query):
            if query == target:
                raise foreign
            return observe(store, query)

        for arm, op in (("direct", 20), ("full", 19)):  # read and eager refresh
            planned = (op, "A")
            clean = pre.attempts.run(arm, fault=planned)
            self.assertEqual([(row["attempt"], row["outcome"]) for row in clean["attempts"]
                              if row["operation"] == op],
                             [(1, "injected_observe_failure"), (2, "committed")])
            for fault in (None, planned):  # first attempt or the legitimate retry
                foreign = pre.attempts._InjectedObserveError()
                with self.subTest(arm=arm, fault=fault), patch.object(
                        pre.routes, "observe", external_failure):
                    with self.assertRaises(pre.attempts._InjectedObserveError) as stopped:
                        pre.attempts.run(arm, fault=fault)
                    self.assertIs(stopped.exception, foreign)

    def test_lookalikes_are_rejected_before_dispatch_or_observe_comparison(self):
        comparisons = []

        class OtherDate(date):
            pass

        class IgnoresContext(pre.gkr.Query):
            def __eq__(self, other):
                comparisons.append(self)
                return self.entity == other.entity and self.t_known == other.t_known

        read, dispatch = pre.routes._Replay.read, pre.routes._Replay._read
        normal = pre.routes._query("C", 2, 2)
        view = normal.t_valid
        wrong_zone = IgnoresContext("C", "age", view, view, pre.gkr.Context("UTC+09:00"))

        def before(replay, *args):
            if args == ("C", 2, 2):
                return replay._read(candidate, valid)
            return read(replay, *args)

        def after(replay, query, valid):
            return dispatch(replay, candidate if query == normal else query, valid)

        for candidate, valid in (
            (normal, ANY), (normal, OtherDate(2025, 1, 2)),
            (wrong_zone, view),
            (replace(normal, context=pre.gkr.Context("UTC", calendar=ANY)), view),
            (replace(normal, context=pre.gkr.Context("UTC", leap_birthday=ANY)), view),
        ):
            for arm in ("full", "limited"):  # C at this point is a cache hit.
                with self.subTest(arm=arm, query=candidate, view=valid), patch.object(
                        pre.routes._Replay, "read", before):
                    with self.assertRaisesRegex(ValueError, "fixed read dispatch"):
                        pre.attempts.run(arm)
            if candidate is not normal:
                with self.subTest(query=candidate), patch.object(
                        pre.routes._Replay, "_read", after):
                    with self.assertRaisesRegex(ValueError, "fixed read evaluation"):
                        pre.attempts.run("direct")
        self.assertEqual(comparisons, [])

    def test_absent_fault_opportunity_still_has_wrong_control(self):
        run = pre.attempts.run
        clean = run("direct")
        armed = run("direct", fault=(0, "A"))
        self.assertEqual(clean["attempts"], armed["attempts"])
        self.assertEqual(clean["committed"], armed["committed"])
        with patch.object(pre.attempts, "run", side_effect=lambda route: run(route, fault=(0, "A"))):
            with self.assertRaisesRegex(ValueError, "fixed input or no-fault identity"):
                pre.inspect()

    def test_no_fault_counts_match_committed_evaluation_path(self):
        run = pre.attempts.run

        def corrupt(route, started, returned):
            data = run(route)
            data["attempts"][0].update(observe_started=started, observe_returned=returned)
            return data

        # Direct publish evaluates no subjects, so equality alone is insufficient.
        for started, returned in ((0, 2), (1, 1), (False, 0)):
            with self.subTest(counts=(started, returned)), patch.object(
                pre.attempts, "run", side_effect=lambda route: corrupt(route, started, returned),
            ):
                with self.assertRaisesRegex(ValueError, "no-fault observe counts"):
                    pre.inspect()
