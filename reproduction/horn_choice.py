"""Bounded history across independent, fully supplied revision batches."""
from collections import OrderedDict, deque
from statistics import median

ARMS = ("rebuild", "warm", "repair", "compact")
PAIRS = ("compact", "repair")


def signature(case, edits):
    rules, goal, inputs, batches = case
    # No semantic labels, traces, proof contents or fixture names.
    key = (len(rules), len(inputs), len(batches), any(goal in b for _, b in rules))
    if edits:
        key += (sum(map(len, batches)) // len(batches),)
    return key


class Choice:
    """Serial explore-then-commit with rolling medians and bounded LRU."""
    def __init__(self, policy, capacity=32):
        if policy not in ("all", "pair", "density", "balanced") or type(capacity) is not int or capacity < 1:
            raise ValueError("policy or capacity")
        self.policy = policy
        self.arms = ARMS if policy == "all" else PAIRS
        self.capacity = capacity
        self.history = OrderedDict()

    def select(self, case):
        key = signature(case, self.policy == "density")
        history = self.history.get(key)
        if history is None:
            return key, self.arms[0]
        # Two complete rounds before exploiting. Deterministic ties.
        n = sum(map(len, history.values()))
        if n < 2 * len(self.arms):
            if self.policy == "balanced":
                return key, (PAIRS + PAIRS[::-1])[n]
            return key, self.arms[n % len(self.arms)]
        return key, min(self.arms, key=lambda a: median(history[a]))

    def observe(self, decision, elapsed_ns):
        key, arm = decision
        if type(elapsed_ns) is not int or elapsed_ns <= 0 or arm not in self.arms:
            raise ValueError("invalid feedback")
        if key not in self.history:
            if len(self.history) == self.capacity:
                self.history.popitem(last=False)
            self.history[key] = {a: deque(maxlen=5) for a in self.arms}
        self.history.move_to_end(key)
        self.history[key][arm].append(elapsed_ns)


def dispatch(model, case, execute):
    """Execute only the selected checked backend. Never train on an exception."""
    from time import perf_counter_ns

    decision = model.select(case)
    start = perf_counter_ns()
    result = execute(case, decision[1])
    model.observe(decision, max(1, perf_counter_ns() - start))
    return decision[1], result
