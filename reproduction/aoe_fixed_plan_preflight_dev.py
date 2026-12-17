"""One closed #355 plan; not a general IR or an authorization service."""
import re

from reproduction.aoe_ground_projection_dev import LocalGroundProjection


_SIGNATURES = {
    "horn/56-v1": ("fixed-query", "verified-proof", "readonly-local"),
    "evidence/72-v1": ("verified-proof", "support", "readonly-local"),
}
_ROOT, _LEAF = tuple(_SIGNATURES)
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")


def _compile(nodes, edges):
    if type(nodes) is not list or len(nodes) != 2 or type(edges) is not list or len(edges) != 1:
        return None
    roles, signatures = {}, {}
    for node in nodes:
        if (type(node) is not list or len(node) != 5
                or not all(type(field) is str for field in node)):
            return None
        name, capability, input_type, output_type, effect = node
        signature = (input_type, output_type, effect)
        if (not _ID.fullmatch(name) or name in signatures or capability in roles
                or _SIGNATURES.get(capability) != signature):
            return None
        signatures[name] = signature
        roles[capability] = name
    edge = edges[0]
    if (type(edge) is not list or len(edge) != 2
            or not all(type(name) is str and name in signatures for name in edge)):
        return None
    first, second = edge
    if (first == second or (first, second) != (roles[_ROOT], roles[_LEAF])
            or signatures[first][1] != signatures[second][0]):
        return None
    return first, second


class FixedPlanHost:
    """Trusted serial caller constructs policy and pins, independently of data."""

    def __init__(self, flow, *, allowed, trusted_tip, trusted_epoch, max_visits):
        if (type(flow) is not LocalGroundProjection or type(allowed) is not bool
                or type(trusted_tip) is not str or type(trusted_epoch) is not int
                or type(max_visits) is not int or max_visits < 1):
            raise ValueError("invalid local policy")
        self._flow = flow
        self._allowed = allowed
        self._pin = trusted_tip, trusted_epoch
        self._limit = max_visits

    def run(self, plan, request_id):
        """Request ID is provided by the trusted caller, not by the plan data."""
        if (not self._allowed or type(plan) is not dict
                or any(type(k) is not str for k in plan)
                or plan.keys() != {"schema", "nodes", "edges", "tip", "epoch", "rule_visits"}
                or type(plan["schema"]) is not str or plan["schema"] != "ground-projection/1"
                or _compile(plan["nodes"], plan["edges"]) is None
                or type(plan["tip"]) is not str or plan["tip"] != self._pin[0]
                or type(plan["epoch"]) is not int or plan["epoch"] != self._pin[1]
                or type(plan["rule_visits"]) is not int
                or not 1 <= plan["rule_visits"] <= self._limit):
            return "PLAN_REJECTED", None
        flow = self._flow
        try:
            _, tip, epoch = flow._co.current()
        except ValueError:
            return "PLAN_REJECTED", None
        if (tip, epoch) != self._pin or plan["rule_visits"] > flow._parent.balance()[2]:
            return "PLAN_REJECTED", None
        key = flow.offer(request_id, plan["rule_visits"])
        outcome = flow.call(key)
        return flow.receive(key, outcome)
