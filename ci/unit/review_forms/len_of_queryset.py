"""Forms of the LEN_OF_QUERYSET sub-rules (len() of a queryset): data for ci/unit/test_review_checks__forms.py.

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
    Form('LEN_OF_QUERYSET/len-of-query', 'naming: len of Model.objects.filter', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef has_orders(customer):\n    return len(Order.objects.filter(total__gt=0)) > 0  # <-\n'),
    Form('LEN_OF_QUERYSET/len-of-query', 'binding: bulk_create result', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef store(rows):\n    return len(Order.objects.bulk_create(rows))\n'),
    Form('LEN_OF_QUERYSET/len-of-query', 'receiver: Python set of a wrapper', NOT_FLAGGED, 'from django.db import models\n\n\nclass SafeSet:\n    def __init__(self):\n        self._set = set()\n\n    def __len__(self):\n        return len(self._set)\n'),
    Form('LEN_OF_QUERYSET/len-of-query', 'receiver: SDK list call', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef count_projects(client):\n    projects = client.orders.list()\n    return len(projects)\n'),
    Form('LEN_OF_QUERYSET/len-of-query', 'receiver: self.objects of a list class', NOT_FLAGGED, 'from django.db import models\n\n\nclass RequestList:\n    def single(self):\n        return len(self.objects) == 1\n'),
    Form('LEN_OF_QUERYSET/len-of-relation', 'naming: len of row.relation.all()', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef lines():\n    return [len(order.lines.all()) for order in Order.objects.all()]  # <-\n'),
    Form('LEN_OF_QUERYSET/len-of-relation', 'receiver: buffer of a related name', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef size(order):\n    return len(order.lines.getbuffer())\n'),
    Form('LEN_OF_QUERYSET/len-of-relation', 'receiver: bare x_set attribute (a related manager has no len)', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\nclass Segment:\n    def frame_count(self):\n        return len(self.frame_set)\n'),
    Form('LEN_OF_QUERYSET/source-not-proven', 'iteration: rows not proven to grow with a table (a parameter, one parent, children of one object)', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef lines(order):\n    return len(order.lines.all())  # <-\n'),
    Form('LEN_OF_QUERYSET/source-not-proven', 'wrapping: a test file (a fact: a few rows), no finding', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef test_lines(order):\n    return len(order.lines.all())\n', 'shop/tests/test_{n}.py'),
    Form('LEN_OF_QUERYSET/one-condition-open', 'binding: another function prefetches the rows', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef load():\n    return Order.objects.prefetch_related("lines")\n\n\ndef lines(order: Order):\n    return len(order.lines.all())  # <-\n'),
    Form('LEN_OF_QUERYSET/one-condition-open', 'binding: the function itself prefetches the rows', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef lines(pk):\n    order = Order.objects.prefetch_related("lines").get(pk=pk)\n    return len(order.lines.all())\n'),
]

AXES = {'LEN_OF_QUERYSET/one-condition-open': {
        'arguments': 'n/a: the arguments do not change what is proven',
        'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets yet',
        'js': 'n/a: Django ORM is Python only',
        'naming': 'n/a: the names are those of the other sub-rules',
        'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
        'strings': 'n/a: no text is built',
        'receiver': 'n/a: one receiver test for all sub-rules',
        'wrapping': 'n/a: one wrapping test for all sub-rules',
        'iteration': 'n/a: one iteration helper for all sub-rules',
    },
    'LEN_OF_QUERYSET/len-of-query': {'arguments': 'n/a: len() takes one argument',
                                  'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets '
                                           'yet',
                                  'iteration': 'n/a: len() is not a loop form',
                                  'js': 'n/a: Django ORM is Python only',
                                  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST '
                                         'checks',
                                  'strings': 'n/a: no text is built; the method and the receiver decide the form',
                                  'wrapping': 'n/a: no wrapper changes len()'},
 'LEN_OF_QUERYSET/len-of-relation': {'arguments': 'n/a: len() takes one argument',
                                     'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method '
                                              'sets yet',
                                     'binding': 'n/a: forms of len-of-query (bulk_create result)',
                                     'iteration': 'n/a: len() is not a loop form',
                                     'js': 'n/a: Django ORM is Python only',
                                     'py2': 'n/a: a file that does not parse under Python 3 is not checked by the '
                                            'AST checks',
                                     'strings': 'n/a: no text is built; the method and the receiver decide the '
                                                'form',
                                     'wrapping': 'n/a: no wrapper changes len()'},
 'LEN_OF_QUERYSET/source-not-proven': {'arguments': 'n/a: the arguments do not change whether the source is proven',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'binding': 'n/a: the binding is the one of the other sub-rules',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the query or read is the one of the other sub-rules; only the source of the '
            'rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built'}}
