"""Forms of the UNINDEXED_FILTER sub-rules (a lookup on a column without an index of a growing table): data for ci/unit/test_review_checks__forms.py.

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
                                        "class OrderSerializer(serializers.Serializer):\n    pass\n",
                 "shop/views.py": "from django.http import HttpResponse\n\nfrom shop.models import Order\n\n\n"
                                  "def add_order(request):\n"
                                  "    Order.objects.create(external_ref=request.POST['ref'], customer_id=request.POST['customer'])\n"
                                  "    return HttpResponse(status=201)\n",
                 "shop/urls.py": "from django.urls import path\n\nfrom shop import views\n\n"
                                 "urlpatterns = [path('orders/', views.add_order)]\n"}

FORMS = [
    Form('UNINDEXED_FILTER/filter-unindexed', 'naming: filter by an unindexed field', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef find(ref):\n    return list(Order.objects.filter(external_ref=ref))  # <-\n'),
    Form('UNINDEXED_FILTER/filter-unindexed', 'arguments: ilike lookup', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef find(ref):\n    return list(Order.objects.filter(external_ref__ilike=ref))\n'),
    Form('UNINDEXED_FILTER/filter-unindexed', 'wrapping: management command', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef handle(ref):\n    return list(Order.objects.filter(external_ref=ref))\n', 'shop/management/commands/find_{n}.py'),
    Form('UNINDEXED_FILTER/filter-unindexed', 'wrapping: periodic cleanup', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef cleanup_old_orders(ref):\n    Order.objects.filter(external_ref=ref).delete()\n'),
    Form('UNINDEXED_FILTER/order-unindexed', 'naming: order_by an unindexed field', FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef latest():\n    return list(Order.objects.order_by('external_ref')[:10])  # <-\n"),
    Form('UNINDEXED_FILTER/order-unindexed', 'binding: sorting the rows a filter found', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef latest(customer):\n    return list(Order.objects.filter(customer=customer).order_by('external_ref'))\n"),
    Form('UNINDEXED_FILTER/filter-unindexed', 'wrapping: daily scheduled task', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\n@scheduled_task(ScheduledTask.DAILY)\ndef refs(ref):\n    return list(Order.objects.filter(external_ref=ref))\n'),
    Form('UNINDEXED_FILTER/filter-unindexed', 'wrapping: deletes rows older than a cutoff', NOT_FLAGGED, 'from django.utils import timezone\n\nfrom shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef sweep(ref):\n    threshold = timezone.now() - 30\n    Order.objects.filter(external_ref=ref, created__lt=threshold).delete()\n'),
    Form('UNINDEXED_FILTER/order-unindexed', 'receiver: a manager method narrows first', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef of_customer(customer):\n    return list(Order.objects.owned_by(customer).order_by('external_ref'))\n"),
    Form('UNINDEXED_FILTER/filter-unindexed', 'arguments: an indexed key of a related row narrows the query', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef find(ref, customers):\n    return list(Payment.objects.filter(order__customer__in=customers, amount=ref))\n'),
    Form('UNINDEXED_FILTER/filter-unindexed', 'arguments: an exact and a pattern condition', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef find(ref, text):\n    return list(Order.objects.filter(external_ref=ref, customer__name__icontains=text))  # <-\n'),
    Form('UNINDEXED_FILTER/source-not-proven', 'naming: no place of the project is known to add rows', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef paid(amount):\n    return list(Payment.objects.filter(amount=amount))  # <-\n'),
    Form('UNINDEXED_FILTER/source-not-proven', 'wrapping: a daily scheduled task', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\n@scheduled_task(ScheduledTask.DAILY)\ndef paid(amount):\n    return list(Payment.objects.filter(amount=amount))\n'),
]

AXES = {'UNINDEXED_FILTER/filter-unindexed': {'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method '
                                                'sets yet',
                                       'binding': 'n/a: forms of order-unindexed (narrowed by a filter)',
                                       'iteration': 'n/a: not a loop form',
                                       'js': 'n/a: Django ORM is Python only',
                                       'py2': 'n/a: a file that does not parse under Python 3 is not checked by '
                                              'the AST checks',
                                       'receiver': 'n/a: only Model.objects chains are checked (the model gives '
                                                   'the index)',
                                       'strings': 'n/a: no text is built; the method and the receiver decide the '
                                                  'form'},
 'UNINDEXED_FILTER/order-unindexed': {'arguments': 'n/a: the field names of order_by are the form',
                                      'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method '
                                               'sets yet',
                                      'iteration': 'n/a: not a loop form',
                                      'js': 'n/a: Django ORM is Python only',
                                      'py2': 'n/a: a file that does not parse under Python 3 is not checked by the '
                                             'AST checks',
                                      'receiver': 'n/a: only Model.objects chains are checked (the model gives the '
                                                  'index)',
                                      'strings': 'n/a: no text is built; the method and the receiver decide the '
                                                 'form',
                                      'wrapping': 'n/a: forms of filter-unindexed'},
 'UNINDEXED_FILTER/source-not-proven': {'arguments': 'n/a: forms of filter-unindexed',
                                        'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method '
                                                 'sets yet',
                                        'binding': 'n/a: forms of order-unindexed (narrowed by a filter)',
                                        'iteration': 'n/a: not a loop form',
                                        'js': 'n/a: Django ORM is Python only',
                                        'py2': 'n/a: a file that does not parse under Python 3 is not checked by '
                                               'the AST checks',
                                        'receiver': 'n/a: only Model.objects chains are checked (the model gives '
                                                    'the index)',
                                        'strings': 'n/a: no text is built; the method and the receiver decide the '
                                                   'form'}}
