"""Forms of the QUERY_IN_PROPERTY sub-rules (a model property that queries, read per row): data for ci/unit/test_review_checks__forms.py.

Each Form: rule id, "<axis>: <variant>", FLAGGED or NOT_FLAGGED, the module source, the file path
({n}: the form number; default app/form_<n>.py). A FLAGGED form is reported on every line marked # <- with
that rule id after "Rule:"; a NOT_FLAGGED form gets no finding of the code. SUPPORT_FILES go into the same
repository. AXES: the axes with no form, each with "n/a: <reason>"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = 'from django.db import models\n\n\nclass Customer(models.Model):\n    name = models.CharField(max_length=100)\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Order(models.Model):\n    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")\n    total = models.IntegerField(default=0)\n    external_ref = models.CharField(max_length=40)\n    created = models.DateTimeField(auto_now_add=True)\n    data = models.JSONField(default=dict)\n\n    @property\n    def paid(self):\n        return Payment.objects.filter(order=self).count()\n\n    @property\n    def first_line(self):\n        return self.lines.first()\n\n\nclass Payment(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")\n    amount = models.IntegerField(default=0)\n    created = models.DateTimeField(auto_now_add=True)\n\n    @property\n    def paid(self):\n        return {"id": str(self.pk), "amount": self.amount}\n\n\nclass Line(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Asset(models.Model):\n    created = models.DateTimeField(auto_now_add=True)\n\n    def delete(self, *args, **kwargs):\n        self.remove_file()\n        return super().delete(*args, **kwargs)\n'
SUPPORT_FILES = {"shop/__init__.py": "", "shop/models.py": MODELS,
                 "shop/tally.py": "class Tally:\n    def __init__(self, order):\n        self.order = order\n"
                                  "        self.paid = 0\n",
                 "shop/serializers.py": "from rest_framework import serializers\n\n\n"
                                        "class OrderSerializer(serializers.Serializer):\n    pass\n"}

FORMS = [
    Form('QUERY_IN_PROPERTY/query-property', 'naming: property running Model.objects', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef report(customer):\n    for order in Order.objects.filter(total__gt=0):\n        print(order.paid)  # <-\n'),
    Form('QUERY_IN_PROPERTY/query-property', 'naming: a property of that name on this model reads its columns only', NOT_FLAGGED, 'from shop.models import Payment\n\n\ndef report():\n    for payment in Payment.objects.filter(amount__gt=0):\n        print(payment.paid)\n'),
    Form('QUERY_IN_PROPERTY/query-property', 'iteration: small slice', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef report(customer):\n    for order in Order.objects.filter(customer=customer)[:3]:\n        print(order.paid)\n'),
    Form('QUERY_IN_PROPERTY/relation-property', 'naming: property reading a relation of self', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef report(customer):\n    for order in Order.objects.filter(total__gt=0):\n        print(order.first_line)  # <-\n'),
    Form('QUERY_IN_PROPERTY/relation-property', 'wrapping: management command', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef handle(customer):\n    for order in Order.objects.filter(customer=customer):\n        print(order.first_line)\n', 'shop/management/commands/report_{n}.py'),
    Form('QUERY_IN_PROPERTY/query-property', 'receiver: row of an unknown class, a plain class of the project sets the name in __init__', NOT_FLAGGED, 'from shop.models import Order\n\n\ndef report(tallies):\n    for tally in tallies.by_order.values():\n        print(tally.paid)\n'),
    Form('QUERY_IN_PROPERTY/query-property', 'receiver: row of a known model, a plain class of that name exists too', FLAGGED, 'from shop.models import Order\n\n\ndef report(customer):\n    for order in Order.objects.filter(total__gt=0):\n        print(order.paid)  # <-\n'),
    Form('QUERY_IN_PROPERTY/source-not-proven', 'iteration: each step sends an HTTP request, the query is not the cost', FLAGGED, 'import requests\n\nfrom shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef report(url):\n    for order in Order.objects.all():\n        requests.post(url, json={"paid": order.paid})  # <-\n'),
    Form('QUERY_IN_PROPERTY/source-not-proven', 'wrapping: a test file (a fact: a few rows), no finding', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef test_report(customer):\n    for order in Order.objects.filter(customer=customer):\n        print(order.paid)\n', 'shop/tests/test_{n}.py'),
    Form('QUERY_IN_PROPERTY/rows-of-one-object', 'iteration: a filter by one parent', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef report(customer):\n    for order in Order.objects.filter(customer=customer):\n        print(order.paid)  # <-\n'),
    Form('QUERY_IN_PROPERTY/rows-of-one-object', 'iteration: a unique key gives one row', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef report(pk):\n    for order in Order.objects.filter(pk=pk):\n        print(order.paid)\n'),
    Form('QUERY_IN_PROPERTY/one-condition-open', 'receiver: the rows come from an object of an unknown type', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef report(batch):\n    for order in batch.orders.all():\n        print(order.paid)  # <-\n'),
    Form('QUERY_IN_PROPERTY/one-condition-open', 'iteration: a slice gives a few rows', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef report():\n    for order in Order.objects.all()[:5]:\n        print(order.paid)\n'),
]

AXES = {'QUERY_IN_PROPERTY/one-condition-open': {
        'arguments': 'n/a: the arguments do not change what is proven',
        'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets yet',
        'binding': 'n/a: one binding helper for all sub-rules',
        'js': 'n/a: Django ORM is Python only',
        'naming': 'n/a: the names are those of the other sub-rules',
        'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
        'strings': 'n/a: no text is built',
        'receiver': 'n/a: one receiver test for all sub-rules',
        'wrapping': 'n/a: one wrapping test for all sub-rules',
    },
    'QUERY_IN_PROPERTY/query-property': {'arguments': 'n/a: a property takes no arguments',
                                      'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method '
                                               'sets yet',
                                      'binding': 'n/a: the loop row is the only binding',
                                      'js': 'n/a: Django ORM is Python only',
                                      'py2': 'n/a: a file that does not parse under Python 3 is not checked by the '
                                             'AST checks',
                                      'receiver': 'n/a: the receiver is the loop row; its model comes from the '
                                                  'loop queryset',
                                      'strings': 'n/a: no text is built; the method and the receiver decide the '
                                                 'form',
                                      'wrapping': 'n/a: forms of relation-property (management command)'},
 'QUERY_IN_PROPERTY/relation-property': {'arguments': 'n/a: a property takes no arguments',
                                         'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method '
                                                  'sets yet',
                                         'binding': 'n/a: the loop row is the only binding',
                                         'iteration': 'n/a: forms of query-property (small slice)',
                                         'js': 'n/a: Django ORM is Python only',
                                         'py2': 'n/a: a file that does not parse under Python 3 is not checked by '
                                                'the AST checks',
                                         'receiver': 'n/a: the receiver is the loop row; its model comes from the '
                                                     'loop queryset',
                                         'strings': 'n/a: no text is built; the method and the receiver decide the '
                                                    'form'},
 'QUERY_IN_PROPERTY/rows-of-one-object': {'arguments': 'n/a: the arguments do not change whose rows they are',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'binding': 'n/a: the binding is the one of the other sub-rules',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the query or read is the one of the other sub-rules; only the source of the '
            'rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built',
  'wrapping': 'n/a: the wrapping exemptions are shared with the other sub-rules'},
 'QUERY_IN_PROPERTY/source-not-proven': {'arguments': 'n/a: the arguments do not change whether the source is proven',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'binding': 'n/a: the binding is the one of the other sub-rules',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the query or read is the one of the other sub-rules; only the source of the '
            'rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built'}}
