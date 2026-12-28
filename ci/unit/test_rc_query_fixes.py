"""Unit tests of rules/query_fixes.py: the advice of N_PLUS_ONE follows the call after the relation."""
import ast
import tempfile
import unittest
from pathlib import Path

from load_modules import load

model = load("src/raccode/model/api.py")
query_facts = load("src/raccode/rules/query_facts.py")
query_fixes = load("src/raccode/rules/query_fixes.py")

MODELS = '''from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models


class Customer(models.Model):
    name = models.CharField(max_length=5)


class Label(models.Model):
    size = models.IntegerField()


class Order(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)
    kind = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    number = models.IntegerField()
    label_set = models.ManyToManyField(Label, related_name="+")
    subject = GenericForeignKey("kind", "number")

    @property
    def last_line(self):
        return self.line_set.last()


class Open(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(open=True)


class Remark(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE)
    open = models.BooleanField()
    objects = Open()


class Line(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE)
    day = models.IntegerField()
'''
CODE = '''from shop.models import Order, Remark


def recount(rows):
    return rows.filter(day=1).count(), list(rows)


def report():
    for order in SOURCE:
        USE
'''
PREFETCH = "add .prefetch_related('line_set') to the queryset of the loop"
BEFORE = "one query before the loop"


class QueryFixesTest(unittest.TestCase):
    def fix(self, use, source="Order.objects.all()", code=CODE):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop").mkdir()
            Path(folder, "shop/models.py").write_text(MODELS, encoding="utf-8")
            Path(folder, "report.py").write_text(code.replace("SOURCE", source).replace("USE", use), encoding="utf-8")
            facts = query_facts.QueryFacts(model.ProjectModel(folder, cache_dir=False))
            node = next(item for item in ast.walk(facts.model.tree("report.py")) if isinstance(item, ast.Attribute)
                        and isinstance(item.value, ast.Name) and item.value.id == "order" and item.attr != "number")
            return query_fixes.fix_of_relation(facts, node, "report.py", node.attr.endswith("_set"))[1]

    def test_many(self):
        for use, expected in {
                "list(order.line_set.all())": PREFETCH,
                "rows = order.line_set.all()\n        print(len(rows))": PREFETCH,
                "order.line_set.count()": "add .annotate(<new name>=Count('line', distinct=True)) to the queryset of the loop and read the new name",
                "order.line_set.all().filter(day=1).count()": "Count('line', filter=Q(line__<field>=<value>) for every condition, distinct=True)",
                "rows = order.line_set.all()\n        rows.count()": "add .annotate(<new name>=Count('line'",
                "list(order.line_set.all().order_by('day'))": "Prefetch('line_set', queryset=<the same .order_by() on the model",
                "list(order.line_set.all().filter(day=1).select_related('order'))": "<the same .filter().select_related() on",
                "list(order.line_set.all().filter(day=order.number))": BEFORE,
                "order.line_set.all().first()": BEFORE,
                "order.line_set.all().values_list('day')": BEFORE,
                "order.line_set.all()[:3]": BEFORE}.items():
            with self.subTest(use):
                self.assertIn(expected, self.fix(use))

    def test_a_name_with_several_values(self):
        """A second value of the name ends the search, also when it is built from the first one."""
        for use, expected in {
                "rows = order.line_set.all()\n        rows = rows.all()\n        print(list(rows))": PREFETCH,
                "rows = order.line_set.all()\n        rows = rows.filter(day=1)\n        print(list(rows))": "Prefetch('line_set', queryset=<the same .filter()",
                "a = order.line_set.all()\n        b = a\n        a = b\n        print(list(a))": PREFETCH,
                "rows = order.line_set.all()\n        print(list(rows))\n    rows = Order.objects.all()\n    print(rows.filter(number=1).count())": PREFETCH}.items():
            with self.subTest(use):
                self.assertIn(expected, self.fix(use))

    def test_count_on_a_queryset_that_joins_already(self):
        """filter(line__day=1).annotate(Count("line")) counts the filtered lines only, a second join multiplies the Sum next to it."""
        for source in ("Order.objects.filter(line__day=1)", "Order.objects.filter(Q(line__day=1))", "Order.objects.annotate(total=Sum('label_set__size'))",
                       "ORDERS", "Order.objects.filter(**given)", "Order.objects.order_by('-line__day')", "Remark.objects.filter(open=True)", "Order.objects.filter(label_set__size__in=[1, 2])"):
            with self.subTest(source):
                self.assertIn(BEFORE, self.fix("order.line_set.count()", source))
        self.assertIn("Count('line', distinct=True)", self.fix("order.line_set.count()", "Order.objects.filter(number=1).order_by('number')"))

    def test_count_of_something_else_than_the_rows(self):
        for use in ("order.line_set.distinct('day').count()", "order.line_set.filter(day=1).filter(day=2).count()"):
            with self.subTest(use):
                self.assertIn(BEFORE, self.fix(use))

    def test_the_name_inside_count(self):
        self.assertIn("Count('label_set', distinct=True)", self.fix("order.label_set.count()"))
        self.assertIn("Prefetch('line_set', queryset=<the same .only() on the model of 'line_set', with the foreign key to the row in its .only()>",
                      self.fix("order.line_set.all().only('day')"))

    def test_no_advice_without_proof(self):
        for use in ("order.line_set.all().by_type(3)", "recount(order.line_set.all())",
                    "order.line_set.remove(old)\n        list(order.line_set.all())", "order.last_line", "order.remark_set.count()"):
            with self.subTest(use):
                self.assertEqual(self.fix(use), "")

    def test_one(self):
        self.assertEqual(self.fix("order.customer"), "add .select_related('customer') to the queryset of the loop")
        self.assertIn("add .prefetch_related('subject')", self.fix("order.subject"))
        self.assertIn("add 'customer' to its .only()", self.fix("order.customer", "Order.objects.only('number')"))
        self.assertIn("take 'customer' out of its .defer()", self.fix("order.customer", "Order.objects.defer('customer')"))

    def test_iterator_needs_a_chunk_size(self):
        self.assertTrue(self.fix("list(order.line_set.all())", "Order.objects.iterator()").endswith("chunk_size to its .iterator()"))
        self.assertEqual(self.fix("list(order.line_set.all())", "Order.objects.iterator(chunk_size=500)"), PREFETCH)
        self.assertIn("chunk_size to its .iterator()", self.fix("list(order.line_set.filter(day=1))", "Order.objects.iterator()"))

    def test_the_iterator_may_have_a_name(self):
        code = CODE.replace("    for order in SOURCE", "    rows = SOURCE\n    for order in rows")
        self.assertIn("chunk_size to its .iterator()", self.fix("list(order.line_set.all())", "Order.objects.all().iterator()", code))

    def test_prefetch_related_stands_before_a_union(self):
        self.assertEqual(self.fix("list(order.line_set.all())", "Order.objects.all().union(Order.objects.filter(number=1))"),
                         "add .prefetch_related('line_set') to each queryset before they are joined")

    def test_select_related_stands_before_a_union(self):
        self.assertEqual(self.fix("order.customer", "Order.objects.all().union(Order.objects.filter(number=1))"),
                         "add .select_related('customer') to each queryset before they are joined")


if __name__ == "__main__":
    unittest.main()
