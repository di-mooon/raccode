"""Rules about queries: a query in every pass, a value computed in Python, a list without a limit."""
from rule_forms.pairs import also, harmless, harmless_places, repaired, rule

MODELS = '''from django.conf import settings
from django.db import models


class Customer(models.Model):
    name = models.CharField(max_length=100)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class Order(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")
    total = models.IntegerField(default=0)
    status = models.CharField(max_length=20)
    external_ref = models.CharField(max_length=40)
    created_at = models.DateTimeField(auto_now_add=True)


class Line(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    amount = models.IntegerField(default=0)
'''
SERIALIZERS = '''from rest_framework import serializers

from shop.models import Customer, Order


class OrderSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.name")

    class Meta:
        model = Order
        fields = ["id", "total", "customer_name"]
'''
CREATE = '''from shop.models import Order


def place(request):
    return Order.objects.create(customer_id=request.POST["customer"], total=1)
'''
SHOP = {"shop/__init__.py": "", "shop/models.py": MODELS, "shop/serializers.py": SERIALIZERS, "shop/create.py": CREATE}

rule("QUERY_IN_LOOP", "shop/report.py", '''from shop.models import Customer, Order


def newest():
    result = {}
    for customer in Customer.objects.all():
        result[customer.pk] = Order.objects.filter(customer=customer).count()  # <-
    return result
''', SHOP)
repaired("one grouped query before the loop", ("    result = {}\n", "    result = {}\n    counts = dict(Order.objects.values_list(\"customer\").annotate(number=Count(\"pk\")))\n"),
         ("Order.objects.filter(customer=customer).count()", "counts.get(customer.pk, 0)"), ("from shop.models", "from django.db.models import Count\n\nfrom shop.models"))
repaired("annotate on the rows of the loop", ("Customer.objects.all()", "Customer.objects.annotate(number=Count(\"orders\"))"),
         ("Order.objects.filter(customer=customer).count()", "customer.number"), ("from shop.models", "from django.db.models import Count\n\nfrom shop.models"))
repaired("all rows taken once, grouped in Python", ("    result = {}\n    for customer in Customer.objects.all():\n        result[customer.pk] = Order.objects.filter(customer=customer).count()",
                                                    "    result = defaultdict(int)\n    for order in Order.objects.only(\"customer_id\"):\n        result[order.customer_id] += 1"), ("from shop.models", "from collections import defaultdict\n\nfrom shop.models"))
repaired("in_bulk before the loop", ("    result = {}\n", "    result = {}\n    first = Order.objects.in_bulk(Customer.objects.values_list(\"pk\", flat=True))\n"),
         ("Order.objects.filter(customer=customer).count()", "first.get(customer.pk)"))
repaired("the grouped query stands in a method of the manager", ("    result = {}\n", "    result = {}\n    counts = Order.objects.counts_by_customer()\n"), ("Order.objects.filter(customer=customer).count()", "counts.get(customer.pk, 0)"),
         {"shop/models.py": MODELS.replace("class Order(", "class OrderManager(models.Manager):\n    def counts_by_customer(self):\n        return dict(self.values_list(\"customer\").annotate(number=models.Count(\"pk\")))\n\n\nclass Order(").replace(
             "    created_at", "    objects = OrderManager()\n    created_at")})
repaired("a set of the keys, asked once", ("    result = {}\n", "    result = {}\n    known = set(Order.objects.values_list(\"customer_id\", flat=True))\n"),
         ("Order.objects.filter(customer=customer).count()", "customer.pk in known"))
harmless("a list of constants", ("Customer.objects.all()", "(\"new\", \"paid\")"), ("result[customer.pk] = Order.objects.filter(customer=customer)", "result[customer] = Order.objects.filter(status=customer)"))
harmless("three rows at most", ("Customer.objects.all()", "Customer.objects.all()[:3]"))
harmless("the queryset is only built, not run", (".count()", ""), ("result[customer.pk] =", "result[customer.pk] = customer and"))
harmless_places("test", "generated")

rule("QUERY_IN_LOOP/get-per-row", "shop/refresh.py", '''from shop.models import Line, Order


def totals(amount):
    result = []
    for line in Line.objects.filter(amount=amount):
        order = Order.objects.get(pk=line.order_id)  # <-
        result.append((line.pk, order.total))
    return result
''', SHOP)
also("first() after a filter", ("Order.objects.get(pk=line.order_id)", "Order.objects.filter(pk=line.order_id).first()"))
also("in a list", ("    result = []\n    for line in Line.objects.filter(amount=amount):\n        order = Order.objects.get(pk=line.order_id)\n        result.append((line.pk, order.total))\n    return result",
                   "    return [Order.objects.get(pk=line.order_id).total for line in Line.objects.filter(amount=amount)]"))
also("the keys come from values_list", ("for line in Line.objects.filter(amount=amount):", "for number in Line.objects.filter(amount=amount).values_list(\"order_id\", flat=True):"),
     ("line.order_id", "number"), ("line.pk", "number"))
also("the rows stand in a name", ("    for line in Line.objects.filter(amount=amount):", "    lines = Line.objects.filter(amount=amount)\n    for line in lines:"))
also("a missing row is an error", ("        order = Order.objects.get(pk=line.order_id)", "        try:\n            order = Order.objects.get(pk=line.order_id)\n        except Order.DoesNotExist:\n            raise ValueError(line.pk)"))
also("with select_related", ("Order.objects.get(", "Order.objects.select_related(\"customer\").get("))
also("numbered", ("for line in Line.objects.filter(amount=amount):", "for place, line in enumerate(Line.objects.filter(amount=amount)):"))
also("the related rows of one row", ("def totals(amount):", "def totals(order):"), ("Line.objects.filter(amount=amount)", "order.lines.all()"))
LOOP = "    for line in"
GET = "Order.objects.get(pk=line.order_id)"
repaired("select_related and the relation", ("Line.objects.filter(", "Line.objects.select_related(\"order\").filter("), (GET, "line.order"))
repaired("in_bulk before the loop", (LOOP, "    orders = Order.objects.in_bulk(Line.objects.filter(amount=amount).values_list(\"order_id\", flat=True))\n" + LOOP), (GET, "orders[line.order_id]"))
repaired("a dict of the rows before the loop", (LOOP, "    orders = {order.pk: order for order in Order.objects.filter(lines__amount=amount)}\n" + LOOP), (GET, "orders[line.order_id]"))
repaired("a dict read with get()", (LOOP, "    orders = {order.pk: order for order in Order.objects.filter(lines__amount=amount)}\n" + LOOP), (GET, "orders.get(line.order_id)"),
         ("result.append(", "if order is not None:\n            result.append("))
repaired("only the values are asked, once", ("    result = []\n    for line in Line.objects.filter(amount=amount):\n        order = Order.objects.get(pk=line.order_id)\n        result.append((line.pk, order.total))\n    return result",
                                             "    return list(Line.objects.filter(amount=amount).values_list(\"pk\", \"order__total\"))"))
repaired("the rows are loaded by a helper", ("def totals(", "def orders_of(amount):\n    return {order.pk: order for order in Order.objects.filter(lines__amount=amount)}\n\n\ndef totals("),
         (LOOP, "    orders = orders_of(amount)\n" + LOOP), (GET, "orders[line.order_id]"))
repaired("prefetched and read from the relation", ("Line.objects.filter(amount=amount)", "Line.objects.filter(amount=amount).prefetch_related(\"order\")"), (GET, "line.order"))
harmless("one row before the loop", (LOOP, "    order = Order.objects.get(pk=amount)\n" + LOOP), ("        order = Order.objects.get(pk=line.order_id)\n", ""))
harmless("get of a dict", ("def totals(amount):", "def totals(amount, orders):"), (GET, "orders.get(line.order_id)"))
harmless("three rows at most", ("Line.objects.filter(amount=amount)", "Line.objects.filter(amount=amount)[:3]"))
harmless_places("test", "generated")

rule("N_PLUS_ONE", "shop/report.py", '''from shop.models import Order


def names():
    result = []
    for order in Order.objects.filter(total__gt=0):
        result.append(order.customer.name)  # <-
    return result
''', SHOP)
repaired("select_related", ("Order.objects.filter(total__gt=0)", "Order.objects.filter(total__gt=0).select_related(\"customer\")"))
repaired("prefetch_related", ("Order.objects.filter(total__gt=0)", "Order.objects.prefetch_related(\"customer\").filter(total__gt=0)"))
repaired("select_related in the manager of the model", {"shop/models.py": MODELS.replace("class Order(", "class OrderManager(models.Manager):\n    def get_queryset(self):\n        return super().get_queryset().select_related(\"customer\")\n\n\nclass Order(").replace(
    "    created_at", "    objects = OrderManager()\n    created_at")})
repaired("the name comes with the row: values_list", ("    for order in Order.objects.filter(total__gt=0):\n        result.append(order.customer.name)",
                                                      "    for name in Order.objects.filter(total__gt=0).values_list(\"customer__name\", flat=True):\n        result.append(name)"))
repaired("annotate with F", ("Order.objects.filter(total__gt=0)", "Order.objects.filter(total__gt=0).annotate(customer_name=F(\"customer__name\"))"), ("order.customer.name", "order.customer_name"),
         ("from shop.models", "from django.db.models import F\n\nfrom shop.models"))
repaired("prefetch_related_objects before the loop", ("    result = []\n    for order in Order.objects.filter(total__gt=0):", "    result = []\n    orders = list(Order.objects.filter(total__gt=0))\n    prefetch_related_objects(orders, \"customer\")\n    for order in orders:"),
         ("from shop.models", "from django.db.models import prefetch_related_objects\n\nfrom shop.models"))
repaired("a helper that loads the relation", ("Order.objects.filter(total__gt=0)", "with_customer(Order.objects.filter(total__gt=0))"), ("from shop.models import Order\n", "from shop.loading import with_customer\nfrom shop.models import Order\n"),
         {"shop/loading.py": "def with_customer(orders):\n    return orders.select_related(\"customer\")\n"})
harmless("the key of the relation is on the row", ("order.customer.name", "order.customer_id"))
harmless("one row", ("Order.objects.filter(total__gt=0)", "Order.objects.filter(total__gt=0)[:1]"))
harmless_places("test", "generated")
ADMIN = '''from django.contrib import admin

from shop.models import Order


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "buyer")
{}
    def buyer(self, order):
        return {}
'''
LOADED = ("Order.objects.filter(total__gt=0)", "Order.objects.filter(total__gt=0).select_related(\"customer\")")   # the loop of the defect is repaired, the admin is what is left
URLS = {"shop/urls.py": "from django.urls import path\n\nfrom shop.create import place\n\nurlpatterns = [path(\"place/\", place)]\n"}   # a request adds the rows
also("a column of the admin list", LOADED, URLS, {"shop/admin.py": ADMIN.format("", "order.customer.name")})
also("a count in a column of the admin list", LOADED, URLS, {"shop/admin.py": ADMIN.format("", "order.lines.count()")})
repaired("the admin list: list_select_related", LOADED, URLS, {"shop/admin.py": ADMIN.format("    list_select_related = (\"customer\",)\n", "order.customer.name")})
repaired("the admin list: get_queryset with prefetch_related", LOADED, URLS, {"shop/admin.py": ADMIN.format("\n    def get_queryset(self, request):\n        return super().get_queryset(request).prefetch_related(\"lines\")\n", "len(order.lines.all())")})
harmless("the admin list: the key of the relation", LOADED, URLS, {"shop/admin.py": ADMIN.format("", "order.customer_id")})

rule("SAVE_IN_LOOP", "shop/jobs.py", '''from shop.models import Order


def close_all():
    for order in Order.objects.filter(status="paid"):
        order.status = "closed"
        order.save()  # <-
''', SHOP)
repaired("update of the queryset", ("    for order in Order.objects.filter(status=\"paid\"):\n        order.status = \"closed\"\n        order.save()", "    Order.objects.filter(status=\"paid\").update(status=\"closed\")"))
repaired("bulk_update after the loop", ("    for order in Order", "    changed = []\n    for order in Order"), ("        order.save()", "        changed.append(order)\n    Order.objects.bulk_update(changed, [\"status\"])"))
repaired("bulk_update in batches in a helper", ("        order.save()", "        changed.append(order)\n    store(changed)"), ("    for order in Order", "    changed = []\n    for order in Order"), ("def close_all", "def store(orders):\n    Order.objects.bulk_update(orders, [\"status\"], batch_size=500)\n\n\ndef close_all"))
repaired("a comprehension and bulk_update", ("    for order in Order.objects.filter(status=\"paid\"):\n        order.status = \"closed\"\n        order.save()",
                                             "    orders = [closed(order) for order in Order.objects.filter(status=\"paid\")]\n    Order.objects.bulk_update(orders, [\"status\"])"), ("def close_all", "def closed(order):\n    order.status = \"closed\"\n    return order\n\n\ndef close_all"))
repaired("a method of the queryset", ("    for order in Order.objects.filter(status=\"paid\"):\n        order.status = \"closed\"\n        order.save()", "    Order.objects.filter(status=\"paid\").close()"),
         {"shop/models.py": MODELS.replace("class Order(", "class OrderQuerySet(models.QuerySet):\n    def close(self):\n        return self.update(status=\"closed\")\n\n\nclass Order(").replace("    created_at", "    objects = OrderQuerySet.as_manager()\n    created_at")})
harmless("a mail for each row, the state after each mail", ("        order.status = \"closed\"\n", "        order.customer.user.email_user(\"closed\", \"your order\")\n        order.status = \"closed\"\n"))
harmless("not a model", ("Order.objects.filter(status=\"paid\")", "documents"), ("def close_all()", "def close_all(documents)"), ("order.status = \"closed\"", "order.title = \"closed\""))
harmless_places("test", "generated")

rule("QUERY_IN_PROPERTY", "shop/report.py", '''from shop.models import Order


def paid():
    result = []
    for order in Order.objects.filter(total__gt=0):
        result.append(order.line_count)  # <-
    return result
''', dict(SHOP, **{"shop/models.py": MODELS.replace("    created_at = models.DateTimeField(auto_now_add=True)\n", "    created_at = models.DateTimeField(auto_now_add=True)\n\n    @property\n    def line_count(self):\n        return self.lines.count()\n")}))
WITH_PROPERTY = "    created_at = models.DateTimeField(auto_now_add=True)\n\n    @property\n    def line_count(self):\n        return {}\n"
repaired("annotate under another name", ("Order.objects.filter(total__gt=0)", "Order.objects.filter(total__gt=0).annotate(number=Count(\"lines\"))"), ("order.line_count", "order.number"), ("from shop.models", "from django.db.models import Count\n\nfrom shop.models"))
repaired("the property reads the prefetched rows", ("Order.objects.filter(total__gt=0)", "Order.objects.filter(total__gt=0).prefetch_related(\"lines\")"),
         {"shop/models.py": MODELS.replace("    created_at = models.DateTimeField(auto_now_add=True)\n", WITH_PROPERTY.format("len(self.lines.all())"))})
repaired("the property reads a column", {"shop/models.py": MODELS.replace("    created_at = models.DateTimeField(auto_now_add=True)\n", "    number = models.IntegerField(default=0)\n" + WITH_PROPERTY.format("self.number"))})
repaired("one grouped query before the loop", ("    result = []\n", "    result = []\n    counts = dict(Line.objects.values_list(\"order\").annotate(number=Count(\"pk\")))\n"), ("order.line_count", "counts.get(order.pk, 0)"), ("import Order\n", "import Line, Order\n"), ("from shop.models", "from django.db.models import Count\n\nfrom shop.models"))
repaired("the property takes the annotation first", ("Order.objects.filter(total__gt=0)", "Order.objects.filter(total__gt=0).annotate(number=Count(\"lines\"))"), ("from shop.models", "from django.db.models import Count\n\nfrom shop.models"),
         {"shop/models.py": MODELS.replace("    created_at = models.DateTimeField(auto_now_add=True)\n", WITH_PROPERTY.format("self.number"))})
harmless("one row", ("    result = []\n    for order in Order.objects.filter(total__gt=0):\n        result.append(order.line_count)\n    return result", "    return Order.objects.get(pk=1).line_count"))
harmless_places("test", "generated")

rule("SERIALIZER_QUERY", "shop/serializers.py", '''from rest_framework import serializers

from shop.models import Customer


class CustomerSerializer(serializers.ModelSerializer):
    order_count = serializers.SerializerMethodField()

    class Meta:
        model = Customer
        fields = ["id", "order_count"]

    def get_order_count(self, customer):
        return customer.orders.count()  # <-
''', dict(SHOP, **{"shop/views.py": '''from rest_framework import viewsets

from shop.models import Customer
from shop.serializers import CustomerSerializer


class CustomerViewSet(viewsets.ModelViewSet):
    queryset = Customer.objects.all()
    serializer_class = CustomerSerializer
'''}))
VIEWS = dict(SHOP, **{})
CUSTOMER_VIEWS = '''from django.db.models import Count
from rest_framework import viewsets

from shop.models import Customer
from shop.serializers import CustomerSerializer


class CustomerViewSet(viewsets.ModelViewSet):
    queryset = Customer.objects.{}
    serializer_class = CustomerSerializer
'''
repaired("annotate in the view, a plain field", ("    order_count = serializers.SerializerMethodField()", "    order_count = serializers.IntegerField(read_only=True)"), ("\n    def get_order_count(self, customer):\n        return customer.orders.count()\n", ""),
         {"shop/views.py": CUSTOMER_VIEWS.format("annotate(order_count=Count(\"orders\"))")})
repaired("prefetch in the view, len of the rows", ("customer.orders.count()", "len(customer.orders.all())"), {"shop/views.py": CUSTOMER_VIEWS.format("prefetch_related(\"orders\")")})
repaired("prefetch in get_queryset of the view", ("customer.orders.count()", "len(customer.orders.all())"), {"shop/views.py": CUSTOMER_VIEWS.format("all()") + "\n    def get_queryset(self):\n        return super().get_queryset().prefetch_related(\"orders\")\n"})
repaired("the annotation read in the method", ("customer.orders.count()", "customer.number"), {"shop/views.py": CUSTOMER_VIEWS.format("annotate(number=Count(\"orders\"))")})
repaired("numbers for the whole list in the context", ("customer.orders.count()", "self.context[\"counts\"].get(customer.pk, 0)"), {"shop/views.py": CUSTOMER_VIEWS.format("all()") + "\n    def get_serializer_context(self):\n        counts = dict(Customer.objects.values_list(\"pk\").annotate(number=Count(\"orders\")))\n        return dict(super().get_serializer_context(), counts=counts)\n"})
repaired("a column of the model", ("customer.orders.count()", "customer.number"), {"shop/models.py": MODELS.replace("    name = models.CharField(max_length=100)\n", "    name = models.CharField(max_length=100)\n    number = models.IntegerField(default=0)\n")})
harmless("the serializer is used for one object only", {"shop/views.py": '''from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Customer
from shop.serializers import CustomerSerializer


class Me(APIView):
    def get(self, request):
        return Response(CustomerSerializer(Customer.objects.get(user=request.user)).data)
'''})
harmless_places("test", "generated")

rule("DRF_N_PLUS_ONE", "shop/views.py", '''from rest_framework import viewsets

from shop.models import Order
from shop.serializers import OrderSerializer


class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Order.objects.all()  # <-
    serializer_class = OrderSerializer
''', SHOP)
repaired("select_related in queryset", ("Order.objects.all()", "Order.objects.select_related(\"customer\")"))
repaired("select_related in get_queryset", ("    serializer_class = OrderSerializer\n", "    serializer_class = OrderSerializer\n\n    def get_queryset(self):\n        return super().get_queryset().select_related(\"customer\")\n"))
repaired("a mixin of the project loads it", ("(viewsets.ReadOnlyModelViewSet)", "(WithCustomer, viewsets.ReadOnlyModelViewSet)"), ("from shop.models", "from shop.mixins import WithCustomer\nfrom shop.models"),
         {"shop/mixins.py": "class WithCustomer:\n    def get_queryset(self):\n        return super().get_queryset().select_related(\"customer\")\n"})
repaired("the manager loads it", {"shop/models.py": MODELS.replace("class Order(", "class OrderManager(models.Manager):\n    def get_queryset(self):\n        return super().get_queryset().select_related(\"customer\")\n\n\nclass Order(").replace("    created_at", "    objects = OrderManager()\n    created_at")})
repaired("the base view loads it by a list of its own", ("(viewsets.ReadOnlyModelViewSet)", "(LoadingViewSet)"), ("    serializer_class", "    related = [\"customer\"]\n    serializer_class"), ("from shop.models", "from shop.base import LoadingViewSet\nfrom shop.models"),
         {"shop/base.py": "from rest_framework import viewsets\n\n\nclass LoadingViewSet(viewsets.ReadOnlyModelViewSet):\n    related = []\n\n    def get_queryset(self):\n        return super().get_queryset().select_related(*self.related)\n"})
repaired("filter_queryset loads it", ("    serializer_class = OrderSerializer\n", "    serializer_class = OrderSerializer\n\n    def filter_queryset(self, queryset):\n        return super().filter_queryset(queryset).select_related(\"customer\")\n"))
repaired("the serializer needs the relation no more", {"shop/serializers.py": SERIALIZERS.replace("    customer_name = serializers.CharField(source=\"customer.name\")\n", "").replace(", \"customer_name\"", ", \"customer_id\"")})
harmless("a view of one object", ("viewsets.ReadOnlyModelViewSet", "generics.RetrieveAPIView"), ("import viewsets", "import generics"))

rule("AGGREGATE_IN_PYTHON", "shop/report.py", '''from shop.models import Order


def income():
    return sum(order.total for order in Order.objects.filter(status="paid"))  # <-
''', SHOP)
repaired("aggregate with Sum", ("sum(order.total for order in Order.objects.filter(status=\"paid\"))", "Order.objects.filter(status=\"paid\").aggregate(value=Sum(\"total\"))[\"value\"] or 0"), ("from shop.models", "from django.db.models import Sum\n\nfrom shop.models"))
repaired("aggregate with Coalesce in the manager", ("sum(order.total for order in Order.objects.filter(status=\"paid\"))", "Order.objects.income()"), {"shop/models.py": MODELS.replace("class Order(", "class OrderManager(models.Manager):\n    def income(self):\n        return self.filter(status=\"paid\").aggregate(value=models.Sum(\"total\"))[\"value\"]\n\n\nclass Order(").replace("    created_at", "    objects = OrderManager()\n    created_at")})
repaired("a window or a group in the database", ("sum(order.total for order in Order.objects.filter(status=\"paid\"))", "Order.objects.filter(status=\"paid\").values(\"customer\").annotate(value=Sum(\"total\"))"), ("from shop.models", "from django.db.models import Sum\n\nfrom shop.models"))
repaired("the sum of the aggregates of a few groups", ("sum(order.total for order in Order.objects.filter(status=\"paid\"))", "sum(row[\"value\"] for row in Order.objects.values(\"status\").annotate(value=Sum(\"total\")))"), ("from shop.models", "from django.db.models import Sum\n\nfrom shop.models"))
repaired("two values from one aggregate", ("return sum(order.total for order in Order.objects.filter(status=\"paid\"))", "values = Order.objects.filter(status=\"paid\").aggregate(value=Sum(\"total\"), number=Count(\"pk\"))\n    return values[\"value\"], values[\"number\"]"), ("from shop.models", "from django.db.models import Count, Sum\n\nfrom shop.models"))
harmless("a value computed in Python", ("order.total for", "price_of(order) for"), ("def income", "def price_of(order):\n    return round(order.total * 1.21, 2) if order.total > 10 else 0\n\n\ndef income"))
harmless("a plain list", ("Order.objects.filter(status=\"paid\")", "orders"), ("def income()", "def income(orders: list)"))
harmless_places("test", "generated")

rule("LEN_OF_QUERYSET", "shop/report.py", '''from shop.models import Order


def paid():
    return len(Order.objects.filter(status="paid"))  # <-
''', SHOP)
repaired("count()", ("len(Order.objects.filter(status=\"paid\"))", "Order.objects.filter(status=\"paid\").count()"))
repaired("aggregate Count", ("len(Order.objects.filter(status=\"paid\"))", "Order.objects.filter(status=\"paid\").aggregate(number=Count(\"pk\"))[\"number\"]"), ("from shop.models", "from django.db.models import Count\n\nfrom shop.models"))
repaired("the rows are used too", ("return len(Order.objects.filter(status=\"paid\"))", "orders = Order.objects.filter(status=\"paid\")\n    return len(orders), [order.total for order in orders]"))
repaired("a method of the manager counts", ("len(Order.objects.filter(status=\"paid\"))", "Order.objects.paid_count()"), {"shop/models.py": MODELS.replace("class Order(", "class OrderManager(models.Manager):\n    def paid_count(self):\n        return self.filter(status=\"paid\").count()\n\n\nclass Order(").replace("    created_at", "    objects = OrderManager()\n    created_at")})
repaired("the rows go on to the caller", ("return len(Order.objects.filter(status=\"paid\"))", "orders = list(Order.objects.filter(status=\"paid\"))\n    return {\"orders\": orders, \"number\": len(orders)}"))
harmless("a list from elsewhere", ("Order.objects.filter(status=\"paid\")", "names"), ("def paid()", "def paid(names)"))
harmless("the ids of a request", ("Order.objects.filter(status=\"paid\")", "request.data[\"ids\"]"), ("def paid()", "def paid(request)"))
harmless_places("test", "generated")

rule("COUNT_FOR_EXISTS", "shop/report.py", '''from shop.models import Order


def has_paid():
    if Order.objects.filter(status="paid").count() > 0:  # <-
        return True
    return False
''', SHOP)
repaired("exists()", (".count() > 0", ".exists()"))
repaired("any row by first()", (".count() > 0", ".first() is not None"))
repaired("the number is used too", ("    if Order.objects.filter(status=\"paid\").count() > 0:\n        return True\n    return False", "    number = Order.objects.filter(status=\"paid\").count()\n    if number > 0:\n        return \"{} orders\".format(number)\n    return False"))
repaired("exists() in the manager", ("Order.objects.filter(status=\"paid\").count() > 0", "Order.objects.has_paid()"), {"shop/models.py": MODELS.replace("class Order(", "class OrderManager(models.Manager):\n    def has_paid(self):\n        return self.filter(status=\"paid\").exists()\n\n\nclass Order(").replace("    created_at", "    objects = OrderManager()\n    created_at")})
repaired("a limit above one needs the number", (".count() > 0", ".count() > 10"))
harmless("count() of a list", ("Order.objects.filter(status=\"paid\").count() > 0", "names.count(\"paid\") > 0"), ("def has_paid()", "def has_paid(names: list)"))
harmless_places("generated")

rule("UNINDEXED_FILTER", "shop/report.py", '''from shop.models import Order


def find(request):
    return Order.objects.filter(external_ref=request.GET["ref"]).first()  # <-
''', SHOP)
repaired("db_index on the field", {"shop/models.py": MODELS.replace("external_ref = models.CharField(max_length=40)", "external_ref = models.CharField(max_length=40, db_index=True)")})
repaired("unique on the field", {"shop/models.py": MODELS.replace("external_ref = models.CharField(max_length=40)", "external_ref = models.CharField(max_length=40, unique=True)")})
repaired("Meta.indexes", {"shop/models.py": MODELS.replace("\n\nclass Line(", "\n    class Meta:\n        indexes = [models.Index(fields=[\"external_ref\"])]\n\n\nclass Line(")})
repaired("the first column of a composite index", {"shop/models.py": MODELS.replace("\n\nclass Line(", "\n    class Meta:\n        indexes = [models.Index(fields=[\"external_ref\", \"status\"], name=\"ref_status\")]\n\n\nclass Line(")})
repaired("a unique constraint over it first", {"shop/models.py": MODELS.replace("\n\nclass Line(", "\n    class Meta:\n        constraints = [models.UniqueConstraint(fields=[\"external_ref\", \"customer\"], name=\"one_ref\")]\n\n\nclass Line(")})
repaired("unique_together starts with it", {"shop/models.py": MODELS.replace("\n\nclass Line(", "\n    class Meta:\n        unique_together = [(\"external_ref\", \"customer\")]\n\n\nclass Line(")})
repaired("an indexed key narrows the rows first", ("external_ref=", "customer_id=request.GET[\"customer\"], external_ref="))
harmless_places("test", "generated")

rule("UNPAGINATED_LIST", "shop/views.py", '''from rest_framework import generics

from shop.models import Order
from shop.serializers import OrderSerializer


class OrderList(generics.ListAPIView):  # <-
    queryset = Order.objects.select_related("customer")
    serializer_class = OrderSerializer
''', SHOP)
repaired("pagination_class of the view", ("    serializer_class", "    pagination_class = LimitOffsetPagination\n    serializer_class"), ("from shop.models", "from rest_framework.pagination import LimitOffsetPagination\n\nfrom shop.models"))
repaired("the default of the settings", {"config/settings.py": "INSTALLED_APPS = [\"rest_framework\", \"shop\"]\nREST_FRAMEWORK = {\n    \"DEFAULT_PAGINATION_CLASS\": \"rest_framework.pagination.PageNumberPagination\",\n    \"PAGE_SIZE\": 50,\n}\n"})
repaired("a base view of the project has it", ("(generics.ListAPIView)", "(PagedList)"), ("from shop.models", "from shop.base import PagedList\nfrom shop.models"), {"shop/base.py": "from rest_framework import generics\nfrom rest_framework.pagination import PageNumberPagination\n\n\nclass PagedList(generics.ListAPIView):\n    pagination_class = PageNumberPagination\n"})
repaired("a mixin has it", ("(generics.ListAPIView)", "(Paged, generics.ListAPIView)"), ("from shop.models", "from shop.base import Paged\nfrom shop.models"), {"shop/base.py": "from rest_framework.pagination import CursorPagination\n\n\nclass Paged:\n    pagination_class = CursorPagination\n"})
repaired("a slice of the rows", ("Order.objects.select_related(\"customer\")", "Order.objects.select_related(\"customer\")[:100]"))
repaired("a slice in get_queryset", ("    serializer_class = OrderSerializer\n", "    serializer_class = OrderSerializer\n\n    def get_queryset(self):\n        return super().get_queryset().order_by(\"-created_at\")[:50]\n"))
harmless("not a list", ("generics.ListAPIView", "generics.RetrieveAPIView"))
harmless_places("test")

rule("HTTP_IN_LOOP", "shop/sync.py", '''import requests

from shop.models import Order


def push():
    for order in Order.objects.filter(status="new"):
        requests.post("https://erp/orders", json={"id": order.pk}, timeout=10)  # <-
''', SHOP)
repaired("one request with the whole list", ("    for order in Order.objects.filter(status=\"new\"):\n        requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=10)",
                                            "    ids = list(Order.objects.filter(status=\"new\").values_list(\"pk\", flat=True))\n    requests.post(\"https://erp/orders\", json={\"ids\": ids}, timeout=10)"))
repaired("a task for each row", ("        requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=10)", "        push_one.delay(order.pk)"), ("def push", "@shared_task\ndef push_one(pk):\n    requests.post(\"https://erp/orders\", json={\"id\": pk}, timeout=10)\n\n\ndef push"), ("import requests\n", "import requests\nfrom celery import shared_task\n"))
repaired("one request for a page of a hundred", ("    for order in Order.objects.filter(status=\"new\"):\n        requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=10)",
                                                 "    ids = list(Order.objects.filter(status=\"new\").values_list(\"pk\", flat=True))\n    for start in range(0, len(ids), 100):\n        requests.post(\"https://erp/orders\", json={\"ids\": ids[start:start + 100]}, timeout=10)"))
repaired("sent together by a pool", ("    for order in Order.objects.filter(status=\"new\"):\n        requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=10)", "    with ThreadPoolExecutor(8) as pool:\n        list(pool.map(send, Order.objects.filter(status=\"new\")))"),
         ("def push", "def send(order):\n    requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=10)\n\n\ndef push"), ("import requests\n", "from concurrent.futures import ThreadPoolExecutor\n\nimport requests\n"))
repaired("a bulk method of the client", ("    for order in Order.objects.filter(status=\"new\"):\n        requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=10)", "    Client().push_many(Order.objects.filter(status=\"new\"))"),
         ("def push", "class Client:\n    def push_many(self, orders):\n        requests.post(\"https://erp/orders\", json=[order.pk for order in orders], timeout=10)\n\n\ndef push"))
harmless("two addresses from the settings", ("Order.objects.filter(status=\"new\")", "(\"https://a\", \"https://b\")"), ("\"https://erp/orders\"", "order"), ("{\"id\": order.pk}", "{\"alive\": True}"))
harmless("a retry loop", ("order in Order.objects.filter(status=\"new\")", "attempt in range(3)"), ("{\"id\": order.pk}", "{\"alive\": True}"))
harmless_places("test", "generated")
