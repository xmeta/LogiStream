"""#208 fixed calibration smoke checks; no performance assertions."""
import itertools
import json
import subprocess
import unittest
from unittest.mock import patch

from reproduction import gkr_correction_dry as dry


class Rehearsal(unittest.TestCase):
    def test_schedule_precedes_launch(self):
        with patch.object(dry, "launch") as launch:
            rows = dry.report()["rows"]
            launch.assert_not_called()
        self.assertEqual(len(rows), 16)
        self.assertTrue(all(r["status"] == "blocked" for r in rows))
        orders = [[r["route"] for r in rows if r["block"] == b] for b in range(4)]
        for order in orders + list(zip(*orders)):
            self.assertCountEqual(order, dry.ROUTES)
        pairs = [p for order in orders for p in zip(order, order[1:])]
        self.assertCountEqual(pairs, itertools.permutations(dry.ROUTES, 2))

    def test_all_fresh_children(self):
        with patch.object(subprocess, "run", wraps=subprocess.run) as launch:
            out = dry.report(dry_run=True)
        self.assertEqual(launch.call_count, 16)
        self.assertFalse(out["timing_allowed"])
        self.assertEqual(out["environment_gate"], "not_implemented")
        self.assertEqual(len(set(out["trace_contract_sha256"].values())), 4)
        self.assertEqual(len({r["payload_sha256"] for r in out["rows"]}), 4)
        self.assertEqual(out["plan_sha256"], dry.report()["plan_sha256"])
        expected = dict(direct=(0, 0, 0, 48), full=(15, 18, 0, 28),
                        limited=(5, 8, 0, 18), lazy=(5, 0, 8, 18))
        for r in out["rows"]:
            self.assertEqual((r["status"], r["exit_code"]), ("ok", 0))
            self.assertEqual((r["input_sha256"], r["answer_sha256"]), (dry.INPUT, dry.DIRECT))
            self.assertEqual((r["current"], r["history"], r["unknown"]), (38, 10, 12))
            self.assertEqual((r["copied"], r["appended"]), (29, 9))
            self.assertEqual((r["invalidated"], r["eager_refresh"], r["lazy_refill"],
                              r["recomputed"]), expected[r["route"]])

    def test_bad_source_or_input_blocks_every_slot(self):
        for attr, fake in (("BLOBS", {"logistream/core/gkr.py": "wrong"}), ("INPUT", "wrong")):
            with patch.object(dry, attr, fake), patch.object(dry, "launch") as launch:
                rows = dry.report(dry_run=True)["rows"]
                launch.assert_not_called()
            self.assertEqual([(r["status"], r["reason"]) for r in rows],
                             [("blocked", "preflight")] * 16)

    def test_failed_rows_do_not_vanish(self):
        def fake(route, source):
            if route == "direct":
                raise OSError()
            if route == "full":
                return subprocess.CompletedProcess([], 3, b"")
            if route == "limited":
                return subprocess.CompletedProcess([], 0, b"bad JSON")
            payload = dry.child(route, source)
            payload["answers"][0]["sources"] = ["changed"]
            return subprocess.CompletedProcess([], 0, dry.encode(payload))

        with patch.object(dry, "launch", side_effect=fake):
            rows = dry.report(dry_run=True)["rows"]
        self.assertEqual(len(rows), 16)
        self.assertTrue(all(r["status"] == "failed" for r in rows))
        self.assertCountEqual([r["reason"] for r in rows],
                              ["spawn", "child_exit", "payload", "answer"] * 4)

    def test_misrouted_or_inconsistent_result(self):
        def fake(route, source):
            data = dry.child(route, source)
            if route == "full":
                data["input_sha256"] = "wrong"
            elif route == "limited":
                data["trace"][0]["copied"] += 1
            elif route == "lazy":
                data["trace"][0]["reads"][0] = ("A", "history")
            return subprocess.CompletedProcess([], 0, dry.encode(data))

        with patch.object(dry, "launch", side_effect=fake):
            rows = dry.report(dry_run=True)["rows"]
        self.assertEqual([r["route"] for r in rows if r["status"] == "ok"], ["direct"] * 4)
        self.assertEqual(sum(r["reason"] == "identity" for r in rows), 4)
        self.assertEqual(sum(r["reason"] == "trace" for r in rows), 8)

    def test_trace_tampering_is_rejected_without_removing_other_rows(self):
        def bad(route, data):
            if route == "direct":
                data["lazy_unfilled"] = ["A"]       # impossible for a non-lazy route
            elif route == "full":
                data["trace"][1]["invalidated"] = []
            elif route == "limited":
                data["trace"][0]["refreshed"] = []
            elif route == "lazy":
                data["trace"][0]["reads"][0] = ["A", "hit"]  # misses must be charged

        attempts = set()
        def fake(route, source):
            data = dry.child(route, source)
            if route not in attempts:
                bad(route, data)
                attempts.add(route)
            return subprocess.CompletedProcess([], 0, dry.encode(data))

        with patch.object(dry, "launch", side_effect=fake):
            rows = dry.report(dry_run=True)["rows"]
        for row in rows[:4]:
            self.assertEqual((row["status"], row["reason"]), ("failed", "trace"))
            self.assertNotIn("recomputed", row)
            self.assertNotIn("lazy_unfilled", row)
            self.assertIn("stdout_sha256", row)
        self.assertEqual([r["status"] for r in rows[4:]], ["ok"] * 12)

    def test_strict_parsing_and_row_local_rejection(self):
        def fake(route, source):
            raw = dry.encode(dry.child(route, source))
            changed = {
                "direct": raw.replace(b'"lazy_unfilled":[]', b'"lazy_unfilled":[NaN]'),
                "full": raw.replace(b'"lazy_unfilled":[]', b'"lazy_unfilled":[1e999]'),
                "limited": raw.replace(b'"appended":3', b'"appended":99,"appended":3', 1),
                "lazy": raw.replace(b'"lazy_unfilled":[]', b'"lazy_unfilled":[],"extra":null'),
            }[route]
            self.assertNotEqual(raw, changed)
            return subprocess.CompletedProcess([], 0, changed)

        with patch.object(dry, "launch", side_effect=fake):
            out = json.loads(dry.encode(dry.report(dry_run=True)))
        self.assertEqual([r["status"] for r in out["rows"]], ["failed"] * 16)
        self.assertCountEqual([r["reason"] for r in out["rows"]], ["payload"] * 12 + ["schema"] * 4)
        self.assertTrue(all("stdout_sha256" in r for r in out["rows"]))

    def test_exact_contract_rejects_bool_and_oversized_counts(self):
        def fake(route, source):
            data = dry.child(route, source)
            data["trace"][2]["appended"] = True if route == "direct" else 2**60
            return subprocess.CompletedProcess([], 0, dry.encode(data))

        with patch.object(dry, "launch", side_effect=fake):
            rows = dry.report(dry_run=True)["rows"]
        self.assertEqual([(r["status"], r["reason"]) for r in rows], [("failed", "trace")] * 16)



class Sources(unittest.TestCase):
    def test_same_answers_and_trace_across_balanced_controls(self):
        plan = dry.report(source="both")
        with patch.object(subprocess, "run", wraps=subprocess.run) as launch:
            out = dry.report(dry_run=True, source="both")
        self.assertEqual(launch.call_count, 32)
        self.assertEqual(out["pairs_checked"], 16)
        self.assertEqual(out["plan_sha256"], plan["plan_sha256"])
        self.assertEqual([r["status"] for r in plan["rows"]], ["blocked"] * 32)
        self.assertEqual([r["status"] for r in out["rows"]], ["ok"] * 32)
        for mode in dry.SOURCES:
            rows = [r for r in out["rows"] if r["source"] == mode]
            self.assertEqual(len(rows), 16)
            self.assertEqual(sum(r["lane"] == 0 for r in rows), 8)
            orders = [[r["route"] for r in rows if r["block"] == b] for b in range(4)]
            for order in orders + list(zip(*orders)):
                self.assertCountEqual(order, dry.ROUTES)
            self.assertCountEqual([p for block in orders for p in zip(block, block[1:])],
                                  itertools.permutations(dry.ROUTES, 2))
        for route in dry.ROUTES:
            matched = [r for r in out["rows"] if r["route"] == route]
            self.assertEqual(len({r["semantic_sha256"] for r in matched}), 1)
            self.assertEqual({r["answer_sha256"] for r in matched}, {dry.DIRECT})
            self.assertTrue(all(r["source_log_rows"] > 0 and r["source_id_lookups"] == 0
                                for r in matched if r["source"] == "scan"))
            self.assertTrue(all(r["source_id_lookups"] > 0 and r["source_log_rows"] == 0
                                for r in matched if r["source"] == "rid"))

    def test_equal_internal_history_cache_and_snapshot(self):
        from logistream.core.gkr import Store
        from reproduction import gkr_correction_routes_dev as routes
        read0, commit0, snapshot0 = routes._Replay._read, routes._Replay._commit, Store._snapshot

        def observed(route, source):
            states, snapshots = [], []
            def record(rep, event):
                epoch, store, cache = rep.state
                states.append((event, epoch, dry.digest((store.log, cache))))

            def commit(rep, *args):
                out = commit0(rep, *args)
                record(rep, "commit")
                return out

            def read(rep, query, valid):
                out = read0(rep, query, valid)
                record(rep, "read")
                return out

            def snapshot(store, known):
                out = snapshot0(store, known)
                snapshots.append(dry.digest((known, out)))
                return out

            with patch.object(routes._Replay, "_commit", commit), patch.object(routes._Replay, "_read", read), \
                 patch.object(Store, "_snapshot", snapshot):
                data = dry.child(route, source)
            self.assertEqual(len(states), 6 + 48)
            self.assertEqual(len(snapshots), dry.counts(data["trace"])["recomputed"])
            return states, snapshots, data["answers"]

        for route in dry.ROUTES:
            with self.subTest(route=route):
                self.assertEqual(observed(route, "scan"), observed(route, "rid"))

    def test_source_visibility_and_generation_fail_closed(self):
        from reproduction import gkr_correction_routes_dev as routes
        batches = dry.freeze()
        s = routes._stage(routes.Store(), batches[0][0])
        old = dry.generation(s)
        t = routes._stage(s, batches[1][0])
        new = dry.generation(t)
        q = batches[0][1][0]             # day-one A
        with self.assertRaises(KeyError):
            dry.resolve(new, t, q, "missing")
        with self.assertRaisesRegex(ValueError, "not visible"):
            dry.resolve(new, t, q, "amended")
        with self.assertRaisesRegex(ValueError, "generation"):
            dry.resolve(old, t, q, "original")
        # Retraction does not destroy historic visibility for day one's query.
        self.assertEqual(dry.resolve(new, t, q, "original"), "src-original")
        for row in batches[1][0]:
            s.append(row)
        with self.assertRaisesRegex(ValueError, "generation"):
            dry.resolve(old, s, q, "original")
        self.assertEqual(dry.resolve(dry.generation(s), s, q, "original"), "src-original")
        t._ids = t._ids.copy()
        with self.assertRaisesRegex(ValueError, "generation"):
            dry.resolve(new, t, q, "original")
        tag = dry.generation(t)
        t._ids["original"] = t._ids["control"]
        with self.assertRaisesRegex(ValueError, "not visible"):
            dry.resolve(tag, t, q, "original")
        with self.assertRaisesRegex(ValueError, "unknown source"):
            dry.child("direct", "arbitrary")

    def test_bad_control_identity_and_counters_preserve_other_pairs(self):
        changed = set()
        def fake(route, mode):
            data = dry.child(route, mode)
            if mode == "rid" and route in ("full", "lazy") and route not in changed:
                changed.add(route)
                if route == "full":
                    data["source"] = "scan"
                else:
                    data["source_work"]["source_id_lookups"] += 1
            return subprocess.CompletedProcess([], 0, dry.encode(data))

        with patch.object(dry, "launch", side_effect=fake):
            out = dry.report(dry_run=True, source="both")
        self.assertEqual(out["pairs_checked"], 14)
        failed = {r["route"]:r for r in out["rows"] if r["status"] == "failed"}
        self.assertEqual({k: r["reason"] for k, r in failed.items()},
                         dict(full="identity", lazy="source_work"))
        self.assertTrue(all("stdout_sha256" in r and "source_id_lookups" not in r
                            for r in failed.values()))
        self.assertEqual(sum(r["status"] == "ok" for r in out["rows"]), 30)
