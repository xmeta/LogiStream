from dataclasses import replace
import unittest
from unittest.mock import patch

from logistream.core.proof_tasks import Config, fingerprint, generate, oracle
from logistream.core.semantic_core import Snapshot
from reproduction import horn_linked_attempt_dev as dev


GOAL = ("ancestor", "a", "b")
P = ("parent", "a", "b")
MISSING = ("parent", "b", "a")
ORDERED = ((GOAL, (P,)), (GOAL, (MISSING,)))


def case(facts, rules, goal=GOAL, version=0):
    return dev.Case(Snapshot(version, frozenset(facts), rules), goal)


def plan(cap, *, rules=ORDERED, facts=(P,), paid=False):
    return dev.Trial((case((P,), ()), case((P, GOAL), ()),
                      case(facts, rules), case((P, GOAL), rules)), cap, paid)


class LinkedHornDevelopmentTests(unittest.TestCase):
    def test_raw_stage_tasks_keep_all_layers_and_pre_score_gates(self):
        source = generate("dev", 913071, Config(constants=8, depth=1, branch=1,
                                                distractors=0, negative=0.0))
        snap, goal = source.snapshot, source.query
        initial = snap.facts | {goal}
        tasks = (replace(source, snapshot=replace(snap, rules=())),
                 replace(source, snapshot=replace(snap, rules=(), facts=initial)),
                 source, replace(source, snapshot=replace(snap, facts=initial)))
        trial = dev.Trial.from_stage_tasks(tasks, 100, paid_abstention=True)
        for task, q in zip(tasks, trial.cases, strict=True):
            self.assertIs(q.snapshot, task.snapshot)
            self.assertIs(q.goal, task.query)

        with patch.object(dev, "run_fixed_guidance_original",
                          wraps=dev.run_fixed_guidance_original) as guided:
            attempt = trial.start()
            rows = attempt.run()
        guided.assert_called_once()
        self.assertIs(guided.call_args.args[0], source.snapshot)
        self.assertEqual(len(rows), 16)
        self.assertEqual(tuple(row.calls[0].route for row in rows[3::4]),
                         (dev.PRE_SCORE, dev.PRE_SCORE, dev.GUIDED, dev.PRE_SCORE))
        self.assertEqual(tuple(row.result.status for row in rows[3::4]),
                         ("NONDERIVED", "VERIFIED", "VERIFIED", "VERIFIED"))
        for row in rows[3::4]:
            self.assertLessEqual(row.used, trial.cap)
            self.assertGreater(row.result.check, 0)
        first, residual = rows[11].calls
        self.assertEqual((first.result.status, first.result.stop, first.result.score_calls),
                         ("UNKNOWN", "nonfinite scores", 1))
        self.assertGreater(first.result.score, 0)
        self.assertEqual((residual.route, residual.cap),
                         (dev.FALLBACK, trial.cap - first.result.used))

        short = dev.Trial.from_stage_tasks(tasks, 0).start()
        self.assertEqual([slot.status for slot in short.slots], ["NOT_STARTED"] * 16)
        self.assertEqual([row.result.status for row in short.run()], ["UNKNOWN"] * 16)
        with self.assertRaises(ValueError):
            dev.Trial.from_stage_tasks(tasks[1:], 100)

    def test_preregistered_four_layers_real_arms_and_guided_cut(self):
        trial = plan(80, facts=())
        with patch.object(dev, "run_horn_original_arm", wraps=dev.run_horn_original_arm) as direct, \
                patch.object(dev, "run_fixed_guidance_original",
                             wraps=dev.run_fixed_guidance_original) as guided:
            rows = trial.start().run()
        self.assertEqual(direct.call_count, 15)
        guided.assert_called_once_with(trial.cases[2].snapshot, GOAL, 80,
                                       fixed_scores=(0, 0), verify_negative=True)
        self.assertEqual(tuple(r.calls[0].route for r in rows),
                         ("whole", "cone", "suspended", dev.PRE_SCORE) * 2
                         + ("whole", "cone", "suspended", dev.GUIDED)
                         + ("whole", "cone", "suspended", dev.PRE_SCORE))
        for cell, expected in enumerate(("NONDERIVED", "VERIFIED", "NONDERIVED", "VERIFIED")):
            self.assertEqual([r.result.status for r in rows[cell * 4:cell * 4 + 4]], [expected] * 4)
        self.assertEqual(rows[11].result.certificate, frozenset({GOAL, P, MISSING}))
        self.assertGreater(rows[11].result.cut, 0)
        self.assertGreater(rows[11].result.check, 0)

    def test_plan_and_report_fail_closed_on_omission_or_reorder(self):
        trial = plan(60)
        a, b, c, d = trial.cases
        for missing_or_wrong in ((a, b, c), (b, a, c, d), (a, b, d, d)):
            with self.subTest(cases=missing_or_wrong), self.assertRaises(ValueError):
                replace(trial, cases=missing_or_wrong)
        live = trial.start()
        rows = live.run()
        for bad in (rows[:-4], rows[:-1] + (rows[0],), rows[4:] + rows[:4]):
            with self.assertRaises(ValueError):
                live.verify(bad)

    def test_prebound_slots_survive_failure_during_real_residual_fallback(self):
        attempt = plan(20, paid=True).start()
        planned = attempt.slots
        self.assertEqual(tuple((s.case.layer, s.arm) for s in planned),
                         tuple((layer, arm) for layer in dev.LAYERS for arm in dev.ARMS))
        self.assertEqual(len({s.binding for s in planned}), 16)
        self.assertTrue(all(s.status == "NOT_STARTED" and not s.calls for s in planned))
        direct = dev.run_horn_original_arm

        def interrupt(q, cap, *, mode):
            if cap == 2 and mode == "whole":
                raise RuntimeError("interrupted fallback")
            return direct(q, cap, mode=mode)

        with patch.object(dev, "run_horn_original_arm", side_effect=interrupt):
            with self.assertRaisesRegex(RuntimeError, "interrupted fallback"):
                attempt.run()
        slots = attempt.slots
        self.assertEqual([s.binding for s in slots], [s.binding for s in planned])
        self.assertEqual([s.status for s in slots],
                         ["NONDERIVED"] * 4 + ["VERIFIED"] * 5
                         + ["UNKNOWN", "VERIFIED", "EXCEPTION"] + ["NOT_STARTED"] * 4)
        self.assertEqual(slots[9].calls[0].result.status, "UNKNOWN")
        first, = slots[11].calls
        self.assertEqual((first.result.stop, first.result.used), ("nonfinite scores", 18))
        self.assertTrue(all(not s.calls for s in slots[12:]))
        # Even a complete copy with the same token cannot fill an aborted run.
        sibling = replace(attempt)
        complete = sibling.run()
        sibling.verify(complete)
        self.assertEqual([s.binding for s in slots], [r.binding for r in complete])
        self.assertEqual([s.status for s in sibling.slots], [r.result.status for r in complete])
        with self.assertRaisesRegex(ValueError, "no captured"):
            attempt.verify(complete)
        with self.assertRaisesRegex(ValueError, "already launched"):
            attempt.run()

    def test_interrupt_before_publication_keeps_prefix_and_unresolved_slot(self):
        attempt = plan(20, paid=True).start()
        original = dev.replace
        count = 0

        def interrupt(slot, **changes):
            nonlocal count
            if changes["status"] in ("VERIFIED", "NONDERIVED", "UNKNOWN"):
                count += 1
                if count == 8:
                    raise KeyboardInterrupt
            return original(slot, **changes)

        with patch.object(dev, "replace", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                attempt.run()
        self.assertEqual([s.status for s in attempt.slots],
                         ["NONDERIVED"] * 4 + ["VERIFIED"] * 3
                         + ["IN_PROGRESS"] + ["NOT_STARTED"] * 8)
        sibling = replace(attempt)
        with self.assertRaisesRegex(ValueError, "no captured"):
            attempt.verify(sibling.run())

    def test_parent_check_failure_is_not_a_verified_return(self):
        attempt = plan(80).start()
        with patch.object(dev, "check_original", side_effect=ValueError("audit failed")):
            with self.assertRaisesRegex(ValueError, "audit failed"):
                attempt.run()
        first, *remaining = attempt.slots
        self.assertEqual((first.status, first.calls[0].result.status), ("EXCEPTION", "NONDERIVED"))
        self.assertTrue(all(s.status == "NOT_STARTED" and not s.calls for s in remaining))

    def test_rule_order_changes_real_d_outcome_and_cannot_be_added_afterward(self):
        early, late = plan(14), plan(14, rules=ORDERED[::-1])
        e, l = early.cases[2], late.cases[2]
        self.assertEqual(fingerprint(e.snapshot, GOAL), fingerprint(l.snapshot, GOAL))
        attempt = early.start()
        rows = attempt.run()
        self.assertEqual(rows[10].result.status, "VERIFIED")
        # Same token, same label/corpus key and same goal, but the actual
        # reordered call was run under different original rule occurrences.
        wrong = attempt._call(l, "suspended", 14)
        self.assertEqual(wrong.result.status, "UNKNOWN")
        with self.assertRaises(ValueError):
            attempt.verify(rows[:10] + (replace(rows[10], calls=(wrong,)),) + rows[11:])

    def test_stale_trial_and_other_real_call_bindings_are_refused(self):
        trial = plan(80)
        prior, live = trial.start(), trial.start()
        old, rows = prior.run(), live.run()
        with self.assertRaises(ValueError):
            live.run()
        with self.assertRaises(ValueError):
            live.verify(old)
        for wrong in (
                prior._call(trial.cases[2], "whole", 80),
                live._call(case((P,), ORDERED, version=1), "whole", 80),
                live._call(case((P,), ORDERED, goal=MISSING), "whole", 80),
                live._call(trial.cases[2], "cone", 80),
                live._call(trial.cases[2], "whole", 79),
                replace(live, plan=plan(80, paid=True))._call(trial.cases[2], "whole", 80)):
            with self.subTest(route=wrong.route, cap=wrong.cap), self.assertRaises(ValueError):
                live.verify(rows[:8] + (replace(rows[8], calls=(wrong,)),) + rows[9:])

    def test_paid_abstention_has_real_spend_no_reset_or_omission(self):
        trial = plan(32, paid=True)
        attempt = trial.start()
        rows = attempt.run()
        row = rows[11]
        first, fallback = row.calls
        self.assertEqual((first.result.stop, first.result.used, fallback.cap,
                          fallback.result.status, row.result.certificate),
                         ("nonfinite scores", 18, 14, "UNKNOWN", None))
        self.assertGreater(first.result.score, 0)
        self.assertEqual(first.result.used + fallback.result.used, trial.cap)
        # Reset actually returns a proof; neither its launch cap nor omission
        # of the paid attempt is allowed in a comparable result.
        reset = attempt._call(trial.cases[2], dev.FALLBACK, trial.cap)
        self.assertEqual((reset.result.status, reset.result.used), ("VERIFIED", 15))
        for calls in ((first, reset), (first,), (reset,)):
            with self.assertRaises(ValueError):
                attempt.verify(rows[:11] + (replace(row, calls=calls),) + rows[12:])
        self.assertEqual(plan(33, paid=True).start().run()[11].result.status, "VERIFIED")
        self.assertEqual(len(plan(2, paid=True).start().run()[11].calls), 1)

    def test_same_checked_cut_without_a_score_callback_under_either_table(self):
        for paid in (False, True):
            row = plan(80, facts=(), paid=paid).start().run()[11]
            call, = row.calls
            r = call.result
            self.assertEqual((call.route, r.score_type_ticks, r.score, r.score_calls),
                             (dev.GUIDED, 2, 2, 0))
            self.assertEqual((r.status, r.stop, r.certificate, row.used),
                             ("NONDERIVED", "", frozenset({GOAL, P, MISSING}), 29))

    def test_one_irrelevant_fact_reverses_checked_negative_at_the_same_cap(self):
        # The query cone never changes. With b,c two legal rules compete
        # for a; with c,d the scorer first sees a, then b. All five heads
        # must still be scanned when checking the same two-atom cut.
        a, b, c, d = (("likes", "x", name) for name in "abcd")
        rules = ((GOAL, (MISSING,)), (a, (b,)), (a, (c,)), (b, (a,)), (c, (d,)))
        for facts, callbacks, zero, prefix, whole in (
                ((b, c), 1, 63, 39, 33),
                ((c, d), 2, 68, 32, 35)):
            for paid, required in ((False, zero), (True, prefix + whole)):
                for cap in sorted({67, required - 1, required}):
                    with self.subTest(facts=facts, paid=paid, cap=cap):
                        trial = plan(cap, rules=rules, facts=facts, paid=paid)
                        self.assertFalse(oracle(trial.cases[2].snapshot, GOAL))
                        attempt = trial.start()
                        rows = attempt.run()
                        attempt.verify(rows)
                        q = rows[8].calls[0].original
                        cut = frozenset({q.goal, q.rules[0][1][0]})
                        for direct in rows[8:11]:
                            self.assertEqual((direct.result.status, direct.result.certificate,
                                              direct.result.check), ("NONDERIVED", cut, 9))
                        row = rows[11]
                        first = row.calls[0].result
                        self.assertEqual(first.score_calls, 1 if paid else callbacks)
                        if paid:
                            _, fallback = row.calls
                            self.assertEqual((first.stop, first.used, fallback.route, fallback.cap),
                                             ("nonfinite scores", prefix, dev.FALLBACK, cap - prefix))
                        else:
                            self.assertEqual(len(row.calls), 1)
                        self.assertEqual(row.used, min(cap, required))
                        r = row.result
                        if cap < required:
                            self.assertEqual((r.status, r.stop, r.certificate),
                                             ("UNKNOWN", "check", None))
                        else:
                            expected = cut if paid else frozenset({GOAL, MISSING})
                            self.assertEqual((r.status, r.certificate, r.check),
                                             ("NONDERIVED", expected, 9))

    def test_partial_charges_are_not_calls_or_paid_abstentions(self):
        # Stop inside table type checks, then inside the first lookup precharge.
        for cap, types, total in ((1, 1, 1), (17, 2, 7)):
            row = plan(cap, paid=True).start().run()[11]
            call, = row.calls
            r = call.result
            self.assertEqual((r.score_type_ticks, r.score, r.score_calls, r.stop, row.used),
                             (types, total, 0, "score", cap))
        attempt = plan(80, paid=True).start()
        rows = attempt.run()
        row = rows[11]
        first, fallback = row.calls
        r = first.result
        self.assertEqual((r.score_type_ticks, r.score, r.score_calls, r.stop, r.used),
                         (2, 8, 1, "nonfinite scores", 18))
        self.assertEqual((fallback.route, row.result.status, row.result.used, row.used),
                         (dev.FALLBACK, "VERIFIED", 15, 33))
        for count in (0, True):
            edited = replace(first, result=replace(r, score_calls=count))
            with self.assertRaises(ValueError):
                attempt.verify(rows[:11] + (replace(row, calls=(edited, fallback)),) + rows[12:])

    def test_callback_entries_not_candidates_and_captured_counts_are_bound(self):
        # Two ready candidates on the first callback and one on the second.
        rules = ((MISSING, (P,)), (GOAL, (P,)))
        attempt = plan(80, rules=rules).start()
        rows = attempt.run()
        row = rows[11]
        call, = row.calls
        self.assertEqual((row.result.score_calls, row.result.score_type_ticks), (2, 2))
        for edited in (replace(row.result, score_calls=1),
                       replace(row.result, score_type_ticks=1)):
            with self.assertRaises(ValueError):
                attempt.verify(rows[:11] + (replace(row, calls=(replace(
                    call, result=edited),)),) + rows[12:])

    def test_cap_reset_rejected_even_when_status_cost_and_evidence_match(self):
        attempt = plan(80, paid=True).start()
        rows = attempt.run()
        row = rows[11]
        first, residual = row.calls
        reset = attempt._call(attempt.plan.cases[2], dev.FALLBACK, 80)
        self.assertEqual(reset.result, residual.result)
        self.assertLess(first.result.used + reset.result.used, 80)
        with self.assertRaises(ValueError):
            attempt.verify(rows[:11] + (replace(row, calls=(first, reset)),) + rows[12:])

    def test_equal_actual_outcome_cannot_hide_reordered_launch_argument(self):
        trial = plan(80, facts=())
        c = trial.cases[2]
        original = dev.adapt(dev.SimpleNamespace(snapshot=c.snapshot, query=c.goal))
        reversed_input = replace(original, rules=original.rules[::-1])
        expected = dev.run_horn_original_arm(original, 80, mode="whole")
        shifted = dev.run_horn_original_arm(reversed_input, 80, mode="whole")
        self.assertNotEqual(original, reversed_input)
        self.assertEqual(expected.status, "NONDERIVED")
        self.assertEqual(expected, shifted)
        with patch.object(dev, "adapt", return_value=reversed_input), patch.object(
                dev, "run_horn_original_arm", wraps=dev.run_horn_original_arm) as launch:
            with self.assertRaisesRegex(ValueError, "launch conversion"):
                trial.start()._call(c, "whole", 80)
            launch.assert_not_called()

    def test_evidence_replayed_independently_for_invalid_id_and_status_flip(self):
        attempt = plan(80).start()
        rows = attempt.run()
        row, = rows[8:9]
        original, = row.calls
        for result in (replace(original.result, certificate=(999,)),
                       replace(original.result, status="NONDERIVED",
                               certificate=frozenset({original.original.goal}))):
            with self.subTest(result=result), patch.object(
                    dev, "check_original", wraps=dev.check_original) as checker:
                with self.assertRaisesRegex(ValueError, "does not replay"):
                    attempt.verify(rows[:8] + (replace(row, calls=(replace(
                        original, result=result),)),) + rows[9:])
                replay_input, _, _, replay_cap = checker.call_args.args
                self.assertEqual(replay_input, original.original)
                self.assertIsNot(replay_input, original.original)
                self.assertEqual(replay_cap, original.result.check)

    def test_valid_but_different_local_result_does_not_match_captured_return(self):
        attempt = plan(80, rules=ORDERED[:1] * 2).start()
        rows = attempt.run()
        row = rows[8]
        call, = row.calls
        self.assertEqual(call.result.certificate, (0,))
        alternate = replace(call.result, certificate=(1,))
        # This proof really is valid with the same checker cost. Reject
        # because the local arm did not produce it, not for invalid logic.
        self.assertEqual(dev.check_original(call.original, True, (1,), alternate.check),
                         ("VERIFIED", alternate.check))
        with self.assertRaisesRegex(ValueError, "captured local call"):
            attempt.verify(rows[:8] + (replace(row, calls=(replace(
                call, result=alternate),)),) + rows[9:])
        # Value-identical valid copies do not retain producer provenance.
        attempt.verify(rows[:8] + (replace(row, calls=(replace(
            call, result=replace(call.result)),)),) + rows[9:])

    def test_guided_symbolic_negative_is_rechecked(self):
        attempt = plan(80, facts=()).start()
        rows = attempt.run()
        row = rows[11]
        call, = row.calls
        self.assertEqual(call.result.status, "NONDERIVED")
        with patch.object(dev, "check_original_symbolic_cut",
                          wraps=dev.check_original_symbolic_cut) as checker:
            with self.assertRaisesRegex(ValueError, "does not replay"):
                attempt.verify(rows[:11] + (replace(row, calls=(replace(
                    call, result=replace(call.result, certificate=frozenset({GOAL}))),)),)
                    + rows[12:])
            self.assertIs(checker.call_args.args[0].rules, attempt.plan.cases[2].snapshot.rules)


class GeneratedTableDevelopmentTests(unittest.TestCase):
    def test_crossed_generated_reply_is_rejected_before_either_search(self):
        rules = ((GOAL, (P,)), (MISSING, (P,)))
        q = case((P,), rules)
        reversed_q = case((P,), rules[::-1])
        self.assertEqual(fingerprint(q.snapshot, GOAL), fingerprint(reversed_q.snapshot, GOAL))
        real = dev._generate_table
        fresh = dev.run_generated_attempt(q, 80, profile="after")
        self.assertEqual((fresh.route, fresh.status, fresh.certificate),
                         (dev.GUIDED, "VERIFIED", (0,)))

        # Every producer emits the very same finite (0, 0). Vary one field
        # at a time, retaining the parent's real charge for both entries.
        for field, value in (
                ("case", reversed_q),
                ("case", case((P,), rules, goal=MISSING)),
                ("case", case((P,), rules, version=1)),
                ("case", case((P, MISSING), rules)),
                ("cap", 79), ("profile", "before"), ("token", "b" * 64),
                ("case", case((P,), rules, version=10**4500)), ("cap", 10**4500)):
            def cross(case, cap, profile, token, pay):
                args = dict(case=case, cap=cap, profile=profile, token=token, pay=pay)
                args[field] = value
                return real(**args)

            with self.subTest(field=field, value=value), \
                    patch.object(dev, "token_hex", return_value="a" * 64), \
                    patch.object(dev, "_generate_table", side_effect=cross), \
                    patch.object(dev, "run_fixed_guidance_original") as guided, \
                    patch.object(dev, "run_horn_original_arm") as direct:
                row = dev.run_generated_attempt(q, 80, profile="after")
                guided.assert_not_called()
                direct.assert_not_called()
                self.assertEqual((row.generation, row.status, row.stop),
                                 ("PRODUCED", "UNKNOWN", "generation:unbound table"))
                self.assertEqual((row.route, row.adapter_status), ("NOT_STARTED", "NOT_STARTED"))
                self.assertEqual((row.table_opened, row.score_calls, row.certificate),
                                 (False, 0, None))
                self.assertEqual((row.used, dict(row.costs)["generation"]), (6, 3))

    def test_wide_version_and_cap_preserve_results_and_distinct_bindings(self):
        wide = 10**4500
        reference = dev.run_generated_attempt(case((P,), ORDERED), 80, profile="after")
        pairs = ((0, 80), (wide, 80), (0, wide), (wide, wide),
                 (wide + 1, wide), (wide, wide + 1), (0, 0))
        bindings = set()
        for version, cap in pairs:
            q = case((P,), ORDERED, version=version)
            bindings.add(dev._table_binding(q, cap, "after", "a" * 64))
            if cap:
                row = dev.run_generated_attempt(q, cap, profile="after")
                self.assertEqual(row, replace(reference, case=q, cap=cap))
        self.assertEqual(len(bindings), len(pairs))

    def test_zero_reads_distinguish_pre_score_from_generated_unopened_table(self):
        q = case((), ORDERED)
        with patch.object(dev, "run_fixed_guidance_original",
                          wraps=dev.run_fixed_guidance_original) as guided:
            before = dev.run_generated_attempt(q, 80, profile="before")
            after = dev.run_generated_attempt(q, 80, profile="after")
        guided.assert_not_called()
        self.assertEqual((before.status, after.status), ("NONDERIVED", "NONDERIVED"))
        self.assertEqual(before.certificate, frozenset({0, 1, 2}))
        self.assertEqual(before.certificate, after.certificate)
        self.assertEqual((before.generation, after.generation), ("NOT_STARTED", "PRODUCED"))
        for row in (before, after):
            self.assertIs(row.case, q)
            self.assertFalse(row.table_opened)
            self.assertEqual(row.score_calls, 0)
        self.assertEqual((before.route, after.route), (dev.PRE_SCORE, "direct_after_generation"))
        self.assertEqual(dict(after.costs)["generation"], 3)
        self.assertEqual(after.used - before.used, 3)

    def test_start_failure_and_success_keep_one_residual_budget_for_parent(self):
        q = case((P,), ORDERED)
        for profile, generation, route, cost, opened in (
                ("fail", "STARTED_FAILED", dev.FALLBACK, 1, False),
                ("after", "PRODUCED", dev.GUIDED, 3, True)):
            with self.subTest(profile=profile):
                reference = dev.run_generated_attempt(q, 80, profile=profile)
                self.assertEqual((reference.generation, reference.route), (generation, route))
                self.assertIs(reference.table_opened, opened)
                self.assertEqual(reference.score_calls, int(opened))
                self.assertEqual(dict(reference.costs)["generation"], cost)
                self.assertEqual((reference.status, reference.certificate), ("VERIFIED", (0,)))
                required = reference.used
                for cap, accepted in ((required - 1, False), (required, True)):
                    with patch.object(dev, "check_original", wraps=dev.check_original) as parent:
                        row = dev.run_generated_attempt(q, cap, profile=profile)
                    self.assertEqual(row.used, cap)
                    self.assertEqual(row.adapter_status, "VERIFIED")
                    self.assertEqual(row.generation, generation)
                    self.assertEqual(dict(row.costs)["generation"], cost)
                    parent.assert_called_once_with(dev._parent_query(q), True, (0,),
                                                   dict(row.costs)["parent_check"])
                    if accepted:
                        self.assertEqual((row.status, row.certificate), ("VERIFIED", (0,)))
                    else:
                        self.assertEqual((row.status, row.stop, row.certificate),
                                         ("UNKNOWN", "parent_check:UNKNOWN", None))

    def test_generation_or_idle_probe_stop_does_not_record_a_route(self):
        q = case((P,), ORDERED)
        for cap, state, stop in (
                (3, "NOT_STARTED", "generation"),
                (4, "STARTED_STOPPED", "generation"),
                (5, "STARTED_STOPPED", "generation"),
                (6, "PRODUCED", "eligibility"),
                (7, "PRODUCED", "eligibility")):
            with self.subTest(cap=cap):
                with patch.object(dev, "run_horn_original_arm",
                                  wraps=dev.run_horn_original_arm) as whole, \
                        patch.object(dev, "run_fixed_guidance_original",
                                     wraps=dev.run_fixed_guidance_original) as guided:
                    row = dev.run_generated_attempt(q, cap, profile="after")
                whole.assert_not_called()
                guided.assert_not_called()
                self.assertEqual((row.generation, row.status, row.stop),
                                 (state, "UNKNOWN", stop))
                self.assertEqual((row.route, row.adapter_status), ("NOT_STARTED", "NOT_STARTED"))
                self.assertFalse(row.table_opened)
                self.assertIsNone(row.certificate)
                self.assertEqual(row.used, cap)
                self.assertEqual(dict(row.costs)["adapter"], 0)

        # One more tick decides the route and enters the adapter at cap zero.
        with patch.object(dev, "run_horn_original_arm", wraps=dev.run_horn_original_arm) as whole, \
                patch.object(dev, "run_fixed_guidance_original",
                             wraps=dev.run_fixed_guidance_original) as guided:
            row = dev.run_generated_attempt(q, 8, profile="after")
        whole.assert_not_called()
        guided.assert_called_once_with(q.snapshot, q.goal, 0, fixed_scores=(0, 0),
                                       verify_negative=True)
        self.assertEqual((row.route, row.adapter_status, row.status), (dev.GUIDED, "UNKNOWN", "UNKNOWN"))
        self.assertEqual((row.table_opened, row.score_calls), (True, 0))
        self.assertIsNone(row.certificate)
        self.assertEqual(dict(row.costs)["adapter"], 0)

    def test_parent_rejects_cut_certified_against_an_incomplete_adapter_input(self):
        tail = ("parent", "d", "a")
        ready_decoy = ("ancestor", "d", "a")
        rules = ((GOAL, (MISSING,)), (MISSING, (tail,)), (ready_decoy, (P,)))
        positive, negative = case((P, tail), rules), case((P,), rules)
        cap = 100
        for q, sign, status in ((positive, True, "VERIFIED"), (negative, False, "NONDERIVED")):
            with self.subTest(sign=sign), patch.object(
                    dev, "check_original", wraps=dev.check_original) as parent:
                row = dev.run_generated_attempt(q, cap, profile="after")
                checked = dict(row.costs)["parent_check"]
                self.assertEqual((row.route, row.status), (dev.GUIDED, status))
                self.assertGreater(checked, 0)
                self.assertLessEqual(row.used, cap)
                parent.assert_called_once_with(dev._parent_query(q), sign, row.certificate,
                                               cap - (row.used - checked))

        # The omitted producer is inactive, so even the complete query is
        # truly negative. A matching status must not substitute for evidence.
        partial = case((P,), rules[:1] + rules[2:])
        guide = dev.run_fixed_guidance_original
        issued = []

        def incomplete_input(_, goal, budget, *, fixed_scores, verify_negative):
            answer = guide(partial.snapshot, goal, budget, fixed_scores=fixed_scores[:1] + fixed_scores[2:],
                           verify_negative=verify_negative)
            issued.append(answer)
            return answer

        with patch.object(dev, "run_fixed_guidance_original", side_effect=incomplete_input), \
                patch.object(dev, "check_original", wraps=dev.check_original) as parent, \
                patch.object(dev, "run_horn_original_arm") as direct:
            rejected = dev.run_generated_attempt(negative, cap, profile="after")

        direct.assert_not_called()
        answer, = issued
        self.assertEqual((answer.status, answer.certificate), ("NONDERIVED", frozenset({GOAL, MISSING})))
        original = dev._parent_query(negative)
        cut = frozenset({original.goal, original.rules[0][1][0]})
        costs = dict(rejected.costs)
        remainder = cap - (rejected.used - costs["parent_check"])
        self.assertEqual(dev.check_original(original, False, cut, remainder),
                         ("INVALID", costs["parent_check"]))
        parent.assert_called_once_with(original, False, cut, remainder)
        self.assertEqual((costs["generation"], costs["adapter"], costs["materialize"]),
                         (1 + len(rules), answer.used, len(cut)))
        self.assertGreater(costs["parent_check"], 0)
        self.assertLessEqual(rejected.used, cap)
        self.assertEqual((rejected.adapter_status, rejected.status, rejected.stop, rejected.certificate),
                         ("NONDERIVED", "UNKNOWN", "parent_check:INVALID", None))

    def test_guided_cut_is_rechecked_on_the_unsliced_original(self):
        decoy = ("ancestor", "b", "a")
        q = case((P,), ((GOAL, (MISSING,)), (decoy, (P,))))
        full = dev.run_generated_attempt(q, 80, profile="after")
        original = dev._parent_query(q)
        # Only goal and its missing premise are blocked, not the live decoy.
        cut = frozenset({original.goal, original.rules[0][1][0]})
        self.assertEqual((full.route, full.adapter_status, full.status, full.certificate),
                         (dev.GUIDED, "NONDERIVED", "NONDERIVED", cut))
        self.assertEqual(full.score_calls, 1)
        self.assertEqual(dict(full.costs)["materialize"], 2)
        with patch.object(dev, "check_original", wraps=dev.check_original) as parent:
            short = dev.run_generated_attempt(q, full.used - 1, profile="after")
        self.assertEqual((short.adapter_status, short.status, short.stop, short.certificate),
                         ("NONDERIVED", "UNKNOWN", "parent_check:UNKNOWN", None))
        parent.assert_called_once_with(original, False, cut, dict(full.costs)["parent_check"] - 1)
