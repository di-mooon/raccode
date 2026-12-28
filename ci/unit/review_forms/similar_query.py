"""Forms of the SIMILAR_QUERY sub-rules (a read with the same conditions as an existing function): data for ci/unit/test_review_checks__forms.py.

Each Form: rule id, "<axis>: <variant>", FLAGGED or NOT_FLAGGED, the module source, the file path
({n}: the form number; default app/form_<n>.py). A FLAGGED form is reported on every line marked # <- with
that rule id after "Rule:"; a NOT_FLAGGED form gets no finding of the code. SUPPORT_FILES go into the same
repository. AXES: the axes with no form, each with "n/a: <reason>"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = 'from django.db import models\n\n\nclass Customer(models.Model):\n    name = models.CharField(max_length=100)\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Order(models.Model):\n    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")\n    total = models.IntegerField(default=0)\n    external_ref = models.CharField(max_length=40)\n    created = models.DateTimeField(auto_now_add=True)\n    data = models.JSONField(default=dict)\n\n    @property\n    def paid(self):\n        return Payment.objects.filter(order=self).count()\n\n    @property\n    def first_line(self):\n        return self.lines.first()\n\n\nclass Payment(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")\n    amount = models.IntegerField(default=0)\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Line(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Asset(models.Model):\n    created = models.DateTimeField(auto_now_add=True)\n\n    def delete(self, *args, **kwargs):\n        self.remove_file()\n        return super().delete(*args, **kwargs)\n'
SUPPORT_FILES = {"shop/__init__.py": "", "shop/models.py": MODELS,
                 "shop/serializers.py": "from rest_framework import serializers\n\n\n"
                                        "class OrderSerializer(serializers.Serializer):\n    pass\n"}

FORMS = [
    Form('SIMILAR_QUERY/same-rows', 'naming: the same filter in two functions', FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef paid_orders(customer):  # <-\n    return list(Order.objects.filter(customer=customer, total__gt=0, external_ref='x'))\n\n\ndef big_orders(customer):\n    return list(Order.objects.filter(customer=customer, total__gt=0, external_ref='x'))\n"),
    Form('SIMILAR_QUERY/same-rows', 'arguments: one row versus a batch by keys', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef one(customer, ref):\n    return Order.objects.filter(customer=customer, external_ref=ref).first()\n\n\ndef batch(customer, refs):\n    return list(Order.objects.filter(customer=customer, external_ref__in=refs))\n'),
    Form('SIMILAR_QUERY/same-rows', 'wrapping: the old function is deprecated', NOT_FLAGGED, "import warnings\n\nfrom shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef old_orders(customer):\n    warnings.warn('use new_orders', DeprecationWarning)\n    return list(Order.objects.filter(customer=customer, total__gt=3, external_ref='d'))\n\n\ndef new_orders(customer):\n    return list(Order.objects.filter(customer=customer, total__gt=3, external_ref='d'))\n"),
    Form('SIMILAR_QUERY/same-check', 'naming: the same exists() in two functions', FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef has_paid(customer):  # <-\n    return Order.objects.filter(customer=customer, total__gt=0, external_ref='x').exists()\n\n\ndef can_ship(customer):\n    return Order.objects.filter(customer=customer, total__gt=0, external_ref='x').exists()\n"),
    Form('SIMILAR_QUERY/same-check', 'arguments: the conditions in another order, count() > 0 against exists()', FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef has_big(customer):  # <-\n    return Order.objects.filter(external_ref='q', total__gt=0, customer=customer).count() > 0\n\n\ndef can_ship(customer):\n    return Order.objects.filter(customer=customer, total__gt=0, external_ref='q').exists()\n"),
    Form('SIMILAR_QUERY/same-check', 'async: aexists() against exists()', FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\nasync def has_big(customer):  # <-\n    return await Order.objects.filter(customer=customer, total__gt=0, external_ref='r').aexists()\n\n\ndef can_ship(customer):\n    return Order.objects.filter(customer=customer, total__gt=0, external_ref='r').exists()\n"),
    Form('SIMILAR_QUERY/same-check', 'binding: a check and a list of rows', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef has_paid(customer):\n    return Order.objects.filter(customer=customer, total__lt=0, external_ref='y').exists()\n\n\ndef paid(customer):\n    return list(Order.objects.filter(customer=customer, total__lt=0, external_ref='y'))\n"),
    Form('SIMILAR_QUERY/same-write', 'naming: the same delete() in two functions', FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef drop(customer):  # <-\n    Order.objects.filter(customer=customer, total__gt=5, external_ref='z').delete()\n\n\ndef drop_all(customer):\n    Order.objects.filter(customer=customer, total__gt=5, external_ref='z').delete()\n"),
    Form('SIMILAR_QUERY/same-write', 'wrapping: test', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef test_drop(customer):\n    Order.objects.filter(customer=customer, total__gt=7, external_ref='w').delete()\n\n\ndef test_drop_all(customer):\n    Order.objects.filter(customer=customer, total__gt=7, external_ref='w').delete()\n", 'shop/tests/test_{n}.py'),
    Form('SIMILAR_QUERY/same-rows', 'arguments: keys from subqueries of different models', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef customer_lines():\n    keys = Customer.objects.filter(name='a').values('id')\n    return list(Line.objects.filter(order__in=Subquery(keys), created__gte=1))\n\n\ndef payment_lines():\n    keys = Payment.objects.filter(amount=1).values('order_id')\n    return list(Line.objects.filter(order__in=Subquery(keys), created__gte=1))\n"),
    Form('SIMILAR_QUERY/same-rows', 'arguments: content types of different models', NOT_FLAGGED, 'from django.contrib.contenttypes.models import ContentType\n\nfrom shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef of_customer(pk):\n    return list(Asset.objects.filter(kind=ContentType.objects.get_for_model(Customer), owner_id=pk))\n\n\ndef of_order(pk):\n    return list(Asset.objects.filter(kind=ContentType.objects.get_for_model(Order), owner_id=pk))\n'),
    Form('SIMILAR_QUERY/same-write', 'async: a read and an adelete() of the same rows', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\nasync def orders_of(customer, refs):\n    return list(Order.objects.filter(customer=customer, external_ref__in=refs))\n\n\nasync def drop_orders(customer, refs):\n    return await Order.objects.filter(customer=customer, external_ref__in=refs).adelete()\n'),
    Form('SIMILAR_QUERY/same-rows', 'async: sync and async twin of one query', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef paid_orders(customer):\n    return list(Order.objects.filter(customer=customer, total__gt=0, external_ref='t'))\n\n\nasync def apaid_orders(customer):\n    return [order async for order in Order.objects.filter(customer=customer, total__gt=0, external_ref='t')]\n"),
]

# ---------- the side of a condition ----------
SIDES = """from django.db.models import Q

from shop.models import Asset, Customer, Line, Order, Payment


def first(customer, refs, day):{mark}
    return list(Order.objects.{one})


def second(customer, refs, day):
    return list(Order.objects.{other})
"""
FORMS += [
    Form("SIMILAR_QUERY/same-rows", "arguments: " + name, FLAGGED if flagged else NOT_FLAGGED, SIDES.format(mark="  # <-" if flagged else "", one=one, other=other))
    for name, one, other, flagged in (
        ("filter() and exclude() of the same constant", "filter(customer=customer, external_ref='new')", "filter(customer=customer).exclude(external_ref='new')", False),
        ("filter() and ~Q() of the same constant", "filter(customer=customer, external_ref='new')", "filter(~Q(external_ref='new'), customer=customer)", False),
        ("Q() with two constants", "filter(Q(external_ref='new'), customer=customer)", "filter(Q(external_ref='old'), customer=customer)", False),
        ("the constant is one of those left out", "filter(customer=customer, external_ref='new')", "filter(customer=customer).exclude(external_ref__in=['new', 'old'])", False),
        ("the same list taken and left out", "filter(total__gt=7, external_ref__in=refs)", "filter(total__gt=7).exclude(external_ref__in=refs)", False),
        ("one value of a parameter taken and left out", "filter(total__gt=7, created=day)", "filter(total__gt=7).exclude(created=day)", False),
        ("a constant and the rows of a model left out", "filter(external_ref='new', customer='a')", "filter(external_ref='new').exclude(customer__in=Customer.objects.all())", False),
        ("rows of two models, one of them left out", "filter(total__gt=7, line__in=Line.objects.all())", "filter(total__gt=7).exclude(line__in=Payment.objects.all())", False),
        ("two constants left out by one exclude() each", "filter(customer=customer).exclude(external_ref='new')", "filter(customer=customer).exclude(external_ref='old')", False),
        ("exclude() of one constant and the list of the others", "filter(customer=customer).exclude(external_ref='done')", "filter(customer=customer, external_ref__in=['new', 'open'])", True),
        ("the same condition left out in two ways", "filter(customer=customer).exclude(external_ref='new')", "filter(~Q(external_ref='new'), customer=customer)", True),
        ("two exclude() and one with both constants", "filter(customer=customer).exclude(external_ref='new').exclude(external_ref='old')", "filter(customer=customer).exclude(external_ref__in=['old', 'new'])", True),
        ("a named constant and a text left out", "filter(customer=customer).exclude(external_ref=Order.NEW)", "filter(customer=customer).exclude(external_ref='new')", True),
        ("one constant left out under two names", "filter(customer=customer).exclude(external_ref=Order.NEW)", "filter(~Q(external_ref=Payment.Refs.NEW), customer=customer)", True),
        ("two named constants left out", "filter(customer=customer).exclude(external_ref=Order.NEW)", "filter(customer=customer).exclude(external_ref=Order.OLD)", False),
        ("no value left out under the two names of a key", "filter(external_ref='new').exclude(customer=None)", "filter(external_ref='new').exclude(customer_id=None)", True),
        ("a constant and a value of the caller left out", "filter(customer=customer).exclude(external_ref='new')", "filter(customer=customer).exclude(external_ref=refs)", True),
        ("the same list left out in two ways", "filter(total__gt=7).exclude(external_ref__in=refs)", "filter(~Q(external_ref__in=refs), total__gt=7)", True),
        ("rows both conditions fit are left out, and rows one of them fits", "filter(total__gt=7).exclude(external_ref='new', customer=customer)", "filter(total__gt=7).exclude(external_ref='new').exclude(customer=customer)", False),
        ("one row by a key and a batch inside Q()", "filter(external_ref='new', customer=customer)", "filter(Q(customer__in=Customer.objects.filter(name='a')) | Q(customer__in=refs), external_ref='new')", False),
        ("a batch by keys inside Q() and without it", "filter(external_ref='new', customer__in=refs)", "filter(Q(customer__in=refs), external_ref='new')", True),
        ("True left out is False taken", "filter(customer=customer).exclude(created__isnull=True)", "filter(customer=customer, created__isnull=False)", True),
        ("a double no", "filter(customer=customer).exclude(~Q(external_ref='new'))", "filter(customer=customer, external_ref='new')", True),
        ("the rows that go and the rows that stay, two lists", "filter(total__gt=7, external_ref__in=refs)", "filter(total__gt=7).exclude(external_ref__in=[ref.strip() for ref in refs])", True),
    )
] + [
    Form("SIMILAR_QUERY/same-rows", "binding: another read of the function has the constant of the first", FLAGGED, """from shop.models import Asset, Customer, Line, Order, Payment


def first(customer):  # <-
    old = Order.objects.filter(customer=customer).exclude(external_ref='new')
    return list(Order.objects.filter(customer=customer, external_ref='new')), old


def second(customer):
    return list(Order.objects.filter(customer=customer, external_ref='new'))
"""),
]

AXES = {'SIMILAR_QUERY/same-check': {'arguments': 'n/a: forms of same-rows',
                              'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets yet',
                              'iteration': 'n/a: not a loop form',
                              'js': 'n/a: Django ORM is Python only',
                              'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                              'receiver': 'n/a: Model.objects, self.model.objects and local querysets are one helper '
                                          '(function_query_prints)',
                              'strings': 'n/a: no text is built; the method and the receiver decide the form',
                              'wrapping': 'n/a: forms of same-write (tests)'},
 'SIMILAR_QUERY/same-rows': {'binding': 'n/a: forms of same-check',
                             'iteration': 'n/a: not a loop form',
                             'js': 'n/a: Django ORM is Python only',
                             'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                             'receiver': 'n/a: Model.objects, self.model.objects and local querysets are one helper '
                                         '(function_query_prints)',
                             'strings': 'n/a: no text is built; the method and the receiver decide the form'},
 'SIMILAR_QUERY/same-write': {'arguments': 'n/a: forms of same-rows',
                              'binding': 'n/a: forms of same-check',
                              'iteration': 'n/a: not a loop form',
                              'js': 'n/a: Django ORM is Python only',
                              'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
                              'receiver': 'n/a: Model.objects, self.model.objects and local querysets are one helper '
                                          '(function_query_prints)',
                              'strings': 'n/a: no text is built; the method and the receiver decide the form'}}
