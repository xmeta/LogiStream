"""Development attempt identity for #69, not a worker or supervisor receipt.

The parent chooses the attempt token and expected tuple before launch.
A matching echo detects accidental mix-ups; it neither authenticates
a child nor proves what code ran, what was charged, or how it stopped.
"""
import hashlib
import json
import re

from logistream.core.semantic_core import Snapshot, valid

_SHA256 = re.compile(r"[0-9a-f]{64}")
_ROUTE = re.compile(r"[a-z][a-z0-9_]{0,63}")


def attempt_binding(snapshot, goal, *, route, logical_cap, profile_sha256, attempt_token):
    """Bind exact ordered input, query, arm, cap, profile and fresh attempt.

    The caller supplies a fresh parent token (64 lowercase hex characters)
    and a pinned profile digest covering code/configuration and stop policy.
    When measuring cold work, bind from a parent copy: Snapshot.identity
    may cache its hash. This helper does not launch or time anything.
    """
    if type(snapshot) is not Snapshot or not valid(goal):
        raise ValueError("validated ground Horn snapshot and goal required")
    if type(route) is not str or _ROUTE.fullmatch(route) is None:
        raise ValueError("invalid route")
    if type(logical_cap) is not int or logical_cap < 0:
        raise ValueError("nonnegative integer cap required")
    for field in (profile_sha256, attempt_token):
        if type(field) is not str or _SHA256.fullmatch(field) is None:
            raise ValueError("expected 64 lowercase hexadecimal characters")
    fields = ["logistream-horn-attempt-v1", snapshot.identity, goal, route,
              logical_cap, profile_sha256, attempt_token]
    return hashlib.sha256(json.dumps(fields, separators=(",", ":"),
                                     ensure_ascii=True).encode("ascii")).hexdigest()
