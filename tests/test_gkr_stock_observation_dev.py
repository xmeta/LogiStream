from dataclasses import replace
from datetime import date
from unittest import TestCase, main
from logistream.core import gkr as g, gkr_replay as r
from reproduction import gkr_stock_observation_dev as dev

D = lambda n: date(2026, 12, n)
RAW = g.Fact("m", "sku", D(3), "UTC", "count source", "Observed",
             "stock_count", 7, D(1))
META = g.Fact("a", "sku", D(3), "UTC", "metadata source 1", "Reported",
              "stock_count_context", ("m", "piece", D(2), "piece-v1"), D(1))
BOX = replace(META, rid="b", known_at=D(4), evidence="metadata source 2",
              value=("m", "box", D(2), "box-v1"))
DAY = replace(BOX, rid="c", known_at=D(5), evidence="metadata source 3",
              value=("m", "box", D(1), "box-v1"))
CAPS = (10, 4, 5)


def store(*rows):
    s = g.Store()
    for row in rows:
        s.append(row)
    return s


def q(n):
    return g.Query("sku", "stock_count", D(1), D(n), g.Context("UTC"))


class StockBinding(TestCase):
    def test_history_and_same_pin_splice(self):
        s = store(RAW, META)
        old_pin = r.pin(s)
        old = dev.bind(s, old_pin, q(3), *CAPS)
        for rid, target, row in (("u1", "a", BOX), ("u2", "b", DAY)):
            s.append(g.Retraction(rid, "sku", row.known_at, "UTC", "correction",
                                  "Observed", target))
            s.append(row)
        p = r.pin(s)
        self.assertIsNone(dev.replay(s, old_pin, q(3), *CAPS, old))
        histories = []
        for n, row, deps in ((3, META, ("a",)), (4, BOX, ("u1", "b")),
                             (5, DAY, ("u1", "u2", "c"))):
            item = dev.bind(s, p, q(n), *CAPS)
            self.assertIsNotNone(item)
            histories.append(item)
            self.assertEqual(item.quantity.result.value, 7)
            self.assertEqual(item.quantity.inputs, (("m", "count source", "Observed"),))
            self.assertEqual(item.metadata.result.value, row.value)
            self.assertEqual(item.metadata.result.deps, deps)
            self.assertEqual(item.metadata.inputs[-1], (row.rid, row.evidence, row.status))
            self.assertEqual(item.metadata.result.trust, "Reported")
            self.assertEqual(item.quantity.result.trust, "Observed")
            self.assertEqual(item.allocation, (10, 4, 5, 1))
            self.assertEqual(dev.replay(s, p, q(n), *CAPS, item), item.definition)
        new = histories[-1]
        self.assertIsNone(dev.replay(s, p, q(5), *CAPS, replace(new, metadata=histories[1].metadata)))
        self.assertIsNone(dev.replay(s, p, q(5), *CAPS, replace(new, quantity=histories[1].quantity)))
        self.assertIsNone(dev.replay(s, p, q(5), *CAPS, replace(new, definition=histories[0].definition)))

    def test_future_invalid_binding_and_double_budget(self):
        for value in (("m", "piece", D(4), "piece-v1"),
                      ("another", "piece", D(2), "piece-v1"),
                      ("m", "box", D(2), "piece-v1"),
                      ("m", "piece", "2026-12-02", "piece-v1")):
            s = store(RAW, replace(META, value=value))
            self.assertIsNone(dev.bind(s, r.pin(s), q(5), *CAPS))
        s = store(RAW, META)
        p = r.pin(s)
        self.assertIsNone(dev.bind(s, p, q(3), 5, 4, 5))
        self.assertIsNone(dev.bind(s, p, q(3), 10, 0, 5))
        late_valid = replace(q(3), t_valid=D(3))
        self.assertIsNotNone(dev.bind(s, p, late_valid, *CAPS))

    def test_same_rid_other_store_and_trust_only_change(self):
        s = store(RAW, META)
        separate = store(RAW, META)
        p = r.pin(s)
        item = dev.bind(s, p, q(3), *CAPS)
        self.assertIsNone(dev.replay(separate, p, q(3), *CAPS, item))
        self.assertIsNone(dev.replay(separate, r.pin(separate), q(3), *CAPS, item))
        other_pin = r.pin(separate)
        equivalent = replace(item, quantity=replace(item.quantity, snapshot=other_pin),
                             metadata=replace(item.metadata, snapshot=other_pin))
        self.assertEqual(dev.replay(separate, other_pin, q(3), *CAPS, equivalent),
                         item.definition)
        s.append(g.Retraction("u", "sku", D(4), "UTC", "quantity correction",
                              "Observed", "m"))
        s.append(replace(RAW, rid="m2", known_at=D(4), status="Reported"))
        s.append(g.Retraction("u2", "sku", D(4), "UTC", "metadata correction",
                              "Observed", "a"))
        s.append(replace(META, rid="a2", known_at=D(4), status="Observed",
                         value=("m2", "piece", D(2), "piece-v1")))
        p = r.pin(s)
        old = dev.bind(s, p, q(3), *CAPS)
        new = dev.bind(s, p, q(4), *CAPS)
        self.assertEqual(old.quantity.result.value, new.quantity.result.value)
        self.assertEqual(old.definition, new.definition)
        self.assertEqual((old.quantity.result.trust, old.metadata.result.trust),
                         ("Observed", "Reported"))
        self.assertEqual((new.quantity.result.trust, new.metadata.result.trust),
                         ("Reported", "Observed"))
        self.assertIsNone(dev.replay(s, p, q(4), *CAPS, replace(new, quantity=old.quantity)))

    def test_bool_missing_metadata_and_metadata_budget(self):
        for rows in ((replace(RAW, value=True), META), (RAW,)):
            s = store(*rows)
            self.assertIsNone(dev.bind(s, r.pin(s), q(3), *CAPS))
        s = store(RAW, META)
        self.assertIsNone(dev.bind(s, r.pin(s), q(3), 10, 4, 0))

    def test_same_value_from_exception_is_not_direct(self):
        rule = g.Rule("r", "*", D(3), "UTC", "rule", "Verified",
                      "stock_count", "stock_level", 1, D(1))
        exception = g.RuleException("x", "sku", D(3), "UTC", "exception", "Verified",
                                    "stock_count", 7, D(1), D(2))
        initial = replace(RAW, rid="i", attribute="initial_stock")
        derived = store(RAW, META, initial, rule)
        self.assertEqual(g.evaluate(derived, q(3)).value, 7)
        self.assertIsNone(dev.bind(derived, r.pin(derived), q(3), *CAPS))
        s = store(RAW, META, rule, exception)
        self.assertEqual(g.evaluate(s, q(3)).value, 7)
        self.assertIsNone(dev.bind(s, r.pin(s), q(3), *CAPS))


if __name__ == "__main__":
    main()
