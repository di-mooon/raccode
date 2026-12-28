"""Forms of the AGGREGATE_IN_PYTHON sub-rules (an aggregate computed in Python over rows): data for ci/unit/test_review_checks__forms.py.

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
    Form('AGGREGATE_IN_PYTHON/sum-over-rows', 'naming: sum over a generator', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef total(customer):\n    return sum(o.total for o in Order.objects.filter(total__gt=0))  # <-\n'),
    Form('AGGREGATE_IN_PYTHON/sum-over-rows', 'wrapping: management command', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef handle(customer):\n    return sum(o.total for o in Order.objects.filter(customer=customer))\n', 'shop/management/commands/total_{n}.py'),
    Form('AGGREGATE_IN_PYTHON/any-over-rows', 'naming: any over a generator', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef has_big(customer):\n    return any(o.total > 100 for o in Order.objects.filter(total__gt=0))  # <-\n'),
    Form('AGGREGATE_IN_PYTHON/any-over-rows', 'receiver: a Python list', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef has_big(totals):\n    return any(t > 100 for t in totals)\n'),
    Form('AGGREGATE_IN_PYTHON/loop-accumulator', 'naming: += in a loop over rows', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef total(customer):\n    result = 0\n    orders = Order.objects.filter(total__gt=0)\n    for o in orders:\n        result += o.total  # <-\n    return result\n'),
    Form('AGGREGATE_IN_PYTHON/loop-accumulator', 'binding: list concatenation', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef refs(customer):\n    found = []\n    rows = Order.objects.filter(customer=customer).values_list('data', flat=True)\n    for ref in rows:\n        found += ref\n    return found\n"),
    Form('AGGREGATE_IN_PYTHON/any-over-rows', 'wrapping: prefetch_related_objects fills the relation first', NOT_FLAGGED, "from django.db.models import prefetch_related_objects\n\nfrom shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef has_big(order):\n    prefetch_related_objects([order], 'payments')\n    return any(p.amount > 10 for p in order.payments.all())\n"),
    Form('AGGREGATE_IN_PYTHON/any-over-rows', 'naming: a method of each row under a conditional', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef ready(customer):\n    return all(o.customer.is_ready() if o.customer else False for o in Order.objects.filter(customer=customer))\n'),
    Form('AGGREGATE_IN_PYTHON/sum-over-rows', 'iteration: groups the database already counted', NOT_FLAGGED, "from shop.models import Asset, Customer, Line, Order, Payment\n\n\nfrom django.db.models import Count\n\n\ndef span():\n    counts = Order.objects.values('created').annotate(c=Count('id')).values('created', 'c')\n    months = [c['created'] for c in counts]\n    return max(months)\n"),
    Form('AGGREGATE_IN_PYTHON/sum-over-rows', 'iteration: rows the callers pass, the query is a fallback', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef paid(order, payments=None):\n    if payments is None:\n        payments = order.payments.all()\n    return sum(p.amount for p in payments)\n'),
    Form('AGGREGATE_IN_PYTHON/any-over-rows', 'iteration: rows the function iterates anyway', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef walk(customer, links):\n    orders = Order.objects.filter(customer=customer)\n    if all(o.total > 0 for o in orders):\n        for order in orders:\n            links.append(order.pk)\n    return links\n'),
    Form('AGGREGATE_IN_PYTHON/sum-over-rows', 'wrapping: comment says the rows come from the prefetch cache', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef total(customer):\n    # .all() hits the prefetch cache in list views\n    return sum(o.total for o in customer.orders.all())\n'),
    Form('AGGREGATE_IN_PYTHON/sum-over-rows', 'iteration: a queryset name used only for the sum', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef total(customer):\n    orders = Order.objects.filter(total__gt=0)\n    return sum(o.total for o in orders)  # <-\n'),
    Form('AGGREGATE_IN_PYTHON/source-not-proven', 'iteration: rows not proven to grow with a table (another function gets them and may walk them)', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef total(check):\n    orders = Order.objects.all()\n    check(orders)\n    return sum(o.total for o in orders)  # <-\n'),
    Form('AGGREGATE_IN_PYTHON/source-not-proven', 'wrapping: a test file (a fact: a few rows), no finding', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef test_total(customer):\n    return sum(o.total for o in Order.objects.filter(customer=customer))\n', 'shop/tests/test_{n}.py'),
    Form('AGGREGATE_IN_PYTHON/rows-of-one-object', 'iteration: a filter by one parent', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef total(customer):\n    return sum(o.total for o in Order.objects.filter(customer=customer))  # <-\n'),
    Form('AGGREGATE_IN_PYTHON/rows-of-one-object', 'binding: the rows are walked again', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef total(customer):\n    orders = Order.objects.filter(customer=customer)\n    for order in orders:\n        print(order.external_ref)\n    return sum(o.total for o in orders)\n'),
    Form('AGGREGATE_IN_PYTHON/sum-over-rows', 'binding: a list of a column of the rows', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef lowest():\n    orders = Order.objects.all()\n    totals = [order.total for order in orders]\n    return min(totals)  # <-\n'),
    Form('AGGREGATE_IN_PYTHON/rows-of-one-object', 'wrapping: a lambda in a table of the module', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\nCOLUMNS = {\n    "total": lambda customer: sum(o.total for o in Order.objects.filter(customer=customer)),  # <-\n}\n'),
    Form('AGGREGATE_IN_PYTHON/one-condition-open', 'binding: another function prefetches the rows', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef load():\n    return Customer.objects.prefetch_related("orders")\n\n\ndef total(customer: Customer):\n    return sum(o.total for o in customer.orders.all())  # <-\n'),
    Form('AGGREGATE_IN_PYTHON/one-condition-open', 'binding: the function itself prefetches the rows', NOT_FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef total(pk):\n    customer = Customer.objects.prefetch_related("orders").get(pk=pk)\n    return sum(o.total for o in customer.orders.all())\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'naming: sum() over all orders', FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    print(sum(order.total for order in Order.objects.all()))  # <-\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'receiver: a name holds the orders', FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    orders = Order.objects.all()\n    print(sum(order.total for order in orders))  # <-\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'arguments: a function of the project closes each order', NOT_FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    print(sum(close(order) for order in Order.objects.all()))\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'arguments: a function of the project makes the key', NOT_FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    print(max(Order.objects.all(), key=lambda order: close(order)))\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'arguments: int() of the value', FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    print(sum(int(order.total) for order in Order.objects.all()))  # <-\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'binding: the orders of one customer', NOT_FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    print(sum(order.total for order in Order.objects.filter(customer=customer)))\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'arguments: a function of the project is the key', NOT_FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    print(max(Order.objects.all(), key=close))\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'receiver: a list of what a function of the project gave', NOT_FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    values = [close(order) for order in Order.objects.all()]\n    print(sum(values))\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('AGGREGATE_IN_PYTHON/aggregate-over-long-table', 'receiver: a list of the totals', FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef close(order):\n    order.closed = True\n    return order.total\n\n\ndef totals(request, customer):\n    values = [order.total for order in Order.objects.all()]\n    print(sum(values))  # <-\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
]

# ---------- rows of the object a serializer gets: loaded where the object is made ----------
SHELF = ("from django.db import models\nfrom rest_framework import serializers\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n\n\n"
         "class ShelfManager(models.Manager):\n    def with_boxes(self):\n        return self.get_queryset().prefetch_related(models.Prefetch('boxes', queryset=Box.objects.all()))\n\n\n"
         "class Shelf(models.Model):\n    name = models.CharField(max_length=9)\n    objects = ShelfManager()\n\n\n"
         "class Box(models.Model):\n    shelf = models.ForeignKey(Shelf, on_delete=models.CASCADE, related_name='boxes')\n    weight = models.IntegerField(default=0)\n\n\n"
         "class ShelfSerializer(serializers.ModelSerializer):\n    odd = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Shelf\n        fields = ['id', 'odd']\n\n"
         "    def get_odd(self, obj):\n        return sum(1 for box in obj.boxes.all() if box.weight & 1 == 1){mark}\n\n\n"
         "class OneShelf(APIView):\n    def get(self, request, pk):\n        shelf = Shelf.objects.with_boxes().get(pk=pk)\n        return Response(ShelfSerializer(shelf).data)\n")
SHORT = "\n\nclass ShortShelfSerializer(ShelfSerializer):\n    def get_odd(self, obj):\n        return self.context['odd'].get(obj.pk, 0)\n"
SHELVES = "\n\nclass Shelves(APIView):\n    def get(self, request):\n        return Response({}(Shelf.objects.all(), many=True, context={{'odd': {{}}}}).data)\n"
LAST_SHELF = "\n\nclass LastShelf(APIView):\n    def get(self, request):\n        return Response(ShelfSerializer(Shelf.objects.last()).data)\n"
FORMS += [
    Form("AGGREGATE_IN_PYTHON/one-condition-open", "binding: " + name, FLAGGED if mark else NOT_FLAGGED, SHELF.replace("{mark}", mark) + rest, "shop/shelves.py")
    for name, rest, mark in (
        ("a method of the manager loads the rows of the one object", "", ""),
        ("the list has a serializer below with a method of its own", SHORT + SHELVES.format("ShortShelfSerializer"), ""),
        ("one of two views loads the rows", LAST_SHELF, "  # <-"),
        ("the list uses the same serializer and loads nothing", SHELVES.format("ShelfSerializer"), "  # <-"),
    )
]

AXES = {'AGGREGATE_IN_PYTHON/aggregate-over-long-table': {'iteration': 'n/a: the same check as sum-over-rows, whose forms have it', 'wrapping': 'n/a: the same check as sum-over-rows, whose forms have it', 'strings': 'n/a: the same check as sum-over-rows, whose forms have it', 'async': 'n/a: the same check as sum-over-rows, whose forms have it', 'py2': 'n/a: the same check as sum-over-rows, whose forms have it', 'js': 'n/a: the same check as sum-over-rows, whose forms have it'},
        'AGGREGATE_IN_PYTHON/one-condition-open': {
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
    'AGGREGATE_IN_PYTHON/any-over-rows': {'arguments': 'n/a: the aggregate takes the rows as its one argument',
                                       'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method '
                                                'sets yet',
                                       'binding': 'n/a: forms of loop-accumulator',
                                       'iteration': 'n/a: a generator and a list comprehension are the same helper',
                                       'js': 'n/a: Django ORM is Python only',
                                       'py2': 'n/a: a file that does not parse under Python 3 is not checked by '
                                              'the AST checks',
                                       'strings': 'n/a: no text is built; the method and the receiver decide the '
                                                  'form',
                                       'wrapping': 'n/a: forms of sum-over-rows (management command)'},
 'AGGREGATE_IN_PYTHON/loop-accumulator': {'arguments': 'n/a: the aggregate takes the rows as its one argument',
                                          'async': 'n/a: async ORM methods (aget, acount) are not in the ORM '
                                                   'method sets yet',
                                          'iteration': 'n/a: a generator and a list comprehension are the same '
                                                       'helper',
                                          'js': 'n/a: Django ORM is Python only',
                                          'py2': 'n/a: a file that does not parse under Python 3 is not checked by '
                                                 'the AST checks',
                                          'receiver': 'n/a: the rows of Model.objects or a queryset variable (one '
                                                      'helper, is_rows)',
                                          'strings': 'n/a: no text is built; the method and the receiver decide '
                                                     'the form',
                                          'wrapping': 'n/a: forms of sum-over-rows (management command)'},
 'AGGREGATE_IN_PYTHON/sum-over-rows': {'arguments': 'n/a: the aggregate takes the rows as its one argument',
                                       'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method '
                                                'sets yet',
                                       'binding': 'n/a: forms of loop-accumulator',
                                       'iteration': 'n/a: a generator and a list comprehension are the same helper',
                                       'js': 'n/a: Django ORM is Python only',
                                       'py2': 'n/a: a file that does not parse under Python 3 is not checked by '
                                              'the AST checks',
                                       'receiver': 'n/a: the rows of Model.objects or a queryset variable (one '
                                                   'helper, is_rows)',
                                       'strings': 'n/a: no text is built; the method and the receiver decide the '
                                                  'form'},
 'AGGREGATE_IN_PYTHON/rows-of-one-object': {'arguments': 'n/a: the arguments do not change whose rows they are',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the aggregate is the one of the other sub-rules; only the source of the rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built',
  'wrapping': 'n/a: the wrapping exemptions are shared with the other sub-rules'},
 'AGGREGATE_IN_PYTHON/source-not-proven': {'arguments': 'n/a: the arguments do not change whether the source is proven',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'binding': 'n/a: the binding is the one of the other sub-rules',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the query or read is the one of the other sub-rules; only the source of the '
            'rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built'}}
