from collections import deque
from dataclasses import replace
from math import inf
import unittest
from unittest.mock import patch

from reproduction.cellxgene_recheck_selector_dev import _exact_key
from reproduction.recheck_bypass_dev import CAP, SCOPE, form, profile
from reproduction.recheck_victim_dev import Bank, cases, check, factory
from reproduction.recheck_victim_model import POLICIES, bounds, graph, move, potential


class VictimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        specs = next(s for n, _, s, _ in cases() if n == "D_cycle5")
        keys = list(map(form, specs[:5]))
        human = "NCBITaxon:9606"
        cls.keys = keys + [replace(keys[0], organism=human),
                           replace(keys[3], organism=human),
                           replace(keys[4], organism=human)]
        if len(set(cls.keys)) != 8:
            raise ValueError("eight distinct cases required")

    def fill(self, policy, order, flag):
        make = Bank if policy == "alternate" else factory
        bank = make(policy=policy, mode="suspended", **SCOPE)
        # Seed a true bit by hitting the oldest of a rotated initial order,
        # or by making one bypassed request in the original controls.
        victim = policy in ("newest", "second_newest")
        prefix = order[-1:] + order if flag and victim else order
        if flag and not victim:
            prefix = order + [next(k for k in self.keys if k not in order)]
        for case in prefix:
            result = bank.step(case, CAP, **SCOPE)
            self.assertNotEqual(result.decision.status, "UNKNOWN")
        self.assertEqual(list(bank._entries), list(map(_exact_key, order)))
        return bank

    def test_all_full_rank_transitions(self):
        for policy in POLICIES:
            for flag in ((False,) if policy == "lru" else (False, True)):
                for rank in range(5):
                    order = self.keys[:4]
                    bank = self.fill(policy, order, flag)
                    pos, bit = move(flag, rank, policy)
                    if pos is not None:
                        order.pop(pos)
                        order.append(self.keys[rank])
                    result = bank.step(self.keys[rank], CAP, **SCOPE)
                    self.assertEqual(result.route == "RECHECKED", rank < 4)
                    self.assertEqual(list(bank._entries), list(map(_exact_key, order)))
                    self.assertEqual(getattr(bank, "_advanced", bank._skipped), bit)

    def test_miss_bounds_and_potential_certificate(self):
        for policy, limits in zip(POLICIES, ([1, 2, 3, 4], [2, inf, inf, inf], [2, 4, 6, 8],
                                             [1, 2, 4, 6], [1, 3, 5, 7]), strict=True):
            self.assertEqual(bounds(policy), limits)
            for width, limit in enumerate(limits, 1):
                if limit == inf:
                    continue
                values = potential(policy, width)
                for state, edges in graph(policy, width).items():
                    for cost, target in edges:
                        self.assertGreaterEqual(values[state], cost + values[target])
                # Exhibit a matching lower bound on the actual selector.
                bits, flag = max(values, key=values.get)
                active = self.keys[:width]
                inside, outside = iter(active), iter(self.keys[width:])
                order = [next(inside if bit else outside) for bit in bits]
                bank = self.fill(policy, order, flag)
                # Breadth-first search includes intervening hits. They can
                # steer the next eviction even when a miss is available.
                queue = deque([(order, flag, [])])
                seen = set()
                while queue:
                    resident, bit, path = queue.popleft()
                    state = tuple(resident), bit
                    if state in seen:
                        continue
                    seen.add(state)
                    remaining = values[tuple(int(x in active) for x in resident), bit]
                    if remaining == 0:
                        break
                    for case in active:
                        rank = resident.index(case) if case in resident else 4
                        pos, after = move(bit, rank, policy)
                        updated = resident.copy()
                        if pos is not None:
                            updated.pop(pos)
                            updated.append(case)
                        target = tuple(int(x in active) for x in updated), after
                        if remaining == values[target] + int(rank == 4):
                            queue.append((updated, after, path + [case]))
                else:
                    self.fail("no tight witness")
                routes = [bank.step(case, CAP, **SCOPE).route for case in path]
                self.assertEqual(routes.count("INITIAL"), limit)
                self.assertTrue(all(_exact_key(k) in bank._entries for k in active))

    def test_unbounded_control_and_new_policy_recovery(self):
        for policy, expected in (("consecutive", 32), ("second_newest", 1), ("newest", 1)):
            bank = self.fill(policy, self.keys[:4], False)
            before = tuple(bank._entries)
            misses = 0
            for _ in range(32):
                for case in (self.keys[4], self.keys[3]):
                    misses += bank.step(case, CAP, **SCOPE).route == "INITIAL"
                if policy == "consecutive":
                    self.assertEqual(tuple(bank._entries), before)
                    self.assertFalse(bank._skipped)
            self.assertEqual(misses, expected)

    def test_all_state_cleared(self):
        for policy in ("newest", "second_newest"):
            for reason in ("cap", "principal", "exception"):
                bank = self.fill(policy, self.keys[:4], True)
                self.assertTrue(bank._advanced)
                if reason == "exception":
                    with patch.object(profile, "recheck", side_effect=RuntimeError):
                        with self.assertRaises(RuntimeError):
                            bank.step(self.keys[1], CAP, **SCOPE)
                else:
                    scope = dict(SCOPE, principal="other") if reason == "principal" else SCOPE
                    result = bank.step(self.keys[0], 0 if reason == "cap" else CAP, **scope)
                    self.assertEqual(result.decision.status, "UNKNOWN")
                self.assertFalse(bank._entries)
                self.assertFalse(bank._advanced)

    def test_recorded_measurements(self):
        self.assertEqual(len(list(check())), 27)
