"""Typed, finite #96 dev control. The expected text/IDs below are handwritten."""
from dataclasses import asdict, replace
from datetime import date, timedelta
from hashlib import sha256
import json
import unittest

from logistream.core import amc, gkr, gkr_replay
from reproduction import amc_condition_replay_dev as dev


D = date(2026, 1, 1)
KNOWN = D + timedelta(days=1)
A = gkr.Query("s", "response_a", D, KNOWN, dev.UTC)
B = replace(A, attribute="response_b")
C = replace(A, attribute="response_c")
F = (A, B)


def fact(rid, q, state, known=KNOWN):
    value, trust = state.value
    return gkr.Fact(rid, q.entity, known, q.context.tz, "same-report", trust,
                    q.attribute, value, q.t_valid, KNOWN, "DynamicObservation")


NO_RESPONSE, UNOBSERVED, WITHDRAWN = dev.Observation
R1 = fact("r1", A, NO_RESPONSE)
R2 = fact("r2", B, UNOBSERVED)
R3 = fact("r3", C, UNOBSERVED)
R4 = fact("r4", B, UNOBSERVED)
RAW = (R1, R2, R3, R4)
W2 = gkr.Retraction("w2", B.entity, KNOWN, dev.UTC.tz, "same-report", "Observed", "r2")
W4 = replace(W2, rid="w4", target="r4")
INTACT = ((A, NO_RESPONSE, ("r1",)), (B, UNOBSERVED, ("r2", "r4")))
PARTIAL = ((A, NO_RESPONSE, ("r1",)), (B, UNOBSERVED, ("w2", "r4")))
REMOVED = ((A, NO_RESPONSE, ("r1",)), (B, WITHDRAWN, ("w2", "w4")))


def restored(rows=RAW):
    store = gkr.Store()
    for row in rows:
        store.append(row)
    return store


def staged(store, expected, snapshot=None):
    snap = snapshot if snapshot is not None else gkr_replay.pin(store)
    origins = {r.rid: dev.origin(i, r) for i, r in enumerate(store.log, 1)}
    base = amc.BaseSnapshot.of(origins, len(store.log))
    manifest = amc.JobManifest("dev-observation", base.snapshot_id, base.watermark,
                               "condition-v1", "probe-v1", "equivalence-transform",
                               "periodic-light", 0, amc.Budget(100, 4096, 8))
    rows, items = [], []
    for i, (q, state, ids) in enumerate(expected):
        item_id = f"row-{i}"
        rows.append(dev.Row(item_id, q, state, tuple(origins[rid] for rid in ids)))
        items.append(amc.DerivedItem(item_id, amc.Tier.STRUCTURED, ids,
                                     amc.Guarantee.EQUIVALENCE, dev.PROFILE))
    candidate = amc.Candidate(manifest.digest(), tuple(items))
    # Declared structural cost only. This does not account for the replay.
    job = amc.Job(manifest).start(base).stage(candidate, amc.Usage(1, 1, len(items)))
    claims = dev.Claims(snap, candidate.digest(), dev.history_digest(origins.values()), tuple(rows))
    return snap, job, claims


def checked(s, snapshot, job, claims, budget=4, queries=F):
    validated = job.validate(amc.Usage(1, 1, 0))
    return dev.check(s, snapshot, queries, budget, validated, claims)


class ConditionalReplayTests(unittest.TestCase):
    def test_two_same_day_withdrawals_advance_the_history_not_the_date(self):
        s = restored()
        earlier = ()
        for batch, want in (((), INTACT), ((W2,), PARTIAL), ((W4,), REMOVED)):
            for r in batch:
                s.append(r)
            current = staged(s, want)
            for stale in earlier:
                self.assertEqual(checked(s, *stale), dev.HISTORY_UNKNOWN)
                self.assertEqual(checked(s, current[0], *stale[1:]), dev.MISMATCH)
            self.assertEqual(checked(s, *current), dev.MATCH)
            self.assertEqual(current[1].visible_items(), ())
            self.assertEqual(current[1].state, amc.State.STAGED)
            earlier += (current,)
        self.assertEqual(tuple(s.log), (*RAW, W2, W4))

        # A rebuilt old Store must use its own local pin and freshly bound claims.
        original = restored(RAW)
        self.assertEqual(checked(original, *earlier[0]), dev.HISTORY_UNKNOWN)
        self.assertEqual(checked(original, *staged(original, INTACT)), dev.MATCH)
        self.assertEqual(tuple(original.log), RAW)

    def test_active_reports_cannot_collapse_to_one_observation(self):
        s = restored()
        snap, job, claims = staged(s, INTACT)
        self.assertEqual(checked(s, snap, job, claims), dev.MATCH)
        # Both AMC items are Unknown. Keep the exact pin, conditions, origins
        # and candidate; change only the typed states of the live reports.
        self.assertEqual(tuple(i.epistemic for i in job.candidate.items), ("Unknown", "Unknown"))
        a, b = claims.rows
        for left, right in ((UNOBSERVED, UNOBSERVED), (NO_RESPONSE, NO_RESPONSE),
                            (UNOBSERVED, NO_RESPONSE)):
            with self.subTest(left=left, right=right):
                rows = (replace(a, observation=left), replace(b, observation=right))
                self.assertEqual(checked(s, snap, job, replace(claims, rows=rows)), dev.MISMATCH)

    def test_budget_abstention_is_not_withdrawn(self):
        s = restored((*RAW, W2, W4))
        args = staged(s, REMOVED)
        for budget in (0, 1, 2, 3):
            with self.subTest(budget=budget):
                self.assertEqual(checked(s, *args, budget), dev.REPLAY_UNKNOWN)
        self.assertEqual(checked(s, *args), dev.MATCH)
        self.assertIs(dev.REPLAY_UNKNOWN.verdict, amc.Verdict.UNKNOWN)
        self.assertIs(dev.HISTORY_UNKNOWN.verdict, amc.Verdict.UNKNOWN)
        self.assertNotEqual(dev.REPLAY_UNKNOWN.reason, dev.HISTORY_UNKNOWN.reason)
        self.assertEqual(checked(restored(), *args), dev.HISTORY_UNKNOWN)

    def test_origin_content_and_whole_history_not_only_ids(self):
        s = restored((*RAW, W2, W4))
        old = staged(s, REMOVED)
        # Swap one inactive record's content in a reconstructed history, keeping
        # every ID, ordinal, active projection and withdrawal record unchanged.
        changed = restored((R1, replace(R2, evidence="other-report"), R3, R4, W2, W4))
        new = staged(changed, REMOVED)
        self.assertEqual(old[1].base, new[1].base)
        self.assertEqual(old[1].candidate.canonical(), new[1].candidate.canonical())
        self.assertEqual(old[2].rows, new[2].rows)
        self.assertNotEqual(old[2].history_digest, new[2].history_digest)
        old_validated = old[1].validate(amc.Usage(1, 1, 0))
        self.assertIs(old_validated.state, amc.State.VALIDATED)
        self.assertEqual(dev.check(changed, old[0], F, 4, old_validated, old[2]),
                         dev.HISTORY_UNKNOWN)
        for stale in (old[2], replace(old[2], snapshot=new[0])):
            self.assertEqual(dev.check(changed, new[0], F, 4, old_validated, stale),
                             dev.MISMATCH)
        # Same validated job, not a receipt about its original provenance.
        # Fresh current claims must still pass the current replay, including budget.
        self.assertEqual(dev.check(changed, new[0], F, 4, old_validated, new[2]), dev.MATCH)
        self.assertEqual(dev.check(changed, new[0], F, 3, old_validated, new[2]),
                         dev.REPLAY_UNKNOWN)

        original = restored()
        old_live = staged(original, INTACT)
        edited = restored((R1, replace(R2, evidence="other-report"), R3, R4))
        newest = staged(edited, INTACT)
        self.assertEqual(old_live[1].candidate.digest(), newest[1].candidate.digest())
        rebound = replace(old_live[2], snapshot=newest[0], history_digest=newest[2].history_digest)
        self.assertEqual(checked(edited, newest[0], old_live[1], rebound), dev.MISMATCH)

    def test_json_escape_alias_cannot_rebind_active_or_withdrawn_evidence(self):
        # Distinct Python strings, but identical bytes for the ASCII JSON
        # encoding used by this profile. Only the first is Unicode scalar text.
        source = "report:\U0001f4c4"
        alias = "report:\ud83d\udcc4"
        self.assertNotEqual(source, alias)
        self.assertEqual(json.dumps(source), json.dumps(alias))
        for suffix, expected in (((), INTACT), ((W2,), PARTIAL)):
            with self.subTest(withdrawn=bool(suffix)):
                good = restored((R1, replace(R2, evidence=source), R3, R4, *suffix))
                snap, job, claims = staged(good, expected)
                self.assertEqual(checked(good, snap, job, claims), dev.MATCH)
                changed = restored((R1, replace(R2, evidence=alias), R3, R4, *suffix))
                current = gkr_replay.pin(changed)
                self.assertIsNotNone(current)
                self.assertNotEqual(snap.contents, current.contents)
                # Rebind only the pin: neither the candidate nor its claimed
                # history changed. Even an inactive source must be in scope.
                rebound = replace(claims, snapshot=current)
                self.assertEqual(checked(changed, current, job, rebound), dev.SCOPE_UNKNOWN)
                with self.assertRaises(ValueError):
                    dev.origin(2, changed.log[1])

    def test_surrogate_bounds_do_not_exclude_neighboring_scalar_values(self):
        for code in (0xD7FF, 0xE000, 0x10FFFF):
            row = replace(R2, evidence=chr(code))
            self.assertEqual(dev.origin(2, row).rid, "r2")
        for code in (0xD800, 0xDBFF, 0xDC00, 0xDFFF):
            with self.subTest(code=code), self.assertRaises(ValueError):
                dev.origin(2, replace(R2, evidence=chr(code)))

    def test_typed_claims_and_full_query_are_bound_to_candidate(self):
        s = restored((*RAW, W2))
        snap, job, claims = staged(s, PARTIAL)
        a, b = claims.rows
        reordered = replace(claims, rows=(replace(b, origins=b.origins[::-1]), a))
        self.assertEqual(checked(s, snap, job, reordered), dev.MATCH)
        for bad_b in (
            replace(b, query=replace(B, t_known=KNOWN + timedelta(days=1))),
            replace(b, query=replace(B, t_valid=KNOWN)),
            replace(b, item_id=a.item_id),
            replace(b, observation=WITHDRAWN),
            replace(b, origins=b.origins[:1] * 2),
            replace(b, origins=(b.origins[0], dev.origin(3, R3))),
            replace(b, origins=(replace(b.origins[0], position=True), b.origins[1])),
        ):
            with self.subTest(bad_b=bad_b):
                self.assertEqual(checked(s, snap, job, replace(claims, rows=(a, bad_b))),
                                 dev.MISMATCH)
        self.assertEqual(checked(s, snap, job, replace(claims, candidate_digest="0" * 64)),
                         dev.MISMATCH)
        self.assertEqual(dev.check(s, snap, F, 4, job, claims), dev.MISMATCH)
        aliased = ((A, NO_RESPONSE, ("r1",)), (B, UNOBSERVED, ("r3", "w2")))
        _, wrong_job, wrong_claims = staged(s, aliased, snapshot=snap)
        self.assertEqual(checked(s, snap, wrong_job, wrong_claims), dev.MISMATCH)
        self.assertEqual(checked(s, snap, wrong_job, replace(wrong_claims, rows=claims.rows)),
                         dev.MISMATCH)  # correct typed origins cannot launder wrong AMC sources

    def test_withdrawal_cannot_hide_an_unsupported_observation_pair(self):
        # Neither answer cites withdrawn r2 directly. Its raw value and trust
        # still have to be in scope, even when the active projection is unchanged.
        good = restored((*RAW, W2))
        snap, job, claims = staged(good, PARTIAL)
        self.assertEqual(checked(good, snap, job, claims), dev.MATCH)
        origins = [dev.origin(i, r) for i, r in enumerate(good.log, 1)]

        # Candidate-side encoding, not dev.origin: supply a current digest even
        # for a row the trusted profile cannot encode. No stale pin/hash shortcut.
        def second_origin(row):
            data = json.dumps((dev.PROFILE, "Fact", asdict(row)), sort_keys=True,
                              separators=(",", ":"), default=date.isoformat)
            return dev.Origin(2, "r2", sha256(data.encode("ascii")).hexdigest())

        self.assertEqual(second_origin(R2), origins[1])
        for value, trust in (("PENDING", "Unknown"), ("UNOBSERVED", "Observed")):
            with self.subTest(value=value, trust=trust):
                row = replace(R2, value=value, status=trust)
                live = restored((R1, row))
                result = gkr_replay.bind(live, gkr_replay.pin(live), B, 4).result
                self.assertEqual((result.status, result.value, result.trust, result.deps),
                                 (gkr.VALUE, value, trust, ("r2",)))
                changed = restored((R1, row, R3, R4, W2))
                current = gkr_replay.pin(changed)
                for q in F:
                    self.assertEqual(gkr_replay.bind(changed, current, q, 4).result,
                                     gkr_replay.bind(good, snap, q, 4).result)
                origins[1] = second_origin(row)
                rebound = replace(claims, snapshot=current,
                                  history_digest=dev.history_digest(origins))
                self.assertNotEqual(rebound.history_digest, claims.history_digest)
                self.assertEqual(checked(changed, current, job, rebound), dev.SCOPE_UNKNOWN)

    def test_no_witness_never_becomes_a_withdrawal_or_completed_observation(self):
        s = restored((R1, R3))
        # B has no eligible original. AMC accepts traceable but irrelevant C.
        args = staged(s, ((A, NO_RESPONSE, ("r1",)), (B, WITHDRAWN, ("r3",))))
        self.assertEqual(checked(s, *args), dev.SCOPE_UNKNOWN)
        for order in (F, F[::-1]):
            self.assertEqual(checked(s, *args, budget=0, queries=order), dev.SCOPE_UNKNOWN)
        # Two incompatible live reports are also outside the supported profile.
        conflict = restored((*RAW, fact("x", B, NO_RESPONSE)))
        args = staged(conflict, ((A, NO_RESPONSE, ("r1",)), (B, UNOBSERVED, ("r2", "r4", "x"))))
        self.assertEqual(checked(conflict, *args), dev.SCOPE_UNKNOWN)

    def test_later_knowledge_and_other_coverage_are_not_current_witnesses(self):
        later = replace(W2, known_at=KNOWN + timedelta(days=1))
        s = restored((*RAW, later))
        # A new version includes the later withdrawal; the old knowledge cut
        # still asks for the original report, with no withdrawal in its answer.
        args = staged(s, INTACT)
        self.assertEqual(checked(s, *args), dev.MATCH)
        self.assertEqual(checked(s, *staged(s, PARTIAL)), dev.MISMATCH)
        old_q = replace(B, t_valid=KNOWN)  # outside the observation window
        args = staged(s, ((A, NO_RESPONSE, ("r1",)), (old_q, UNOBSERVED, ("r2", "r4"))))
        self.assertEqual(checked(s, *args, queries=(A, old_q)), dev.SCOPE_UNKNOWN)

    def test_store_integrity_and_pre_replay_bounds(self):
        s = restored()
        args = staged(s, INTACT)
        self.assertEqual(checked(s, *args, queries=F + F), dev.SCOPE_UNKNOWN)
        self.assertEqual(checked(s, *args, budget=True), dev.SCOPE_UNKNOWN)
        s.log[0] = replace(R1, evidence="changed-without-index")
        self.assertEqual(checked(s, *args), dev.HISTORY_UNKNOWN)
        big = restored(tuple(replace(R1, rid=f"r{i}") for i in range(dev.MAX_ROWS + 1)))
        self.assertEqual(checked(big, *args), dev.SCOPE_UNKNOWN)

    def test_conflict_resolution_keeps_the_withdrawal_as_evidence(self):
        # B has two genuinely different observations, not just repeat reports.
        # The same raw history and valid day remain fixed while known-day changes.
        conflict = fact("opposed", B, NO_RESPONSE)
        late = KNOWN + timedelta(days=1)
        current_b = replace(B, t_known=late)

        for target, state, survivor in (("opposed", UNOBSERVED, "r2"),
                                        ("r2", NO_RESPONSE, "opposed")):
            with self.subTest(withdrawn=target):
                withdrawal = replace(W2, rid="late-withdrawal", target=target, known_at=late)
                raw = (R1, R2, conflict, withdrawal)
                s = restored(raw)

                old = gkr.evaluate(s, B, 3)
                self.assertEqual((old.status, old.value, old.deps), (gkr.UNKNOWN, None, ()))
                self.assertIn("conflicting", old.reason)
                # A self-consistent candidate already selects today's survivor,
                # but cannot make the older conflicting knowledge cut resolvable.
                old_candidate = staged(s, ((A, NO_RESPONSE, ("r1",)), (B, state, (survivor,))))
                self.assertIs(old_candidate[1].validate(amc.Usage(1, 1, 0)).state,
                              amc.State.VALIDATED)
                self.assertEqual(checked(s, *old_candidate, budget=3), dev.SCOPE_UNKNOWN)

                present = gkr.evaluate(s, current_b, 3)
                self.assertEqual((present.status, present.value, present.trust, present.deps),
                                 (gkr.VALUE, *state.value, (withdrawal.rid, survivor)))
                queries = (A, current_b)
                preserved = staged(s, ((A, NO_RESPONSE, ("r1",)),
                                       (current_b, state, (withdrawal.rid, survivor))))
                self.assertEqual(checked(s, *preserved, budget=2, queries=queries), dev.REPLAY_UNKNOWN)

                # Keep the surviving value, its trust and its source identical;
                # only remove the evidence explaining why the conflict is gone.
                omitted = staged(s, ((A, NO_RESPONSE, ("r1",)), (current_b, state, (survivor,))))
                self.assertIs(omitted[1].validate(amc.Usage(1, 1, 0)).state, amc.State.VALIDATED)
                self.assertEqual(omitted[2].history_digest, preserved[2].history_digest)
                self.assertEqual((checked(s, *preserved, budget=3, queries=queries),
                                  checked(s, *omitted, budget=3, queries=queries)),
                                 (dev.MATCH, dev.MISMATCH))
                self.assertEqual(tuple(s.log), raw)


if __name__ == "__main__":
    unittest.main()
