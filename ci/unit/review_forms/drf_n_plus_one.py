"""Forms of DRF_N_PLUS_ONE sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.db import models
from taggit.managers import TaggableManager


class Customer(models.Model):
    name = models.CharField(max_length=100)


class Order(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")
    total = models.IntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)

    @property
    def buyer(self):
        return find_buyer(self.total)


class Letter(models.Model):
    text = models.TextField()
    created = models.DateTimeField(auto_now_add=True)
    tags = TaggableManager(blank=True)


class Loaded(models.Manager):
    def get_queryset(self):
        return super().get_queryset().select_related("customer")


class Invoice(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="invoices")
    objects = Loaded()


class FilledRows(models.QuerySet):
    def _fetch_all(self):
        super()._fetch_all()
        customers = Customer.objects.in_bulk()
        for row in self._result_cache:
            row.customer = customers[row.customer_id]


class Filled(models.Manager):
    rows_class = FilledRows

    def get_queryset(self):
        return self.rows_class(self.model)


class Parcel(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="parcels")
    sender = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="sent")
    created = models.DateTimeField(auto_now_add=True)
    objects = Filled()
'''
SERIALIZERS = '''from rest_framework import serializers

from shop.models import Customer, Order


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "name"]


class OrderSerializer(serializers.ModelSerializer):
    customer = CustomerSerializer()

    class Meta:
        model = Order
        fields = ["id", "total", "customer"]
'''
VIEWS = '''from rest_framework import viewsets

from shop.list_serializers import OrderListSerializer
from shop.models import Order


class OrderListViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Order.objects.all()
    serializer_class = OrderListSerializer
'''
LOADERS = '''from django.db.models import Prefetch

from shop.models import Customer


def with_customers(rows):
    return rows.prefetch_related(Prefetch("customer", queryset=Customer.objects.only("name")))
'''
SUPPORT_FILES = {"shop/checkout.py": 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Order\n\n\ndef checkout(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\nurlpatterns = [path("checkout/", checkout)]\n',
                 "shop/written_views.py": 'from rest_framework import viewsets\n\nfrom shop.models import Order\nfrom shop.written_serializers import WrittenSerializer\n\n\nclass WrittenViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = WrittenSerializer\n',
                 "shop/__init__.py": "", "shop/loaders.py": LOADERS, "shop/models.py": MODELS, "shop/serializers.py": SERIALIZERS,
                 "shop/views.py": VIEWS, "shop/v2/__init__.py": ""}
TRIPS = """from django.db import models
from rest_framework import serializers, viewsets

from shop.models import Customer
from shop.serializers import CustomerSerializer


def start(request):
    Trip.objects.create(traveller=request.user.traveller)


class Passport(models.Model):
    issuer = models.ForeignKey(Customer, on_delete=models.CASCADE)


class Traveller(models.Model):
    passport = models.ForeignKey(Passport, on_delete=models.CASCADE)

    @property
    def papers(self):
        return find_papers(self)


class Trip(models.Model):
    traveller = models.ForeignKey(Traveller, on_delete=models.CASCADE)
    created = models.DateTimeField(auto_now_add=True)


class PassportSerializer(serializers.ModelSerializer):
    issuer = CustomerSerializer()

    class Meta:
        model = Passport
        fields = ["id", "issuer"]


class TripSerializer(serializers.ModelSerializer):
    passport = PassportSerializer(source="traveller.passport")

    class Meta:
        model = Trip
        fields = ["id", "passport"]


class TripViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Trip.objects.select_related("traveller__passport__issuer")
    serializer_class = TripSerializer
"""
HEAD = ("from rest_framework import generics, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Order\n"
        "from shop.serializers import OrderSerializer\n\n\n")

METHOD = (
    "from rest_framework import serializers, viewsets\n"
    "\n"
    "from shop.models import Order\n"
    "\n"
    "\n"
    "class OrderSerializer(serializers.ModelSerializer):\n"
    "    who = serializers.SerializerMethodField()\n"
    "\n"
    "    class Meta:\n"
    "        model = Order\n"
    '        fields = ["id", "who"]\n'
    "\n"
    "    def get_who(self, order):\n"
)
METHOD_VIEW = (
    "\n"
    "\n"
    "class OrderViewSet(viewsets.ModelViewSet):\n"
    "    queryset = Order.objects.all()  # <-\n"
    "    serializer_class = OrderSerializer\n"
)
CHOICE = (
    "from rest_framework import serializers, viewsets\n"
    "\n"
    "from shop.models import Order\n"
    "from shop.serializers import OrderSerializer\n"
    "\n"
    "\n"
    "class OrderWriteSerializer(serializers.ModelSerializer):\n"
    "    class Meta:\n"
    "        model = Order\n"
    '        fields = ["id", "total"]\n'
    "\n"
    "\n"
    "class OrderViewSet(viewsets.ModelViewSet):\n"
    "    queryset = Order.objects.all()  # <-\n"
)
CALL = (
    "from rest_framework.decorators import api_view\n"
    "from rest_framework.response import Response\n"
    "\n"
    "from shop.models import Order\n"
    "from shop.serializers import OrderSerializer\n"
    "\n"
    "\n"
    '@api_view(["GET"])\n'
    "def newest(request):\n"
)

TAGGED = ("from rest_framework import serializers, viewsets\n\nfrom shop.models import Letter\n\n\n"
          "class LetterSerializer(serializers.ModelSerializer):\n    tags = serializers.StringRelatedField(many=True)\n\n"
          "    class Meta:\n        model = Letter\n        fields = ['text', 'tags']\n\n\n"
          "class LetterViewSet(viewsets.ModelViewSet):\n    serializer_class = LetterSerializer\n")

MAIN_ROWS = ("class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects  # <-\n    serializer_class = OrderSerializer\n\n    def get_queryset(self):\n"
             "        rows = self.queryset.filter(total__gt=0)\n        if self.request.GET.get('part'):\n            rows = getattr(rows, self.request.GET['part'])()\n        return rows\n")
ASKED_FIELDS = (
    "class OrderRowSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ['id', 'customer']\n\n"
    "    def __init__(self, *args, **kwargs):\n        fields = kwargs.pop('fields', None)\n        super().__init__(*args, **kwargs)\n        if fields is not None:\n"
    "            for name in set(self.fields) - set(fields):\n                self.fields.pop(name)\n\n\n")
FORMS = [
    # what no code of the project loads
    Form("DRF_N_PLUS_ONE/view-queryset", "wrapping: one way of the rows is not known, no code the view runs loads the relation", FLAGGED, HEAD + MAIN_ROWS),
    Form("DRF_N_PLUS_ONE/view-queryset", "wrapping: one way of the rows is not known, another method names the relation", NOT_FLAGGED,
         HEAD + MAIN_ROWS + "\n    def with_buyers(self, rows):\n        return rows.select_related('customer')\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "naming: the fields of Meta are computed, the class declares the relation", FLAGGED,
         HEAD.replace("import generics", "import serializers, generics").replace("import OrderSerializer", "import CustomerSerializer") +
         "class OrderRowSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n"
         "        fields = names_of(Order)\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderRowSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "arguments: the serializer takes fields out when the caller asks for it", FLAGGED,
         HEAD.replace("import generics", "import serializers, generics").replace("import OrderSerializer", "import CustomerSerializer") + ASKED_FIELDS +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderRowSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "arguments: the serializer takes a field out by the request", FLAGGED,
         HEAD.replace("import generics", "import serializers, generics").replace("import OrderSerializer", "import CustomerSerializer") +
         ASKED_FIELDS.replace("if fields is not None", "if 'request' in self.context") +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderRowSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "arguments: the serializer takes a field out for a list", FLAGGED,
         HEAD.replace("import generics", "import serializers, generics").replace("import OrderSerializer", "import CustomerSerializer") +
         ASKED_FIELDS.replace("if fields is not None", "if self.context['view'].action == 'list'") +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderRowSerializer\n"),
    Form("DRF_N_PLUS_ONE/serializer-call-hint", "arguments: the call asks for some of the fields", FLAGGED,
         HEAD.replace("import generics", "import serializers, generics").replace("import OrderSerializer", "import CustomerSerializer") + ASKED_FIELDS +
         "def newest(request):\n    return Response(OrderRowSerializer(Order.objects.all(), many=True, fields=('id', 'total')).data)  # <-\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "inheritance: to_representation() takes the field out", FLAGGED,
         HEAD.replace("import generics", "import serializers, generics").replace("import OrderSerializer", "import CustomerSerializer") +
         "class OrderRowSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n"
         "        fields = ['id', 'customer']\n\n    def to_representation(self, instance):\n        self.fields.pop('customer', None)\n"
         "        return super().to_representation(instance)\n\n\n"
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderRowSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "receiver: the orders of the profile of a user in a name", FLAGGED,
         HEAD + "class OrderViewSet(viewsets.ModelViewSet):\n    serializer_class = OrderSerializer\n\n    def get_queryset(self):  # <-\n        user = self.request.user\n"
         "        return user.profile.orders.all()\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "receiver: the orders of the user who asks", FLAGGED,
         HEAD + "class OrderViewSet(viewsets.ModelViewSet):\n    serializer_class = OrderSerializer\n\n    def get_queryset(self):  # <-\n        return self.request.user.orders.all()\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "inheritance: a nested route gives the rows of one parent", FLAGGED,
         "from rest_framework_extensions.mixins import NestedViewSetMixin\n" + HEAD +
         "class OrderViewSet(NestedViewSetMixin, viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: a table without a date that no code fills", NOT_FLAGGED,
         "from rest_framework import serializers, viewsets\n\nfrom django.db import models\nfrom shop.models import Customer\n\n\n"
         "class Shelf(models.Model):\n    size = models.IntegerField()\n    keepers = models.ManyToManyField(Customer)\n\n\n"
         "class ShelfSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Shelf\n        fields = ['id', 'size', 'keepers']\n\n\n"
         "class ShelfViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Shelf.objects.all()\n    serializer_class = ShelfSerializer\n"),
    # view-queryset
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: a method field keeps the relation in a name", FLAGGED,
         METHOD + "        customer = order.customer\n        return customer.name if customer else None\n" + METHOD_VIEW),
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: a method field reads it with getattr", FLAGGED,
         METHOD + "        return str(getattr(order, 'customer', ''))\n" + METHOD_VIEW),
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: a method field reads the key only", NOT_FLAGGED,
         METHOD + "        return order.customer_id\n" + METHOD_VIEW),
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: a method field, the view loads the relation", NOT_FLAGGED,
         METHOD + "        customer = order.customer\n        return customer.name\n" + METHOD_VIEW.replace("all()", "select_related('customer')")),
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: a method field that the list does not reach", NOT_FLAGGED,
         METHOD + "        if self.context['view'].action == 'list':\n            return None\n        return order.customer.name\n" + METHOD_VIEW),
    Form("DRF_N_PLUS_ONE/view-queryset", "binding: another serializer for writing", FLAGGED,
         CHOICE + "\n    def get_serializer_class(self):\n        if self.action in ('create', 'update'):\n            return OrderWriteSerializer\n        return OrderSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "binding: a table of serializers by action", FLAGGED,
         CHOICE + "    classes = {'create': OrderWriteSerializer}\n\n    def get_serializer_class(self):\n        return self.classes.get(self.action, OrderSerializer)\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "binding: the list has a serializer without the relation", NOT_FLAGGED,
         CHOICE + "\n    def get_serializer_class(self):\n        if self.action == 'list':\n            return OrderWriteSerializer\n        return OrderSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "naming: ModelViewSet", FLAGGED, HEAD +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n"
         "    serializer_class = OrderSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: ListAPIView", FLAGGED, HEAD +
         "class OrderList(generics.ListAPIView):\n    queryset = Order.objects.filter(total__gt=0)  # <-\n"
         "    serializer_class = OrderSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "receiver: the tags of django-taggit", FLAGGED, TAGGED + "    queryset = Letter.objects.all()  # <-\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "wrapping: the tags of django-taggit are loaded", NOT_FLAGGED,
         TAGGED + "    queryset = Letter.objects.prefetch_related('tags')\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "binding: both branches leave the rows of one customer", FLAGGED, HEAD +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n    def get_queryset(self):\n"
         "        rows = Order.objects.all()\n        if self.action == 'list':\n            rows = rows.filter(customer=self.kwargs['customer'])\n"
         "        else:\n            rows = rows.filter(customer=self.request.GET['customer'])\n        return rows\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "inheritance: filter_queryset() leaves the rows of one customer", FLAGGED, HEAD +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n    def filter_queryset(self, queryset):\n"
         "        return super().filter_queryset(queryset).filter(customer=self.kwargs['customer'])\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "arguments: the rows of one number", FLAGGED, HEAD +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n    def get_queryset(self):\n"
         "        return Order.objects.filter(total=self.kwargs['total'])\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "wrapping: select_related", NOT_FLAGGED, HEAD +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.select_related('customer')\n"
         "    serializer_class = OrderSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "binding: queryset none() for the schema, list() builds rows", NOT_FLAGGED,
         HEAD + "class OrderViewSet(viewsets.GenericViewSet):\n    queryset = Order.objects.none()\n"
         "    serializer_class = OrderSerializer\n\n    def list(self, request):\n"
         "        rows = self.paginate_queryset(build_rows(request))\n"
         "        return self.get_paginated_response(self.get_serializer(rows, many=True).data)\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: plain APIView", NOT_FLAGGED,
         "from rest_framework.response import Response\nfrom rest_framework.views import APIView\n\n"
         "from shop.models import Order\nfrom shop.serializers import OrderSerializer\n\n\n"
         "class OrderSummary(APIView):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n\n"
         "    def get(self, request):\n        return Response(OrderSerializer(summary_rows(), many=True).data)\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "inheritance: list() gives the rows to a function that names the serializer", FLAGGED,
         {"shop/views.py": "from shop.render import render\n" + HEAD +
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n"
         "    def list(self, request):\n"
         "        return Response(render(self.get_queryset()))\n",
          "shop/render.py": "from shop.serializers import OrderSerializer\n\n\ndef render(rows):\n    return OrderSerializer(rows, many=True).data\n"}),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "receiver: an extra route sends the rows", FLAGGED,
         {"shop/views.py": "from rest_framework.decorators import action\n" + HEAD +
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n"
         "    def list(self, request):\n"
         "        return Response({\"count\": self.get_queryset().count()})\n"
         "\n"
         "    @action(detail=False)\n"
         "    def recent(self, request):\n"
         "        return Response(self.get_serializer(self.get_queryset(), many=True).data)\n"}),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "inheritance: list() uses a subclass of the serializer", FLAGGED,
         {"shop/views.py": "from shop.rows import OrderRowSerializer\n" + HEAD +
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n"
         "    def list(self, request):\n"
         "        return Response(OrderRowSerializer(self.get_queryset(), many=True).data)\n",
          "shop/rows.py": "from shop.serializers import OrderSerializer\n\n\nclass OrderRowSerializer(OrderSerializer):\n    pass\n"}),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "binding: the serializer comes from a dictionary", FLAGGED,
         {"shop/views.py": "from shop.shapes import SHAPES\n" + HEAD +
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n"
         "    def list(self, request):\n"
         "        return Response(SHAPES[request.GET[\"shape\"]](self.get_queryset(), many=True).data)\n",
          "shop/shapes.py": "from shop.serializers import OrderSerializer\n\nSHAPES = {\"full\": OrderSerializer}\n"}),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "iteration: one object for each row, in a method", FLAGGED,
         {"shop/views.py": HEAD +
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n"
         "    def list(self, request):\n"
         "        return Response([self.one(row) for row in self.get_queryset()])\n"
         "\n"
         "    def one(self, row):\n"
         "        return OrderSerializer(row).data\n"}),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "inheritance: the row of a child table", FLAGGED,
         "from rest_framework import serializers, viewsets\n"
             "\n"
             "from django.db import models\n"
             "from shop.models import Order\n"
             "\n"
             "\n"
             "class Express(Order):\n"
             "    courier = models.CharField(max_length=50)\n"
             "\n"
             "\n"
             "class OrderCourierSerializer(serializers.ModelSerializer):\n"
             "    courier = serializers.CharField(source=\"express.courier\", default=\"\")\n"
             "\n"
             "    class Meta:\n"
             "        model = Order\n"
             "        fields = [\"id\", \"courier\"]\n"
             "\n"
             "\n"
             "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n"
             "    queryset = Order.objects.all()  # <-\n"
             "    serializer_class = OrderCourierSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "iteration: another loop sets the name, not the one that reads the rows", FLAGGED,
         "from rest_framework import serializers, viewsets\n"
             "\n"
             "from django.db import models\n"
             "from shop.models import Customer\n"
             "from shop.serializers import CustomerSerializer\n"
             "\n"
             "\n"
             "class Rows(models.QuerySet):\n"
             "    def iterator(self, chunk_size=500):\n"
             "        return super().iterator(chunk_size=chunk_size)\n"
             "\n"
             "\n"
             "class Claim(models.Model):\n"
             "    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name=\"claims\")\n"
             "    created = models.DateTimeField(auto_now_add=True)\n"
             "    objects = Rows.as_manager()\n"
             "\n"
             "\n"
             "def move_all(claims, target):\n"
             "    for claim in claims:\n"
             "        claim.customer = target\n"
             "        claim.save()\n"
             "\n"
             "\n"
             "class ClaimSerializer(serializers.ModelSerializer):\n"
             "    customer = CustomerSerializer()\n"
             "\n"
             "    class Meta:\n"
             "        model = Claim\n"
             "        fields = [\"id\", \"customer\"]\n"
             "\n"
             "\n"
             "class ClaimViewSet(viewsets.ReadOnlyModelViewSet):\n"
             "    queryset = Claim.objects.all()  # <-\n"
             "    serializer_class = ClaimSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "strings: the queryset loads every step of source='traveller.passport'", NOT_FLAGGED, TRIPS),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "strings: the queryset loads the steps of source='traveller.passport', not what the nested one reads", FLAGGED,
         TRIPS.replace('__issuer")', '")  # <-')),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "strings: the queryset stops before the last step of source='traveller.passport'", FLAGGED,
         TRIPS.replace('__passport__issuer")', '")  # <-')),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "strings: the last step is the way back over a OneToOneField", FLAGGED,
         TRIPS.replace('__issuer")', '")  # <-').replace("    passport = models.ForeignKey(Passport, on_delete=models.CASCADE)\n", "    name = models.TextField()\n").replace(
             "    issuer = models", "    owner = models.OneToOneField('Traveller', on_delete=models.CASCADE)\n    issuer = models")),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "strings: a step of the source is a property", NOT_FLAGGED,
         TRIPS.replace("traveller.passport", "traveller.papers").replace("traveller__passport__issuer", "traveller")),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "strings: the serializer comes from a dotted path", FLAGGED,
         "from rest_framework import viewsets\n"
         "\n"
         "from shop.models import Order\n"
         "from shop.serializers import OrderSerializer\n"
         "from django.utils.module_loading import import_string\n"
         "\n"
         "\n"
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n"
         "    queryset = Order.objects.all()  # <-\n"
         "    serializer_class = OrderSerializer\n"
         "\n"
         "    def list(self, request):\n"
         "        kind = import_string(\"shop.serializers.OrderSerializer\")\n"
         "        return Response([kind(row).data for row in self.get_queryset()])\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "receiver: another method of the view, routed in urls.py", FLAGGED,
         "from rest_framework import viewsets\n"
         "\n"
         "from shop.models import Order\n"
         "from shop.serializers import OrderSerializer\n"
         "\n"
         "\n"
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n"
         "    queryset = Order.objects.all()  # <-\n"
         "    serializer_class = OrderSerializer\n"
         "\n"
         "    def list(self, request):\n"
         "        return Response({})\n"
         "\n"
         "    def export(self, request):\n"
         "        return Response(self.get_serializer(self.get_queryset(), many=True).data)\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "iteration: map() with a method of a helper object", FLAGGED,
         {"shop/views.py":
             "from rest_framework import viewsets\n"
             "\n"
             "from shop.models import Order\n"
             "from shop.serializers import OrderSerializer\n"
             "from shop.printers import printer\n"
             "\n"
             "\n"
             "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n"
             "    queryset = Order.objects.all()  # <-\n"
             "    serializer_class = OrderSerializer\n"
             "\n"
             "    def list(self, request):\n"
             "        return Response(list(map(printer.one, self.get_queryset())))\n",
          "shop/printers.py":
             "from shop.serializers import OrderSerializer\n"
             "\n"
             "\n"
             "class Printer:\n"
             "    def one(self, row):\n"
             "        return OrderSerializer(row).data\n"
             "\n"
             "\n"
             "printer = Printer()\n"}),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "receiver: a loader of the project gets names nobody knows", FLAGGED,
         "from rest_framework import viewsets\n"
         "\n"
         "from shop.models import Order\n"
         "from shop.serializers import OrderSerializer\n"
         "\n"
         "\n"
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n"
         "    queryset = Order.objects.all()  # <-\n"
         "    serializer_class = OrderSerializer\n"
         "\n"
         "    extra = []\n"
         "\n"
         "    def get_queryset(self):\n"
         "        return Order.objects.all().cached_prefetch_related(*self.extra)\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "binding: the fetch fills the relation only when asked", FLAGGED,
         "from rest_framework import serializers, viewsets\n"
         "\n"
         "from django.db import models\n"
         "from shop.models import Customer\n"
         "from shop.serializers import CustomerSerializer\n"
         "\n"
         "\n"
         "class Rows(models.QuerySet):\n"
         "    def _fetch_all(self):\n"
         "        super()._fetch_all()\n"
         "        if self._with_customers:\n"
         "            for row in self._result_cache:\n"
         "                row.customer = Customer(pk=row.customer_id)\n"
         "\n"
         "\n"
         "class Claim(models.Model):\n"
         "    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name=\"claims\")\n"
         "    created = models.DateTimeField(auto_now_add=True)\n"
         "    objects = Rows.as_manager()\n"
         "\n"
         "\n"
         "class ClaimSerializer(serializers.ModelSerializer):\n"
         "    customer = CustomerSerializer()\n"
         "\n"
         "    class Meta:\n"
         "        model = Claim\n"
         "        fields = [\"id\", \"customer\"]\n"
         "\n"
         "\n"
         "class ClaimViewSet(viewsets.ReadOnlyModelViewSet):\n"
         "    queryset = Claim.objects.all()  # <-\n"
         "    serializer_class = ClaimSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "wrapping: a decorator of the project answers in place of list()", FLAGGED,
         {"shop/views.py":
             "from rest_framework import viewsets\n"
             "\n"
             "from shop.models import Order\n"
             "from shop.serializers import OrderSerializer\n"
             "from django.utils.decorators import method_decorator\n"
             "from rest_framework.response import Response\n"
             "from shop.wrappers import rendered\n"
             "\n"
             "\n"
             "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n"
             "    queryset = Order.objects.all()  # <-\n"
             "    serializer_class = OrderSerializer\n"
             "\n"
             "    @method_decorator(rendered)\n"
             "    def list(self, request):\n"
             "        return Response([])\n",
          "shop/wrappers.py":
             "from shop.serializers import OrderSerializer\n"
             "\n"
             "\n"
             "def rendered(method):\n"
             "    def wrapper(view, request):\n"
             "        return OrderSerializer(view.get_queryset(), many=True).data\n"
             "    return wrapper\n"}),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "receiver: a renderer of the project gets the rows", FLAGGED,
         {"shop/views.py":
             "from rest_framework import viewsets\n"
             "\n"
             "from shop.models import Order\n"
             "from shop.serializers import OrderSerializer\n"
             "from rest_framework.response import Response\n"
             "from shop.renderers import OrderCsv\n"
             "\n"
             "\n"
             "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n"
             "    queryset = Order.objects.all()  # <-\n"
             "    serializer_class = OrderSerializer\n"
             "    renderer_classes = [OrderCsv]\n"
             "\n"
             "    def list(self, request):\n"
             "        return Response(self.get_queryset())\n",
          "shop/renderers.py":
             "from rest_framework.renderers import JSONRenderer\n"
             "from shop.serializers import OrderSerializer\n"
             "\n"
             "\n"
             "class OrderCsv(JSONRenderer):\n"
             "    def render(self, data, *args, **kwargs):\n"
             "        return super().render(OrderSerializer(data, many=True).data, *args, **kwargs)\n"}),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "iteration: one object for each row, two methods deep", FLAGGED,
         "from rest_framework import viewsets\n"
         "\n"
         "from shop.models import Order\n"
         "from shop.serializers import OrderSerializer\n"
         "from rest_framework.response import Response\n"
         "\n"
         "\n"
         "class OrderViewSet(viewsets.ReadOnlyModelViewSet):\n"
         "    queryset = Order.objects.all()  # <-\n"
         "    serializer_class = OrderSerializer\n"
         "\n"
         "    def list(self, request):\n"
         "        return Response([self.wrap(row) for row in self.get_queryset()])\n"
         "\n"
         "    def wrap(self, row):\n"
         "        return {\"order\": self.one(row)}\n"
         "\n"
         "    def one(self, row):\n"
         "        return OrderSerializer(row).data\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "naming: a property of the model, not a relation", NOT_FLAGGED,
         "from rest_framework import serializers, viewsets\n\nfrom shop.models import Order\n"
         "from shop.serializers import CustomerSerializer\n\n\n"
         "class OrderBuyerSerializer(serializers.ModelSerializer):\n    buyer = CustomerSerializer()\n\n"
         "    class Meta:\n        model = Order\n        fields = ['id', 'buyer']\n\n\n"
         "class OrderBuyerViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n"
         "    serializer_class = OrderBuyerSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "wrapping: the manager of the model loads the relation", NOT_FLAGGED,
         "from rest_framework import serializers, viewsets\n\nfrom shop.models import Invoice\n"
         "from shop.serializers import CustomerSerializer\n\n\n"
         "class InvoiceSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n"
         "    class Meta:\n        model = Invoice\n        fields = ['id', 'customer']\n\n\n"
         "class InvoiceViewSet(viewsets.ModelViewSet):\n    queryset = Invoice.objects.all()\n"
         "    serializer_class = InvoiceSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "wrapping: the queryset class sets the relation when it reads the rows", NOT_FLAGGED,
         "from rest_framework import serializers, viewsets\n\nfrom shop.models import Parcel\n"
         "from shop.serializers import CustomerSerializer\n\n\n"
         "class ParcelSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n"
         "    class Meta:\n        model = Parcel\n        fields = ['id', 'customer']\n\n\n"
         "class ParcelViewSet(viewsets.ModelViewSet):\n    queryset = Parcel.objects.all()\n"
         "    serializer_class = ParcelSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "wrapping: the queryset class sets another relation", FLAGGED,
         "from rest_framework import serializers, viewsets\n\nfrom shop.models import Parcel\n"
         "from shop.serializers import CustomerSerializer\n\n\n"
         "class ParcelSerializer(serializers.ModelSerializer):\n    sender = CustomerSerializer()\n\n"
         "    class Meta:\n        model = Parcel\n        fields = ['id', 'sender']\n\n\n"
         "class ParcelViewSet(viewsets.ModelViewSet):\n    queryset = Parcel.objects.all()  # <-\n"
         "    serializer_class = ParcelSerializer\n"),
    Form("DRF_N_PLUS_ONE/view-queryset-hint", "receiver: a plain view sends all rows", FLAGGED, HEAD.replace("generics, viewsets", "views") +
         "class OrderAll(views.APIView):\n    serializer_class = OrderSerializer\n\n    def get_queryset(self):  # <-\n"
         "        return Order.objects.all()\n\n    def get(self, request, pk):\n"
         "        return Response(OrderSerializer(self.get_queryset(), many=True).data)\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "naming: source of rows that are no model, no relation of that name", NOT_FLAGGED,
         "from rest_framework import serializers, viewsets\n\n\n"
         "class OptionSerializer(serializers.Serializer):\n    name = serializers.CharField(source='option.short')\n\n\n"
         "class OptionViewSet(viewsets.ModelViewSet):\n    serializer_class = OptionSerializer\n\n    def get_queryset(self):\n"
         "        return [make_option(name) for name in self.request.user.options.all()]\n"),
    Form("DRF_N_PLUS_ONE/view-queryset", "wrapping: a loader of the project takes the names kept in the views", NOT_FLAGGED, HEAD +
         "class ParcelViewSet(viewsets.ModelViewSet):\n    select_related = [\"customer\"]\n\n\n"
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n"
         "    serializer_class = OrderSerializer\n\n    def get_queryset(self):\n"
         "        names = {kind: view.select_related for kind, view in self.views.items()}\n"
         "        return super().get_queryset().typed_select_related(**names)\n"),
    # serializer-changed
    Form("DRF_N_PLUS_ONE/serializer-changed", "naming: nested serializer field", FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Order\nfrom shop.serializers import CustomerSerializer\n\n\n"
         "class OrderListSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()  # <-\n\n"
         "    class Meta:\n        model = Order\n        fields = ['id', 'customer']\n", "shop/list_serializers.py"),
    Form("DRF_N_PLUS_ONE/serializer-changed", "naming: same name imported from another module", NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Order\nfrom shop.serializers import CustomerSerializer\n\n\n"
         "class OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n"
         "    class Meta:\n        model = Order\n        fields = ['id', 'customer']\n", "shop/v2/serializers.py"),
    # serializer-call
    Form("DRF_N_PLUS_ONE/serializer-call", "naming: many=True on a queryset", FLAGGED, HEAD +
         "def export():\n    return OrderSerializer(Order.objects.filter(total__gt=0), many=True).data  # <-\n"),
    Form("DRF_N_PLUS_ONE/serializer-call", "binding: queryset in a variable", FLAGGED, HEAD +
         "def export():\n    rows = Order.objects.filter(total__gt=0)\n    return OrderSerializer(rows, many=True).data  # <-\n"),
    Form("DRF_N_PLUS_ONE/serializer-call", "wrapping: select_related", NOT_FLAGGED, HEAD +
         "def export():\n    rows = Order.objects.select_related('customer')\n    return OrderSerializer(rows, many=True).data\n"),
    Form("DRF_N_PLUS_ONE/serializer-call", "wrapping: get_queryset loads the relation through a function of another module", NOT_FLAGGED,
         HEAD.replace("import OrderSerializer", "import OrderSerializer\nfrom shop.loaders import with_customers") +
         "class OrderList(generics.ListAPIView):\n    serializer_class = OrderSerializer\n\n    def get_queryset(self):\n"
         "        return with_customers(Order.objects.filter(total__gt=0)).order_by('total')\n\n    def list(self, request):\n"
         "        rows = self.get_queryset()\n        return Response(OrderSerializer(rows, many=True).data)\n"),
    Form("DRF_N_PLUS_ONE/serializer-call-hint", "binding: the first rows of a queryset in a name", FLAGGED,
         CALL + "    orders = Order.objects.order_by('-total')\n    serializer = OrderSerializer(orders[:50], many=True)  # <-\n    return Response(serializer.data)\n"),
    Form("DRF_N_PLUS_ONE/serializer-call", "binding: the first five rows", NOT_FLAGGED,
         CALL + "    orders = Order.objects.order_by('-total')\n    return Response(OrderSerializer(orders[:5], many=True).data)\n"),
    Form("DRF_N_PLUS_ONE/serializer-call", "binding: the first rows of a queryset that loads the relations", NOT_FLAGGED,
         CALL + "    orders = Order.objects.select_related('customer')\n    serializer = OrderSerializer(orders[:50], many=True)\n    return Response(serializer.data)\n"),
    Form('DRF_N_PLUS_ONE/view-queryset', 'inheritance: a list view behind a base class of the project', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass PageAPIView(generics.ListAPIView):\n    ordering = \'pk\'\n\n\nclass OrderList(PageAPIView):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'inheritance: a view of one object behind a base class of the project', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass PageAPIView(generics.RetrieveUpdateDestroyAPIView):\n    ordering = \'pk\'\n\n\nclass OrderDetail(PageAPIView):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n\n    def get_object(self):\n        return Order.objects.get(pk=self.kwargs[\'pk\'])\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'inheritance: a mixin of the project and RetrieveAPIView', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass PageAPIView(generics.GenericAPIView):\n    ordering = \'pk\'\n\n\nclass OrderDetail(PageAPIView, generics.RetrieveAPIView):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'inheritance: a viewset without a list', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass Quiet:\n    pass\n\n\nclass OrderViewSet(Quiet, mixins.RetrieveModelMixin, viewsets.GenericViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'naming: create() is the only action', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(viewsets.ViewSet):\n    serializer_class = OrderSerializer\n\n    def create(self, request):\n        order = Order.objects.create(total=1)\n        return Response(OrderSerializer(order).data)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'naming: http_method_names leaves the list out', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    http_method_names = [\'post\', \'patch\']\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'iteration: list() answers with rows another function builds', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\ndef totals(user):\n    return [{\'id\': 1, \'user\': user.pk}]\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n\n    def list(self, request):\n        return Response(totals(request.user))\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'binding: many_init() gives a list another serializer', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    @classmethod\n    def many_init(cls, *args, **kwargs):\n        kwargs["child"] = CustomerSerializer()\n        return serializers.ListSerializer(*args, **kwargs)\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'binding: many_init() keeps the serializer', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    @classmethod\n    def many_init(cls, *args, **kwargs):\n        kwargs["child"] = cls()\n        return serializers.ListSerializer(*args, **kwargs)\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'inheritance: get_serializer() of a mixin reads the related rows at once', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass Bulk:\n    def get_serializer(self, rows, *args, **kwargs):\n        found = Customer.objects.in_bulk([row.customer_id for row in rows])\n        for row in rows:\n            row.customer = found[row.customer_id]\n        return super().get_serializer(rows, *args, **kwargs)\n\n\nclass OrderViewSet(Bulk, viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'naming: a field class built on SerializerMethodField', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass WhoSerializer(serializers.SerializerMethodField):\n    pass\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = WhoSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n    def get_customer(self, order):\n        return order.customer_id\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/list-not-proven', 'inheritance: a base class of a package that is not here', FLAGGED, 'from billing.views import BillingAPIView\nfrom rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderView(BillingAPIView):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/list-not-proven', 'inheritance: a view of one object', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderView(generics.RetrieveAPIView):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'wrapping: a helper of the project loads the relation', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\ndef full(rows):\n    return rows.select_related(\'customer\')\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = full(Order.objects.all())\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'wrapping: get_queryset() of the base class gives the rows to a helper that is called by its name', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass Kept:\n    @staticmethod\n    def for_list(rows):\n        return rows.only(\'id\').select_related(\'customer\')\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n\n    def get_queryset(self):\n        rows = super().get_queryset()\n        return rows.model.for_list(rows)\n\n\nclass OwnOrderViewSet(OrderViewSet):\n    def get_queryset(self):\n        return super().get_queryset().filter(total=1)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'wrapping: a helper of the project loads another relation', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\ndef full(rows):\n    return rows.prefetch_related(\'payments\')\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = full(Order.objects.all())  # <-\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'naming: list() calls the list of DRF through super(Class, self)', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n    def list(self, request):\n        answer = super(OrderViewSet, self).list(request)\n        return answer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'naming: list() calls ModelViewSet.list', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n    def list(self, request):\n        return viewsets.ModelViewSet.list(self, request)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'arguments: list() hands the view to a function', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\ndef answer(view, request):\n    return Response(view.get_serializer(view.get_queryset(), many=True).data)\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n    def list(self, request):\n        return answer(self, request)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'inheritance: get_serializer() reads something else', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass Noted:\n    def get_serializer(self, *args, **kwargs):\n        kwargs[\'noted\'] = Customer.objects.filter(name=\'x\').exists()\n        return super().get_serializer(*args, **kwargs)\n\n\nclass OrderViewSet(Noted, viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'iteration: an action of a viewset without a list gives many rows', FLAGGED, 'from rest_framework import decorators, generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n\n    @decorators.action(detail=False)\n    def newest(self, request):\n        return Response(self.get_serializer(self.get_queryset(), many=True).data)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'inheritance: a ModelViewSet of a package that is not here', FLAGGED, 'from rest_framework_bulk import BulkModelViewSet\nfrom rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(BulkModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'naming: get() calls the get of DRF through super(Class, self)', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderListAPIView(generics.ListAPIView):\n    serializer_class = OrderSerializer\n\n    def get(self, request, *args, **kwargs):\n        return super(OrderListAPIView, self).get(request, *args, **kwargs)\n\n    def get_queryset(self):  # <-\n        return Order.objects.filter(total=1)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'iteration: an action gives many rows of another serializer', NOT_FLAGGED, 'from rest_framework import decorators, generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n\n    def get_serializer_class(self):\n        if self.action == \'buyers\':\n            return CustomerSerializer\n        return OrderSerializer\n\n    @decorators.action(detail=True)\n    def buyers(self, request, pk=None):\n        return Response(self.get_serializer(Customer.objects.filter(order=pk), many=True).data)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'iteration: the loop around the serializer is no loop over rows', NOT_FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderAPIView(generics.RetrieveAPIView):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n\n    def get(self, request, *args, **kwargs):\n        for attempt in range(3):\n            answer = self.get_serializer(self.get_object())\n        return Response(answer.data)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset', 'call: get_object_or_404(self.get_queryset(), ...)', NOT_FLAGGED, 'from django.shortcuts import get_object_or_404\nfrom rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass OrderAPIView(generics.GenericAPIView):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n\n    def get(self, request, pk):\n        return Response(self.get_serializer(get_object_or_404(self.get_queryset(), pk=pk)).data)\n'),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'inheritance: get_serializer() collects something else by key', FLAGGED, 'from rest_framework import generics, mixins, serializers, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ["id", "name"]\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n\nclass Noted:\n    def get_serializer(self, *args, **kwargs):\n        table = {}\n        for customer in Customer.objects.filter(order__in=args[0]):\n            table[customer.pk] = customer.name\n        kwargs[\'context\'] = {\'names\': table}\n        return super().get_serializer(*args, **kwargs)\n\n\nclass OrderViewSet(Noted, viewsets.ModelViewSet):\n    queryset = Order.objects.all()  # <-\n    serializer_class = OrderSerializer\n'),
    Form('DRF_N_PLUS_ONE/serializer-changed-hint', 'naming: the serializer may take the field out', FLAGGED, 'from rest_framework import serializers\n\nfrom shop.models import Order\nfrom shop.serializers import CustomerSerializer\n\n\nclass WrittenSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()  # <-\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        if not self.context.get("customer"):\n            self.fields.pop("customer")\n', 'shop/written_serializers.py'),
    Form('DRF_N_PLUS_ONE/serializer-changed-hint', 'naming: same name imported from another module', NOT_FLAGGED, "from rest_framework import serializers\n\nfrom shop.models import Order\nfrom shop.serializers import CustomerSerializer\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ['id', 'customer']\n", 'shop/v3/serializers.py'),
    Form('DRF_N_PLUS_ONE/serializer-call-hint', 'receiver: a serializer that may take the field out', FLAGGED, 'from rest_framework import serializers\n\nfrom shop.models import Order\nfrom shop.serializers import CustomerSerializer\n\n\nclass ShortSerializer(serializers.ModelSerializer):\n    customer = CustomerSerializer()\n\n    class Meta:\n        model = Order\n        fields = ["id", "customer"]\n\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        if not self.context.get("customer"):\n            self.fields.pop("customer")\n\n\ndef export():\n    return ShortSerializer(Order.objects.filter(total__gt=0), many=True).data  # <-\n'),
    Form('DRF_N_PLUS_ONE/serializer-call-hint', 'wrapping: select_related', NOT_FLAGGED, "from rest_framework import generics, viewsets\nfrom rest_framework.response import Response\n\nfrom shop.models import Order\nfrom shop.serializers import OrderSerializer\n\n\ndef export():\n    rows = Order.objects.select_related('customer')\n    return OrderSerializer(rows, many=True).data\n"),
    Form('DRF_N_PLUS_ONE/view-queryset-hint', 'wrapping: a mixin of a package, the relation is loaded', NOT_FLAGGED, 'from audit_package.views import AuditMixin\nfrom rest_framework import viewsets\n\nfrom shop.models import Order\nfrom shop.serializers import OrderSerializer\n\n\nclass OrderViewSet(AuditMixin, viewsets.ModelViewSet):\n    queryset = Order.objects.select_related("customer")\n    serializer_class = OrderSerializer\n'),
    Form("DRF_N_PLUS_ONE/view-queryset", "receiver: the queryset finds the parent, the serializer prints its rows", NOT_FLAGGED,
         HEAD.replace("from shop.models import Order", "from shop.models import Customer, Order") + "class CustomerOrdersView(generics.GenericAPIView):\n    queryset = Customer.objects.all()\n    serializer_class = OrderSerializer\n\n"
         "    def get(self, request, *args, **kwargs):\n        return Response(OrderSerializer(self.get_object().orders.select_related('customer'), many=True).data)\n"),
]

AXES = {'DRF_N_PLUS_ONE/serializer-call-hint': {'naming': 'n/a: the same check as serializer-call, whose forms have it',
            'arguments': 'n/a: the same check as serializer-call, whose forms have it',
            'iteration': 'n/a: the same check as serializer-call, whose forms have it',
            'binding': 'n/a: the same check as serializer-call, whose forms have it',
            'strings': 'n/a: the same check as serializer-call, whose forms have it',
            'async': 'n/a: the same check as serializer-call, whose forms have it',
            'py2': 'n/a: the same check as serializer-call, whose forms have it',
            'js': 'n/a: the same check as serializer-call, whose forms have it'},
        'DRF_N_PLUS_ONE/serializer-changed-hint': {'receiver': 'n/a: the same check as serializer-changed, whose forms have it',
            'arguments': 'n/a: the same check as serializer-changed, whose forms have it',
            'iteration': 'n/a: the same check as serializer-changed, whose forms have it',
            'binding': 'n/a: the same check as serializer-changed, whose forms have it',
            'strings': 'n/a: the same check as serializer-changed, whose forms have it',
            'wrapping': 'n/a: the same check as serializer-changed, whose forms have it',
            'async': 'n/a: the same check as serializer-changed, whose forms have it',
            'py2': 'n/a: the same check as serializer-changed, whose forms have it',
            'js': 'n/a: the same check as serializer-changed, whose forms have it'},
        'DRF_N_PLUS_ONE/view-queryset-hint': {'async': 'n/a: the same check as view-queryset, whose forms have it',
            'py2': 'n/a: the same check as view-queryset, whose forms have it',
            'js': 'n/a: the same check as view-queryset, whose forms have it'},

    "DRF_N_PLUS_ONE/view-queryset": {
        "arguments": "n/a: a class attribute, no call arguments decide the form",
        "iteration": "n/a: DRF iterates the rows itself; no loop in the code",
        "binding": "n/a: queryset is a class attribute (forms of the none() binding above)",
        "strings": "n/a: no text is built",
        "async": "n/a: DRF views are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
    "DRF_N_PLUS_ONE/serializer-changed": {
        "receiver": "n/a: the field is a class attribute of the serializer",
        "arguments": "n/a: the field class decides the form, not its arguments",
        "iteration": "n/a: DRF iterates the rows itself",
        "binding": "n/a: the view is found by serializer_class",
        "strings": "n/a: no text is built",
        "wrapping": "n/a: the wrapping forms are those of view-queryset (select_related in the view)",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
    "DRF_N_PLUS_ONE/serializer-call": {
        "receiver": "n/a: the queryset helper is shared with QUERY_IN_LOOP (queryset_variables_of)",
        "arguments": "n/a: many=True is the form; other arguments do not change it",
        "iteration": "n/a: the serializer iterates the rows itself",
        "strings": "n/a: no text is built",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
    "DRF_N_PLUS_ONE/list-not-proven": {
        "naming": "n/a: only the bases of the view decide, the rest is view-queryset",
        "receiver": "n/a: only the bases of the view decide, the rest is view-queryset",
        "arguments": "n/a: only the bases of the view decide, the rest is view-queryset",
        "iteration": "n/a: only the bases of the view decide, the rest is view-queryset",
        "binding": "n/a: only the bases of the view decide, the rest is view-queryset",
        "strings": "n/a: only the bases of the view decide, the rest is view-queryset",
        "wrapping": "n/a: only the bases of the view decide, the rest is view-queryset",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
}
