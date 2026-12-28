"""Forms of SERIALIZER_QUERY sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.db import models


class VisibleManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(hidden=False)


class Customer(models.Model):
    name = models.CharField(max_length=100)
    data = models.JSONField(default=dict)
    joined = models.DateTimeField(auto_now_add=True)


class Order(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")
    hidden = models.BooleanField(default=False)
    objects = models.Manager()
    visible = VisibleManager()
'''
VIEWS = '''from rest_framework import viewsets

from shop.models import Customer
from shop.serializers import CustomerSerializer


class CustomerViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Customer.objects.all()
    serializer_class = CustomerSerializer
'''
SIGNUP = "from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\ndef sign_up(request):\n    Customer.objects.create(name=request.POST['name'])\n    return JsonResponse({})\n\n\nurlpatterns = [path('sign-up/', sign_up)]\n"
SUPPORT_FILES = {"shop/signup.py": SIGNUP, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/urls.py": "from rest_framework.routers import DefaultRouter\n\nfrom shop.views import CustomerViewSet\n\nrouter = DefaultRouter()\n"
                                 "router.register('customers', CustomerViewSet)\nurlpatterns = router.urls\n",
                 "shop/views.py": VIEWS}
HEAD = ("from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\n"
        "class CustomerSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
        "    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n")
PATH = "shop/serializers.py"

FORMS = [
    # object-relation
    Form("SERIALIZER_QUERY/row-of-long-table", "naming: related manager all()", FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        return [order.id for order in obj.orders.all()]  # <-\n", PATH),
    Form("SERIALIZER_QUERY/row-of-long-table", "naming: count()", FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        return obj.orders.count()  # <-\n", PATH),
    Form("SERIALIZER_QUERY/row-of-long-table", "receiver: to_representation", FLAGGED, HEAD +
         "    def to_representation(self, instance):\n        data = super().to_representation(instance)\n"
         "        data['n'] = instance.orders.filter(hidden=False).count()  # <-\n        return data\n", PATH),
    Form("SERIALIZER_QUERY/object-relation", "naming: JSONField get with a default", NOT_FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        return obj.data.get('orders', [])\n", PATH),
    Form("SERIALIZER_QUERY/object-relation", "wrapping: prefetched through get_serializer_class", NOT_FLAGGED,
         "from rest_framework import serializers, viewsets\n\nfrom shop.models import Customer\n\n\n"
         "class CustomerReadSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
         "    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n"
         "    def get_orders(self, obj):\n        return [order.id for order in obj.orders.all()]\n\n\n"
         "class CustomerReadViewSet(viewsets.ReadOnlyModelViewSet):\n    def get_serializer_class(self):\n"
         "        return CustomerReadSerializer\n\n"
         "    def get_queryset(self):\n        return Customer.objects.prefetch_related('orders')\n",
         "shop/read_views.py"),
    # model-query
    Form("SERIALIZER_QUERY/model-query", "naming: Model.objects.filter", FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n", PATH),
    Form("SERIALIZER_QUERY/model-query", "wrapping: serializer of one object", NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\n"
         "class CustomerCardSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
         "    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n"
         "    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n\n\n"
         "def show(customer):\n    return CustomerCardSerializer(customer).data\n", "shop/card.py"),
    # custom-manager-query
    Form("SERIALIZER_QUERY/model-query", "receiver: a helper of create()", NOT_FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        return 0\n\n    def create(self, validated_data):\n        customer = super().create(validated_data)\n        self.get_waiting(customer)\n        return customer\n\n    def get_waiting(self, obj):\n        return Order.objects.filter(customer=obj).count()\n", PATH),
    Form("SERIALIZER_QUERY/model-query", "receiver: a helper of a field method", FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        return self.get_waiting(obj)\n\n    def get_waiting(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n", PATH),
    Form("SERIALIZER_QUERY/model-query", "receiver: a field with method_name", FLAGGED, HEAD +
         "    waiting = serializers.SerializerMethodField(method_name=\"get_waiting_orders\")\n\n    def get_waiting_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n", PATH),
    Form("SERIALIZER_QUERY/model-query", "receiver: a field added in __init__", FLAGGED, HEAD +
         "    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.fields[\"waiting\"] = serializers.SerializerMethodField()\n\n    def get_waiting(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n", PATH),
    Form("SERIALIZER_QUERY/model-query", "wrapping: the list returns before the query", NOT_FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        view = self.context.get(\"view\")\n        if view and view.action != \"retrieve\":\n            return None\n        return Order.objects.filter(customer=obj).count()\n", PATH),
    Form("SERIALIZER_QUERY/model-query", "wrapping: every other action returns before the query", FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        view = self.context.get(\"view\")\n        if view and view.action != \"list\":\n            return None\n        return Order.objects.filter(customer=obj).count()  # <-\n", PATH),
    Form("SERIALIZER_QUERY/custom-manager-query", "receiver: own manager", FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        return Order.visible.filter(customer=obj).count()  # <-\n", PATH),
    Form("SERIALIZER_QUERY/custom-manager-query", "receiver: dict of the object", NOT_FLAGGED, HEAD +
         "    def get_orders(self, obj):\n        return obj.data.get('visible')\n", PATH),
    Form('SERIALIZER_QUERY/object-relation', 'binding: annotation read first, a query only when missing', NOT_FLAGGED, "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        annotated = getattr(obj, 'orders__count', None)\n        if annotated is not None:\n            return annotated\n        return obj.orders.count()\n", 'shop/serializers.py'),
    Form('SERIALIZER_QUERY/object-relation', 'wrapping: the view lists with another serializer', NOT_FLAGGED, "from rest_framework import serializers, viewsets\n\nfrom shop.models import Customer, Order\n\n\nclass CustomerListSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ['id']\n\n\nclass FullCustomerSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return obj.orders.count()\n\n\nclass FullCustomerViewSet(viewsets.ModelViewSet):\n    queryset = Customer.objects.all()\n    serializer_class = FullCustomerSerializer\n\n    def get_serializer_class(self):\n        if self.action == 'list':\n            return CustomerListSerializer\n        return FullCustomerSerializer\n", 'shop/full_{n}.py'),
    # model-query-hint
    Form("SERIALIZER_QUERY/model-query-hint", "wrapping: one object or a list, a variable decides", FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\n"
         "class LedgerSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
         "    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n"
         "    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n"
         "\n\ndef ledger(customers, many):\n    return LedgerSerializer(customers, many=many).data\n", "shop/ledger.py"),
    Form("SERIALIZER_QUERY/model-query-hint", "receiver: the list is only described, not answered", FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\n"
         "class MineSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
         "    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n"
         "    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n"
         "\n\n@describe(MineSerializer(many=True))\ndef mine(pk):\n    return MineSerializer(Customer.objects.get(pk=pk)).data\n", "shop/mine.py"),
    Form("SERIALIZER_QUERY/model-query-hint", "receiver: one object is passed", NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\n"
         "class SlipSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
         "    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n"
         "    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n"
         "\n\ndef slip(pk):\n    return SlipSerializer(Customer.objects.get(pk=pk)).data\n", "shop/slip.py"),
    Form("SERIALIZER_QUERY/model-query-hint", "wrapping: asked once and kept on the serializer", FLAGGED, HEAD +
         "    rates = None\n\n    def get_orders(self, obj):\n        if self.rates is None:\n            self.rates = list(Order.objects.filter(hidden=False))  # <-\n        return len(self.rates)\n", PATH),
    Form("SERIALIZER_QUERY/model-query-hint", "receiver: the list holds the customers of one user", FLAGGED,
         "from rest_framework import serializers, viewsets\n\nfrom shop.models import Customer, Order\n\n\n"
         "class OwnSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
         "    class Meta:\n        model = Order\n        fields = ['id', 'orders']\n\n"
         "    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj.customer).count()  # <-\n"
         "\n\nclass OwnViewSet(viewsets.ReadOnlyModelViewSet):\n    serializer_class = OwnSerializer\n\n    def get_queryset(self):\n        return Order.objects.filter(customer=self.request.user)\n", "shop/own.py"),
    # admin-column
    Form("SERIALIZER_QUERY/admin-column", 'receiver: the base class comes from a package', FLAGGED,
         "from django.contrib import admin\n\nfrom audit.admin import AuditedAdmin\n\nfrom shop.models import Customer, Order\n\n\nclass BuyerAdmin(AuditedAdmin):\n    list_display = ['name', 'orders_count']\n\n    def orders_count(self, customer):\n        return Order.objects.filter(customer=customer).count()  # <-\n\n\nadmin.site.register(Customer, BuyerAdmin)\n",
         'shop/admin.py'),
    Form("SERIALIZER_QUERY/admin-column", 'receiver: a method that is no column', NOT_FLAGGED,
         "from django.contrib import admin\n\nfrom audit.admin import AuditedAdmin\n\nfrom shop.models import Customer, Order\n\n\nclass BuyerAdmin(AuditedAdmin):\n    list_display = ['name']\n\n    def orders_count(self, customer):\n        return Order.objects.filter(customer=customer).count()\n\n\nadmin.site.register(Customer, BuyerAdmin)\n",
         'shop/admin.py'),
    Form("SERIALIZER_QUERY/admin-column", 'arguments: pages of ten rows', NOT_FLAGGED,
         "from django.contrib import admin\n\nfrom audit.admin import AuditedAdmin\n\nfrom shop.models import Customer, Order\n\n\nclass BuyerAdmin(AuditedAdmin):\n    list_display = ['name', 'orders_count']\n    list_per_page = 10\n\n    def orders_count(self, customer):\n        return Order.objects.filter(customer=customer).count()\n\n\nadmin.site.register(Customer, BuyerAdmin)\n",
         'shop/admin.py'),
    Form("SERIALIZER_QUERY/admin-column", 'binding: the key is parsed out of a text of the row', NOT_FLAGGED,
         "from django.contrib import admin\n\nfrom audit.admin import AuditedAdmin\n\nfrom shop.models import Customer, Order\n\n\nclass BuyerAdmin(AuditedAdmin):\n    list_display = ['name', 'orders_count']\n\n    def orders_count(self, customer):\n        data = parse(customer.data)\n        return Order.objects.filter(customer=data['id']).count()\n\n\nadmin.site.register(Customer, BuyerAdmin)\n",
         'shop/admin.py'),
    Form("SERIALIZER_QUERY/admin-column", 'binding: a table of names kept by hand', NOT_FLAGGED,
         "from django.contrib import admin\nfrom audit.admin import AuditedAdmin\n\nfrom shop.models import Order\nfrom django.db import models\n\n\nclass Supplier(models.Model):\n    name = models.CharField(max_length=80, unique=True)\n\n\nclass SupplierAdmin(AuditedAdmin):\n    list_display = ['name', 'orders_count']\n\n    def orders_count(self, supplier):\n        return Order.objects.filter(supplier=supplier).count()\n\n\nadmin.site.register(Supplier, SupplierAdmin)\n",
         'shop/admin.py'),
    Form("SERIALIZER_QUERY/admin-column", 'binding: a table nobody is seen to fill', NOT_FLAGGED,
         'from django.contrib import admin\n\nfrom shop.models import Order\n\n\ndef twins(order):\n    return Order.objects.filter(customer_id=order.customer_id).count()\n\n\n@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n    list_display = [\'id\', twins]\n',
         'shop/admin.py'),
    Form("SERIALIZER_QUERY/admin-column", 'naming: get_list_display()', FLAGGED,
         "from django.contrib import admin\n\nfrom shop.models import Customer, Order\n\n\n@admin.register(Customer)\nclass CustomerAdmin(admin.ModelAdmin):\n    def get_list_display(self, request):\n        return ['name', 'paid']\n\n    def paid(self, customer):\n        return Order.objects.filter(customer=customer).exists()  # <-\n",
         'shop/admin.py'),
    # query-over-filled-table
    Form("SERIALIZER_QUERY/query-over-filled-table", 'wrapping: a list whose length nobody knows', NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass ShelfSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n\n\ndef shelf(customers):\n    return ShelfSerializer(customers, many=True).data\n",
         'shop/shelf.py'),
    Form("SERIALIZER_QUERY/model-query", 'wrapping: the whole table, one row at the call and all rows in the list', FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass AllSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n\n\ndef every(request):\n    customers = Customer.objects.order_by('-id')\n    return AllSerializer(customers, many=True, context={'request': request}).data\n",
         'shop/every.py'),
    Form("SERIALIZER_QUERY/query-over-filled-table", 'wrapping: the staff gets the whole table, a visitor his rows', FLAGGED,
         "from rest_framework import serializers\nfrom rest_framework.viewsets import ReadOnlyModelViewSet\n\nfrom shop.models import Customer, Order\n\n\nclass RankSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n\n\nclass OrderViewSet(ReadOnlyModelViewSet):\n    serializer_class = RankSerializer\n\n    def get_queryset(self):\n        user = self.request.user\n        if user.is_staff:\n            return Customer.objects.all()\n        return Customer.objects.filter(name=user.username)\n",
         'shop/rank.py'),
    Form("SERIALIZER_QUERY/query-over-filled-table", 'naming: the field is declared with a source, nobody calls the method', NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass SentSerializer(serializers.ModelSerializer):\n    orders = serializers.IntegerField(source='total')\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n\n\ndef sent(request):\n    return SentSerializer(Customer.objects.all(), many=True).data\n",
         'shop/sent.py'),
    Form("SERIALIZER_QUERY/query-over-filled-table", 'wrapping: the list asks for a short set of fields', NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass CardSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    def __init__(self, *args, card=None, **kwargs):\n        super().__init__(*args, **kwargs)\n        if card == 'short':\n            self.fields.pop('orders')\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n\n\ndef cards(request):\n    return CardSerializer(Customer.objects.all(), many=True, card='short').data\n",
         'shop/cards.py'),
    Form("SERIALIZER_QUERY/query-over-filled-table", 'wrapping: the serializer of the list puts another one in the place of the field', NOT_FLAGGED,
         "from rest_framework import serializers\nfrom rest_framework.viewsets import ReadOnlyModelViewSet\n\nfrom shop.models import Customer, Order\n\n\nclass CardSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n\n\nclass NameSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Customer\n        fields = ['id', 'name']\n\n\nclass OrderPageSerializer(serializers.ModelSerializer):\n    customer = CardSerializer(read_only=True)\n\n    class Meta:\n        model = Order\n        fields = ['id', 'customer']\n\n\nclass OrderRowSerializer(OrderPageSerializer):\n    customer = NameSerializer(read_only=True)\n\n\ndef page(request, pk):\n    return OrderPageSerializer(Order.objects.get(pk=pk)).data\n\n\ndef rows(request):\n    return OrderRowSerializer(Order.objects.all(), many=True).data\n",
         'shop/rows.py'),
    Form("SERIALIZER_QUERY/model-query", 'binding: a filter that only runs when the request asks for it', FLAGGED,
         "from rest_framework import serializers\nfrom rest_framework.viewsets import ReadOnlyModelViewSet\n\nfrom shop.models import Customer, Order\n\n\nclass LineSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()  # <-\n\n\ndef lines(request):\n    rows = Customer.objects.order_by('name')\n    name = request.GET.get('name')\n    if name:\n        rows = rows.filter(name=name)\n    return LineSerializer(rows, many=True).data\n",
         'shop/lines.py'),
    Form("SERIALIZER_QUERY/query-over-filled-table", 'binding: the same rows cut to eight at the end', NOT_FLAGGED,
         "from rest_framework import serializers\nfrom rest_framework.viewsets import ReadOnlyModelViewSet\n\nfrom shop.models import Customer, Order\n\n\nclass LineSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n\n\ndef lines(request):\n    rows = Customer.objects.order_by('name')\n    name = request.GET.get('name')\n    if name:\n        rows = rows.filter(name=name)\n    return LineSerializer(rows[:8], many=True).data\n",
         'shop/lines.py'),
    Form("SERIALIZER_QUERY/query-over-filled-table", 'wrapping: the list is cut to ten rows', NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass TopSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n\n\ndef top(user):\n    customers = Customer.objects.filter(name=user.name).order_by('-id')[:10]\n    return TopSerializer(customers, many=True).data\n",
         'shop/top.py'),
    Form("SERIALIZER_QUERY/query-over-filled-table", 'binding: the value of the row is taken first', NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass SumSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        if hasattr(obj, 'total'):\n            return obj.total\n        return Order.objects.filter(customer=obj).count()\n\n\ndef sums(customers):\n    return SumSerializer(customers, many=True).data\n",
         'shop/sums.py'),
    Form("SERIALIZER_QUERY/query-over-filled-table", 'receiver: the list is only described', NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\nclass TaleSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n\n\n@describe(TaleSerializer(many=True))\ndef tale(pk):\n    return TaleSerializer(Customer.objects.get(pk=pk)).data\n",
         'shop/tale.py'),
    # source-not-proven
    Form("SERIALIZER_QUERY/source-not-proven", "wrapping: one object or a list, a variable decides", FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\n"
         "class ExportSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
         "    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n"
         "    def get_orders(self, obj):\n        return obj.orders.count()  # <-\n"
         "\n\ndef export(customers, many):\n    return ExportSerializer(customers, many=many).data\n", "shop/export.py"),
    Form("SERIALIZER_QUERY/source-not-proven", "receiver: one object is passed", NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Customer, Order\n\n\n"
         "class ReceiptSerializer(serializers.ModelSerializer):\n    orders = serializers.SerializerMethodField()\n\n"
         "    class Meta:\n        model = Customer\n        fields = ['id', 'orders']\n\n"
         "    def get_orders(self, obj):\n        return Order.objects.filter(customer=obj).count()\n"
         "\n\ndef receipt(pk):\n    return ReceiptSerializer(Customer.objects.get(pk=pk)).data\n", "shop/receipt.py"),
    Form('SERIALIZER_QUERY/object-relation', 'naming: count(), nothing shows that the table grows', FLAGGED, 'from django.db import models\nfrom rest_framework import serializers, viewsets\n\n\nclass Colour(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Shade(models.Model):\n    colour = models.ForeignKey(Colour, on_delete=models.CASCADE, related_name="shades")\n\n\nclass ColourSerializer(serializers.ModelSerializer):\n    shades = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Colour\n        fields = ["id", "shades"]\n\n    def get_shades(self, obj):\n        return obj.shades.count()  # <-\n\n\nclass ColourViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Colour.objects.all()\n    serializer_class = ColourSerializer\n', 'shop/colours.py'),
    Form('SERIALIZER_QUERY/object-relation', 'receiver: a list kept by hand', FLAGGED, 'from django.db import models\nfrom rest_framework import serializers, viewsets\n\n\nclass Colour(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Shade(models.Model):\n    colour = models.ForeignKey(Colour, on_delete=models.CASCADE, related_name="shades")\n\n\nclass ColourSerializer(serializers.ModelSerializer):\n    shades = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Colour\n        fields = ["id", "shades"]\n\n    def get_shades(self, obj):\n        return [shade.pk for shade in obj.shades.all()]  # <-\n\n\nclass ColourViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Colour.objects.all()\n    serializer_class = ColourSerializer\n', 'shop/colours.py'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'wrapping: nothing shows that the table grows', NOT_FLAGGED, 'from django.db import models\nfrom rest_framework import serializers, viewsets\n\n\nclass Colour(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Shade(models.Model):\n    colour = models.ForeignKey(Colour, on_delete=models.CASCADE, related_name="shades")\n\n\nclass ColourSerializer(serializers.ModelSerializer):\n    shades = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Colour\n        fields = ["id", "shades"]\n\n    def get_shades(self, obj):\n        return obj.shades.count()\n\n\nclass ColourViewSet(viewsets.ReadOnlyModelViewSet):\n    queryset = Colour.objects.all()\n    serializer_class = ColourSerializer\n', 'shop/colours.py'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'iteration: reports that visitors write', FLAGGED, 'from django.contrib import admin\nfrom django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()  # <-\n\n\nclass ReportList(generics.ListAPIView):\n    queryset = Report.objects.all()\n    serializer_class = ReportSerializer\n\n\nurlpatterns = [path("reports/", ReportList.as_view()), path("write/", write)]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'binding: reports only the staff enters in the admin', NOT_FLAGGED, 'from django.contrib import admin\nfrom django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nadmin.site.register(Report)\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()\n\n\nclass ReportList(generics.ListAPIView):\n    queryset = Report.objects.all()\n    serializer_class = ReportSerializer\n\n\nurlpatterns = [path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'arguments: a person who looks after the report, not its author', NOT_FLAGGED, 'from django.contrib import admin\nfrom django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\n\n\nclass Report(models.Model):\n    assigned_officer = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\ndef write(request):\n    Report.objects.create(assigned_officer=request.user)\n    return JsonResponse({})\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()\n\n\nclass ReportList(generics.ListAPIView):\n    queryset = Report.objects.all()\n    serializer_class = ReportSerializer\n\n\nurlpatterns = [path("reports/", ReportList.as_view()), path("write/", write)]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'binding: no address leads to the list', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\nclass ReportList(generics.ListAPIView):\n    queryset = Report.objects.all()\n    serializer_class = ReportSerializer\n\n\nurlpatterns = [path("write/", write)]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'wrapping: a function keeps the reports of the visitor', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\ndef visible_for(user):\n    return Report.objects.filter(models.Q(author=user) | models.Q(author=None))\n\n\nclass ReportList(generics.ListAPIView):\n    serializer_class = ReportSerializer\n\n    def get_queryset(self):\n        return visible_for(self.request.user)\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'wrapping: a function loads the relation', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\ndef with_photos():\n    return Report.objects.prefetch_related("photos")\n\n\nclass ReportList(generics.ListAPIView):\n    serializer_class = ReportSerializer\n\n    def get_queryset(self):\n        return with_photos()\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'arguments: the list does not ask for the field', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\nclass ReportList(generics.GenericAPIView):\n    queryset = Report.objects.all()\n\n    def get(self, request):\n        return Response(ReportSerializer(Report.objects.all(), many=True, fields=["id"]).data)\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'arguments: the list asks for the field', FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()  # <-\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\nclass ReportList(generics.GenericAPIView):\n    queryset = Report.objects.all()\n\n    def get(self, request):\n        return Response(ReportSerializer(Report.objects.all(), many=True, fields=["id", "pages"]).data)\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'binding: rows of the visitor stand next to the list', FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()  # <-\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\nclass ReportList(generics.GenericAPIView):\n    queryset = Report.objects.all()\n\n    def get(self, request):\n        own = Photo.objects.filter(report__author=request.user)\n        return Response({"own": own.count(), "all": ReportSerializer(Report.objects.all(), many=True).data})\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'wrapping: a method of the view keeps the reports of the visitor', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\nclass ReportList(generics.ListAPIView):\n    serializer_class = ReportSerializer\n\n    def visible(self):\n        return Report.objects.filter(models.Q(author=self.request.user) | models.Q(author=None))\n\n    def get_queryset(self):\n        return self.visible()\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'binding: a subquery about the visitor inside the rows of all', FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()  # <-\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\nclass ReportList(generics.GenericAPIView):\n    queryset = Report.objects.all()\n\n    def get(self, request):\n        liked = Photo.objects.filter(report=models.OuterRef("pk"), report__author=request.user)\n        return Response(ReportSerializer(Report.objects.annotate(mine=models.Exists(Photo.objects.filter(report__author=request.user))), many=True).data)\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'binding: the reports of everybody but the visitor', FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()  # <-\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\nclass ReportList(generics.GenericAPIView):\n    queryset = Report.objects.all()\n\n    def get(self, request):\n        return Response(ReportSerializer(Report.objects.filter(~models.Q(author=request.user)), many=True).data)\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
    Form('SERIALIZER_QUERY/row-of-long-table', 'wrapping: a function makes the condition about the visitor', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n\nclass Report(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass Photo(models.Model):\n    report = models.ForeignKey(Report, on_delete=models.CASCADE, related_name="photos")\n\n\nclass ReportSerializer(serializers.ModelSerializer):\n    pages = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Report\n        fields = ["id", "pages"]\n\n    def get_pages(self, report):\n        return report.photos.count()\n\n\ndef write(request):\n    Report.objects.create(author=request.user)\n    return JsonResponse({})\n\n\ndef written_by(user):\n    return models.Q(author=None) | models.Q(author=user)\n\n\nclass ReportList(generics.GenericAPIView):\n    queryset = Report.objects.all()\n\n    def get(self, request):\n        return Response(ReportSerializer(Report.objects.filter(written_by(request.user)), many=True).data)\n\n\nurlpatterns = [path("write/", write), path("reports/", ReportList.as_view())]\n'),
]

# ---------- a method of the base class: who runs it for a list ----------
KEEPER = ("from django.db import models\n\nfrom shop.models import Customer\n\n\n"
          "class ShelfManager(models.Manager):\n    def with_boxes(self):\n        return self.get_queryset().prefetch_related(models.Prefetch('boxes', queryset=Box.objects.all()))\n\n\n"
          "class Shelf(models.Model):\n    owner = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='shelves')\n    objects = ShelfManager()\n\n\n"
          "class Box(models.Model):\n    shelf = models.ForeignKey(Shelf, on_delete=models.CASCADE, related_name='boxes')\n    weight = models.IntegerField(default=0)\n\n\n")
SHELF = ("from rest_framework import serializers\nfrom rest_framework.response import Response\nfrom rest_framework.views import APIView\n" + KEEPER +
         "class ShelfSerializer(serializers.ModelSerializer):\n    boxes = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Shelf\n        fields = ['id', 'boxes']\n\n"
         "    def get_boxes(self, obj):\n        return [box.weight for box in obj.boxes.all()]{mark}\n\n\n")
HELPER = SHELF.replace("        return [box.weight for box in obj.boxes.all()]{mark}\n",
                       "        return self.get_weights(obj)\n\n    def get_weights(self, shelf):\n        return [box.weight for box in shelf.boxes.filter(weight__gt=1)]{mark}\n")
OVERRIDES = "class ShelfListSerializer(ShelfSerializer):\n    def get_boxes(self, obj):\n        return self.context['boxes'].get(obj.pk, [])\n\n\n"
KEEPS = "class ShelfListSerializer(ShelfSerializer):\n    pass\n\n\n"
ASKS_ABOVE = "class ShelfListSerializer(ShelfSerializer):\n    def get_boxes(self, obj):\n        rows = super().get_boxes(obj)\n        return rows[:3]\n\n\n"
SOMETIMES_ABOVE = ASKS_ABOVE.replace("        rows = super().get_boxes(obj)\n        return rows[:3]", "        if obj.pk in self.context['boxes']:\n            return self.context['boxes'][obj.pk]\n        return super().get_boxes(obj)")
NAMED_ABOVE = ASKS_ABOVE.replace("super().get_boxes(obj)", "ShelfSerializer.get_boxes(self, obj)")
TWO_HELPERS = HELPER.replace("        return self.get_weights(obj)\n", "        return self.first_weights(obj)\n\n    def first_weights(self, shelf):\n        return self.get_weights(shelf)[:3]\n")
ROUND = HELPER.replace("        return self.get_weights(obj)\n", "        return self.near(obj, 1)\n\n    def near(self, shelf, depth):\n        return self.far(shelf, depth - 1)\n\n"
                       "    def far(self, shelf, depth):\n        return self.near(shelf, depth) if depth > 0 else self.get_weights(shelf)\n")
OWN_FIRST = "class ShelfListSerializer(ShelfSerializer):\n    def first_weights(self, shelf):\n        return self.context['boxes'].get(shelf.pk, [])\n\n\n"
BY_NAME = OVERRIDES.replace("self.context['boxes'].get(obj.pk, [])", "getattr(self, 'get_weights')(obj)")
ABOVE_BY_NAME = OVERRIDES.replace("self.context['boxes'].get(obj.pk, [])", "getattr(super(), 'get_' + self.context['kind'])(obj)")
HANDS_ON = "def first(serializer, obj):\n    return serializer.get_weights(obj)[:1]\n\n\n" + OVERRIDES.replace("self.context['boxes'].get(obj.pk, [])", "first(self, obj)")
FIELD_ASKS = ("class WeightsField(serializers.ReadOnlyField):\n    def to_representation(self, value):\n        return self.parent.get_weights(value)\n\n\n"
              + OVERRIDES.replace("    def ", "    weights = WeightsField(source='*')\n\n    def "))
MIDDLE = OVERRIDES.replace("ShelfListSerializer", "ShortShelfSerializer") + "class ShelfListSerializer({}):\n    pass\n\n\n"
SHELVES = ("class Shelves(APIView):\n    def get(self, request):\n        shelves = Shelf.objects.filter(owner__name=request.user.username)\n"
           "        return Response(ShelfListSerializer(shelves, many=True, context={'boxes': {}}).data)\n\n\n")
ONE_SHELF = "class OneShelf(APIView):\n    def get(self, request, pk):\n        shelf = Shelf.objects.with_boxes().get(pk=pk)\n        return Response(ShelfSerializer(shelf).data)\n"
BOTH = ONE_SHELF + "\n\nclass Every(APIView):\n    def get(self, request):\n        return Response(ShelfSerializer(Shelf.objects.filter(owner__name='x'), many=True).data)\n"
FORMS += [
    Form("SERIALIZER_QUERY/object-relation", "wrapping: " + name, NOT_FLAGGED if mark == "" else FLAGGED, base.replace("{mark}", mark) + listed + SHELVES + rest, "shop/shelves.py")
    for name, base, listed, rest, mark in (
        ("the list has a class below with a method of its own", SHELF, OVERRIDES, ONE_SHELF, ""),
        ("the list has a class below that keeps the method", SHELF, KEEPS, ONE_SHELF, "  # <-"),
        ("the method of the class below asks the one above first", SHELF, ASKS_ABOVE, ONE_SHELF, "  # <-"),
        ("the class of the list overrides the method that calls the helper", HELPER, OVERRIDES, ONE_SHELF, ""),
        ("the class of the list keeps the method that calls the helper", HELPER, KEEPS, ONE_SHELF, "  # <-"),
        ("the method is overridden one class above that of the list", SHELF, MIDDLE.format("ShortShelfSerializer"), ONE_SHELF, ""),
        ("the method is overridden in a class beside that of the list", SHELF, MIDDLE.format("ShelfSerializer"), ONE_SHELF, "  # <-"),
        ("a second list uses the class above itself", SHELF, OVERRIDES, BOTH, "  # <-"),
        ("the method below asks the one above, which calls the helper", HELPER, ASKS_ABOVE, ONE_SHELF, "  # <-"),
        ("the method below asks the one above on some ways, which calls the helper", HELPER, SOMETIMES_ABOVE, ONE_SHELF, "  # <-"),
        ("the method below names the class above, which calls the helper", HELPER, NAMED_ABOVE, ONE_SHELF, "  # <-"),
        ("a helper calls the helper, the method below asks the one above", TWO_HELPERS, ASKS_ABOVE, ONE_SHELF, "  # <-"),
        ("a helper calls the helper, the method below has its own way", TWO_HELPERS, OVERRIDES, ONE_SHELF, ""),
        ("a helper calls the helper, the class below replaces the one between", TWO_HELPERS, OWN_FIRST, ONE_SHELF, ""),
        ("two helpers call each other and the third", ROUND, ASKS_ABOVE, ONE_SHELF, "  # <-"),
        ("the method below asks the one above by a name made at run time", HELPER, ABOVE_BY_NAME, ONE_SHELF, "  # <-"),
        ("the method below names the helper in getattr()", HELPER, BY_NAME, ONE_SHELF, "  # <-"),
        ("the method below gives the serializer to a function that calls the helper", HELPER, HANDS_ON, ONE_SHELF, "  # <-"),
        ("a field of the class below calls the helper of its serializer", HELPER, FIELD_ASKS, ONE_SHELF, "  # <-"),
    )
]

AXES = {
    'SERIALIZER_QUERY/row-of-long-table': {'arguments': 'n/a: the same check as object-relation', 'iteration': 'n/a: the same check as object-relation', 'binding': 'n/a: the same check as object-relation', 'strings': 'n/a: the same check as object-relation', 'async': 'n/a: the same check as object-relation', 'py2': 'n/a: the same check as object-relation', 'js': 'n/a: the same check as object-relation'},
    "SERIALIZER_QUERY/object-relation": {
        "arguments": "n/a: the method name decides the form (QUERYSET_METHODS)",
        "iteration": "n/a: the serializer runs the method per row; no loop in the code",
        "binding": "n/a: obj is the parameter of the method",
        "strings": "n/a: no text is built",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
    },
    "SERIALIZER_QUERY/model-query": {
        "receiver": "n/a: Model.objects is the form itself",
        "arguments": "n/a: the method name decides the form",
        "iteration": "n/a: the serializer runs the method per row",
        "binding": "n/a: forms of object-relation",
        "strings": "n/a: no text is built",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
        "naming": "n/a: the naming forms are those of object-relation",
    },
    "SERIALIZER_QUERY/custom-manager-query": {
        "arguments": "n/a: the method name decides the form",
        "iteration": "n/a: the serializer runs the method per row",
        "binding": "n/a: forms of object-relation",
        "strings": "n/a: no text is built",
        "wrapping": "n/a: the wrapping forms are those of object-relation and model-query",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
        "naming": "n/a: the naming forms are those of object-relation",
    },
    "SERIALIZER_QUERY/model-query-hint": {
        "arguments": "n/a: the method name decides the form",
        "iteration": "n/a: the serializer runs the method per row",
        "binding": "n/a: forms of object-relation",
        "strings": "n/a: no text is built",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
        "naming": "n/a: the naming forms are those of object-relation",
    },
    "SERIALIZER_QUERY/admin-column": {
        "iteration": "n/a: the list runs the method per row",
        "strings": "n/a: no text is built",
        "async": "n/a: the admin and DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django is Python only",
        "wrapping": "n/a: forms of N_PLUS_ONE/admin-list"
    },
    "SERIALIZER_QUERY/query-over-filled-table": {
        "iteration": "n/a: the list runs the method per row",
        "arguments": "n/a: the method name decides the form",
        "strings": "n/a: no text is built",
        "async": "n/a: the admin and DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django is Python only",
        "naming": "n/a: the naming forms are those of object-relation",
    },
    "SERIALIZER_QUERY/source-not-proven": {
        "arguments": "n/a: the method name decides the form",
        "iteration": "n/a: the serializer runs the method per row",
        "binding": "n/a: forms of object-relation",
        "strings": "n/a: no text is built",
        "async": "n/a: DRF serializers are sync",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: DRF is Python only",
        "naming": "n/a: the naming forms are those of object-relation",
    },
}
