"""Unit tests of model/class_ways.py: which methods of its classes an object runs."""
import tempfile
import unittest
from pathlib import Path

from load_modules import load

rc_model = load("src/raccode/model/api.py")
class_ways = load("src/raccode/model/class_ways.py")

BASE = """from rest_framework import serializers


class OrderSerializer(serializers.Serializer):
    total = serializers.SerializerMethodField()

    def get_total(self, order):
        return self.sum_of(order)

    def sum_of(self, order):
        return self.lines_of(order)

    def lines_of(self, order):
        return order.lines.count()


"""
BELOW = "class Below(OrderSerializer):\n"


class Ways(unittest.TestCase):
    def answer(self, below, method="lines_of", rest=""):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop").mkdir()
            for name, text in (("__init__.py", ""), ("orders.py", BASE + BELOW + below + rest)):
                Path(folder, "shop", name).write_text(text, encoding="utf-8")
            model = rc_model.ProjectModel(folder, cache_dir=False)
            base, cls = (model.class_info("shop.orders." + name) for name in ("OrderSerializer", "Below"))
            return class_ways.runs_method(model, cls, base.methods[method])

    def test_the_way_over_helpers(self):
        for below, expected in (
                ("    pass\n", True),
                ("    def get_total(self, order):\n        return super().get_total(order)\n", True),
                ("    def get_total(self, order):\n        return OrderSerializer.get_total(self, order)\n", True),
                ("    def get_total(self, order):\n        return super(Below, self).get_total(order)\n", True),
                ("    def get_total(self, order):\n        if order.is_open:\n            return 0\n        return super().get_total(order)\n", None),
                ("    def get_total(self, order):\n        return 0 if order.is_open else self.lines_of(order)\n", None),
                ("    def get_total(self, order):\n        return getattr(self, 'lines_of')(order)\n", None),
                ("    def get_total(self, order):\n        return total_of(self, order)\n", None),
                ("    def get_total(self, order):\n        return getattr(super(), 'get_' + order.kind)(order)\n", None),
                ("    def get_total(self, order):\n        return getattr(super(), 'get_total')(order)\n", None),
                ("    def get_total(self, order):\n        above = super()\n        return above.get_total(order)\n", None),
                ("    def get_total(self, order):\n        return super(type(self), self).get_total(order)\n", None),
                ("    def get_total(self, order):\n        return super().get_queryset(order)\n", False),
                ("    def get_total(self, order):\n        return order.total\n", False),
                ("    def sum_of(self, order):\n        return order.total\n", False),
                ("    def lines_of(self, order):\n        return order.total\n", False),
                ("    def lines_of(self, order):\n        return super().lines_of(order) + 1\n", True)):
            with self.subTest(below):
                self.assertIs(self.answer(below), expected)

    def test_methods_that_call_each_other(self):
        rounds = "    def sum_of(self, order):\n        return self.again(order)\n\n    def again(self, order):\n        return self.sum_of(order) if order.next else {}\n"
        self.assertIsNone(self.answer(rounds.format("self.lines_of(order)")))
        self.assertIs(self.answer(rounds.format("0")), False)

    def test_a_field_asks_its_serializer(self):
        own = "    def get_total(self, order):\n        return order.total\n"
        field = "\n\nclass Lines(serializers.Field):\n    def to_representation(self, order):\n        return self.parent.lines_of(order)\n"
        self.assertIsNone(self.answer(own, rest=field))
        self.assertIs(self.answer(own, "sum_of", rest=field), False)


if __name__ == "__main__":
    unittest.main()
