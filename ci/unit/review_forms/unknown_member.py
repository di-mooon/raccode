"""Forms of UNKNOWN_MEMBER sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.db import models


class City(models.Model):
    name = models.CharField(max_length=50)


class Customer(models.Model):
    name = models.CharField(max_length=50)
    city = models.ForeignKey(City, on_delete=models.CASCADE)


class Order(models.Model):
    title = models.CharField(max_length=50)
    created = models.DateTimeField(auto_now_add=True)
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")

    @property
    def label(self):
        return self.title


class Line(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    count = models.IntegerField()


class BigOrder(Order):
    weight = models.IntegerField()


class Loose(models.Model):
    name = models.CharField(max_length=50)

    def __getattr__(self, name):
        return None
'''
AUDIT_MIGRATION = '''from django.db import migrations, models


class Migration(migrations.Migration):
    operations = [
        migrations.CreateModel(name="OrderRevision", fields=[
            ("order", models.ForeignKey(on_delete=models.CASCADE, related_name="revisions", to="shop.Order"))]),
        migrations.CreateModel(name="OrderRemark", fields=[("order", models.ForeignKey(on_delete=models.CASCADE, to="shop.Order"))]),
    ]
'''
HELPERS = '''def sort_rows(rows, request, allowed, default):
    wanted = request.GET.get("sort")
    if wanted in allowed:
        return rows.order_by(wanted)
    return rows.order_by(default)
'''
SUPPORT_FILES = {
    "shop/__init__.py": "", "shop/models.py": MODELS, "shop/helpers.py": HELPERS,
    "shop/settings.py": 'INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "shop"]\n'}
TASK = "from celery import shared_task\n\n\n@shared_task\ndef clean_carts():\n    pass\n"
SCHEDULE = "INSTALLED_APPS = ['shop']\nCELERY_BEAT_SCHEDULE = {\n    'clean': {\n        'task': 'shop.tasks.clean_carts',\n        'schedule': 60,\n    },\n}\n"
LOST_MODELS = "from django.db import models\n\n\nclass Parcel(models.Model):\n    title = models.CharField(max_length=9)\n"
LOST_FIELD = "    state = models.CharField(max_length=9)\n"
LOST_OTHER = "\n\nclass Letter(models.Model):\n    state = models.CharField(max_length=9)\n"
LOST_API = "from rest_framework import serializers\n\nfrom shop.models import Parcel\n\n\nclass ParcelSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Parcel\n        fields = ['title', 'state']\n"
LOST_PAGE = "from shop.models import Parcel\n\n\ndef waiting():\n    return Parcel.objects.filter(state__in=['new'])\n"
QUERY_HEAD = "from django.db.models import Count, F, Q\n\nfrom shop.helpers import sort_rows\nfrom shop.models import BigOrder, Customer, Loose, Order\n\n\n"
VIEW_HEAD = "from django.views.generic import ListView\nfrom rest_framework import filters, viewsets\n\nfrom shop.models import Order\n\n\n"
ADMIN_HEAD = "from django.contrib import admin\n\nfrom shop.models import Order\n\n\n@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n"
FILTER_HEAD = "import django_filters\n\nfrom shop.models import Order\n\n\nclass OrderFilter(django_filters.FilterSet):\n"
FILTER_META = "\n    class Meta:\n        model = Order\n        fields = []\n"
SERIALIZER_HEAD = "from rest_framework import serializers\n\nfrom shop.models import Order\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n"
FORM_HEAD = "from django import forms\n\nfrom shop.models import Order\n\n\nclass OrderForm(forms.ModelForm):\n"
FORM_META = "    class Meta:\n        model = Order\n        fields = ['title', 'customer']\n"


QUERIES = "shop/queries.py"


def rows(body):
    return QUERY_HEAD + "def rows(request, name):\n" + body


CALLEES = ("{0}", "row.{0}", "rows[0].{0}", "rows[0]", "make()", "make().{0}", "(lambda *a, **k: None)", "(row or make).{0}", "(row if rows else make)",
           "super().{0}", "'{0}'.{0}", "{{}}.{0}", "row.{0}[0]", "row.{0}.{0}", "self.{0}", "self.fields.{0}", "Order.{0}", "Order.objects.{0}",
           "row.__dict__.{0}", "(yield).{0}")
ARGUMENTS = ("", "1", "row", "'title'", "*row", "**row", "name=row", "row, 'title', 3", "row, name, 3", "'title', *row, title=1, **row", "['title', row]",
             "{'title': 1, **row}", "lambda: row", "(found := 1)", "'{% url x %}', None", "-1, ...", "b'title', 'title'", "f'{row}', 'title'", "*'ab', **{}")
CALLED = """get filter exclude create update annotate extra aggregate order_by values values_list only defer select_related in_bulk dates latest distinct
get_or_create update_or_create Prefetch Q F When Count Cast setattr getattr hasattr type dict list sorted get_model add_to_class register_lookup create_model
add_field append extend insert remove pop setdefault replace lower strip register path re_path url include reverse redirect render render_to_string as_view
action delay apply_async s send_task enqueue async_task connect send receiver isinstance upper relationship backref modelform_factory""".split()


def every_call():
    """Each name the checks look for, called in every way Python knows: the shape of the callee must never stop a check."""
    lines, number = [], 0
    for name in CALLED:
        for callee in CALLEES:
            lines.append("    {}({})\n".format(callee.format(name), ARGUMENTS[number % len(ARGUMENTS)]))
            number += 1
    return "from shop.models import Order\n\n\ndef calls(self, row, rows, make, name):\n" + "".join(lines)


def every_argument():
    """Each queryset method with every kind of argument: a number, a call, bytes or a lambda in the place of a name."""
    methods = ("filter exclude get create update annotate alias aggregate order_by values values_list only defer select_related in_bulk dates "
               "datetimes latest earliest distinct get_or_create update_or_create extra").split()
    lines = ["    Order.objects.{}({})\n".format(method, given) for method in methods for given in ARGUMENTS if "title=1" not in given and "name=" not in given]
    return "from shop.models import Order\n\n\ndef calls(self, row, rows, make, name):\n" + "".join(lines)


TRACE_FILTER = "import logging\n\n\nclass TraceFilter(logging.Filter):\n    def filter(self, record):\n        record.trace_id = 1\n        return True\n"


def log_config(text, mark="", handler=""):
    return ("LOGGING = {{\n    'version': 1,\n    'filters': {{'trace': {{'()': 'shop.trace.TraceFilter'}}}},\n    'formatters': {{'plain': {{\n        'format': '{}',{}\n    }}}},\n"
            "    'handlers': {{'console': {{{}'class': 'logging.StreamHandler', 'formatter': 'plain'}}}},\n    'root': {{'handlers': ['console']}},\n}}\n").format(text, mark, handler)


FORMS = [
    Form("UNKNOWN_MEMBER/query-name", "arguments: a nested path in filter()", FLAGGED, rows("    return Order.objects.filter(customer__town__name=name)  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "arguments: a nested path with a lookup that exists", NOT_FLAGGED, rows("    return Order.objects.filter(customer__city__name__icontains=name)\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "arguments: right after a relation", NOT_FLAGGED, rows("    return Order.objects.filter(customer__isnull=True, customer__in=name)\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "arguments: a text lookup on a relation", FLAGGED, rows("    return Order.objects.filter(customer__icontains=name)  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "arguments: misspelled", FLAGGED, rows("    return Order.objects.filter(title__icontain=name)  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "arguments: date parts", NOT_FLAGGED, rows("    return Order.objects.filter(created__date__gte=name, created__year=2020)\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "arguments: Q()", FLAGGED, rows("    return Order.objects.filter(Q(title=name) | Q(name=name))  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "arguments: F() and Count()", FLAGGED, rows("    return Order.objects.annotate(\n        size=Count('rows'),  # <-\n        old=F('created'),\n    )\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "naming: a reverse relation and its related name", NOT_FLAGGED, rows("    return Customer.objects.annotate(size=Count('orders__lines')).filter(orders__lines__count=1)\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "naming: an annotation of another query", NOT_FLAGGED, rows("    found = Order.objects.annotate(total=Count('lines'))\n    return found.filter(Q(total__gt=3))\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "binding: keys of a dictionary given with **", FLAGGED, rows("    wanted = {}\n    if name:\n        wanted['customer__title'] = name  # <-\n    return Order.objects.filter(**wanted)\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "binding: a list of allowed names handed to a function that orders", FLAGGED, rows("    return sort_rows(\n        Order.objects.all(),\n        request,\n        ['title', 'amount'],  # <-\n        '-created',\n    )\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "binding: allowed names that exist", NOT_FLAGGED, rows("    return sort_rows(Order.objects.all(), request, ['title', 'created'], '-created')\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "receiver: the id and the fields of a concrete parent", NOT_FLAGGED, rows("    return BigOrder.objects.filter(Q(id__in=name) | Q(title=name) | Q(lines__count=1))\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a relation the child does not have either", FLAGGED, rows("    return BigOrder.objects.filter(Q(height=1))  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a model fetched by its name", FLAGGED, rows("    from django.apps import apps\n    model = apps.get_model('shop', 'Order')\n    return model.objects.filter(Q(amount=1))  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "receiver: the model is not known", NOT_FLAGGED, rows("    return name.objects.filter(Q(amount=1), customer__town=1)\n"), QUERIES),

    Form("UNKNOWN_MEMBER/view-option", "arguments: ordering_fields", FLAGGED, VIEW_HEAD +
           "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    filter_backends = [filters.OrderingFilter]\n"
           "    ordering_fields = ['title', 'amount']  # <-\n", "shop/views.py"),
    Form("UNKNOWN_MEMBER/view-option", "arguments: search_fields with a sign and a path", NOT_FLAGGED, VIEW_HEAD +
           "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    filter_backends = [filters.SearchFilter]\n"
           "    search_fields = ['^title', '=customer__city__name']\n", "shop/views.py"),
    Form("UNKNOWN_MEMBER/view-option", "arguments: ordering of a ListView", FLAGGED, VIEW_HEAD +
           "class OrderList(ListView):\n    model = Order\n    ordering = ['-date']  # <-\n", "shop/views.py"),
    Form("UNKNOWN_MEMBER/view-option", "receiver: a backend of the project reads the option itself", NOT_FLAGGED, VIEW_HEAD +
           "class Sorter(filters.OrderingFilter):\n    def filter_queryset(self, request, queryset, view):\n        return queryset\n\n\n"
           "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    filter_backends = [Sorter]\n"
           "    ordering_fields = ['amount']\n", "shop/views.py"),

    Form("UNKNOWN_MEMBER/admin-option", "arguments: search_fields", FLAGGED, ADMIN_HEAD + "    search_fields = ['title', 'client__name']  # <-\n", "shop/admin.py"),
    Form("UNKNOWN_MEMBER/admin-option", "arguments: fields with a method of the admin class", NOT_FLAGGED, ADMIN_HEAD +
           "    fields = ['title', 'size']\n    readonly_fields = ['size']\n\n    def size(self, order):\n        return 1\n", "shop/admin.py"),

    Form("UNKNOWN_MEMBER/filter-field", "arguments: field_name", FLAGGED, FILTER_HEAD +
           "    client = django_filters.CharFilter(field_name='client__name')  # <-\n" + FILTER_META, "shop/filters.py"),
    Form("UNKNOWN_MEMBER/filter-field", "arguments: the first item of a pair of OrderingFilter", FLAGGED, FILTER_HEAD +
           "    order = django_filters.OrderingFilter(fields=(\n        ('title', 'title'),\n        ('amount', 'amount'),  # <-\n    ))\n" + FILTER_META, "shop/filters.py"),
    Form("UNKNOWN_MEMBER/filter-field", "binding: a filter with its own method", NOT_FLAGGED, FILTER_HEAD +
           "    old = django_filters.BooleanFilter(method='only_old')\n" + FILTER_META +
           "\n    def only_old(self, rows, name, value):\n        return rows\n", "shop/filters.py"),
    Form("UNKNOWN_MEMBER/filter-field", "receiver: the queryset given is of another model than Meta.model", NOT_FLAGGED, FILTER_HEAD.replace("import Order", "import Line, Order") +
           "    count = django_filters.NumberFilter()\n" + FILTER_META +
           "\n\ndef listed(request):\n    return OrderFilter(request.GET, queryset=Line.objects.all())\n", "shop/filters.py"),

    Form("UNKNOWN_MEMBER/method-name", "arguments: method of a filter", FLAGGED, FILTER_HEAD +
           "    old = django_filters.BooleanFilter(method='only_odl')  # <-\n" + FILTER_META +
           "\n    def only_old(self, rows, name, value):\n        return rows\n", "shop/filters.py"),
    Form("UNKNOWN_MEMBER/method-name", "arguments: SerializerMethodField without its method", FLAGGED, SERIALIZER_HEAD +
           "    size = serializers.SerializerMethodField()  # <-\n\n    class Meta:\n        model = Order\n        fields = ['size']\n", "shop/serializers.py"),

    Form("UNKNOWN_MEMBER/serializer-field", "arguments: source", FLAGGED, SERIALIZER_HEAD +
           "    city = serializers.CharField(source='customer.town', read_only=True)  # <-\n\n    class Meta:\n        model = Order\n        fields = ['city']\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "naming: a property, the url and the names of a parent serializer", NOT_FLAGGED, SERIALIZER_HEAD +
           "    label = serializers.CharField(read_only=True)\n\n    class Meta:\n        model = Order\n        fields = ['url', 'label', 'lines']\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "arguments: fields with a language of the project", NOT_FLAGGED, SERIALIZER_HEAD +
           "    class Meta:\n        model = Order\n        fields = ['*', '-title', 'amount']\n", "shop/serializers.py"),

    Form("UNKNOWN_MEMBER/serializer-field", "receiver: to_representation builds the whole answer", NOT_FLAGGED, SERIALIZER_HEAD +
           "    class Meta:\n        model = Order\n        fields = ['key', 'title']\n\n    def to_representation(self, obj):\n        return {'key': obj.pk, 'title': obj.title}\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "receiver: to_representation adds to the fields of the class", FLAGGED, SERIALIZER_HEAD +
           "    class Meta:\n        model = Order\n        fields = ['key', 'title']  # <-\n\n    def to_representation(self, obj):\n"
           "        return {**super().to_representation(obj), 'size': 1}\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "receiver: the rows are dictionaries that have the name", NOT_FLAGGED, SERIALIZER_HEAD +
           "    busy = serializers.BooleanField(read_only=True)\n\n    class Meta:\n        model = Order\n        fields = ['id', 'title', 'busy']\n\n\n"
           "def order_rows(orders, taken):\n    return [{'id': order.pk, 'title': order.title, 'busy': order.pk in taken} for order in orders]\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "receiver: a dictionary of something else has the name", FLAGGED, SERIALIZER_HEAD +
           "    busy = serializers.BooleanField(read_only=True)  # <-\n\n    class Meta:\n        model = Order\n        fields = ['id', 'title', 'busy']\n\n\n"
           "COLOURS = {'free': 'green', 'busy': 'red'}\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "receiver: a file with the names does not parse and may say more", NOT_FLAGGED, {"shop/serializers.py": SERIALIZER_HEAD +
           "    busy = serializers.BooleanField(read_only=True)\n\n    class Meta:\n        model = Order\n        fields = ['id', 'title', 'busy']\n",
           "shop/old_page.py": "from shop.serializers import OrderSerializer\n\nprint 'OrderSerializer', {'id': 1, 'title': 2, 'busy': 3}\n"}),

    Form("UNKNOWN_MEMBER/hook-name", "naming: clean_ of no field", FLAGGED, FORM_HEAD + FORM_META +
           "\n    def clean_name(self):  # <-\n        return 1\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/hook-name", "naming: clean_ of a field", NOT_FLAGGED, FORM_HEAD + FORM_META + "\n    def clean_title(self):\n        return 1\n", "shop/forms.py"),

    Form("UNKNOWN_MEMBER/form-key", "arguments: cleaned_data", FLAGGED, FORM_HEAD + FORM_META +
           "\n    def clean(self):\n        return self.cleaned_data['name']  # <-\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-key", "arguments: a field added in __init__", NOT_FLAGGED, FORM_HEAD + FORM_META +
           "\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.fields['name'] = forms.CharField()\n"
           "\n    def clean(self):\n        return self.cleaned_data['name']\n", "shop/forms.py"),

    Form("UNKNOWN_MEMBER/form-option", "arguments: widgets", FLAGGED, FORM_HEAD + FORM_META + "        widgets = {\n            'name': forms.Textarea(),  # <-\n        }\n", "shop/forms.py"),

    Form("UNKNOWN_MEMBER/key-as-attribute", "receiver: getattr of a dictionary", FLAGGED, "def read():\n    answer = {'state': 1}\n    return getattr(answer, 'state', None)  # <-\n", "shop/tools.py"),

    Form("UNKNOWN_MEMBER/attribute-text", "receiver: a class with __getattr__", NOT_FLAGGED, "from shop.models import Loose\n\n\ndef read():\n    row = Loose()\n    return getattr(row, 'state', None)\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/attribute-text", "receiver: a closed class", FLAGGED, "from shop.models import Order\n\n\ndef read():\n    row = Order()\n    return getattr(row, 'titel', None)  # <-\n", "shop/tools.py"),

    Form("UNKNOWN_MEMBER/hook-name", "naming: another method of the form adds the field", NOT_FLAGGED, FORM_HEAD + FORM_META +
           "\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.add_name()\n"
           "\n    def add_name(self):\n        self.fields['name'] = forms.CharField()\n\n    def clean_name(self):\n        return 1\n", "shop/forms.py"),

    Form("UNKNOWN_MEMBER/form-key", "arguments: a library gets the form by its dotted name", NOT_FLAGGED, FORM_HEAD + FORM_META +
           "\n    def clean(self):\n        return self.cleaned_data['name']\n\n\nSIGNUP_FORM = 'shop.forms.OrderForm'\n", "shop/forms.py"),

    Form("UNKNOWN_MEMBER/filter-field", "arguments: a filter set that is handed on may get other rows", NOT_FLAGGED, FILTER_HEAD +
           "    total = django_filters.NumberFilter(field_name='total')\n" + FILTER_META +
           "\n\ndef rows_of(request, rows, simple):\n    chosen = OrderFilter if simple else None\n    return chosen(request.GET, queryset=rows)\n", "shop/filters.py"),
    Form("UNKNOWN_MEMBER/filter-field", "arguments: a filter set that is handed on, a path the model has up to the lookup", FLAGGED, FILTER_HEAD +
           "    city = django_filters.CharFilter(field_name='customer__city', lookup_expr='icontains')  # <-\n" + FILTER_META +
           "\n\ndef rows_of(request, rows, simple):\n    chosen = OrderFilter if simple else None\n    return chosen(request.GET, queryset=rows)\n", "shop/filters.py"),

    Form("UNKNOWN_MEMBER/query-name", "naming: the model imported under another name", FLAGGED,
         "from shop.models import Order as Sale\n\n\ndef rows(name):\n    return Sale.objects.filter(customer__town=name)  # <-\n", QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "iteration: a comprehension over the query", FLAGGED,
         rows("    return [row.pk for row in Order.objects.filter(customer__town=name)]  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "strings: a part of the name is computed", NOT_FLAGGED, rows("    return Order.objects.order_by(f'customer__{name}')\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "wrapping: list() and exclude() around", FLAGGED,
         rows("    return list(Order.objects.exclude(title=name).filter(customer__town=name))  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "async: aget()", FLAGGED,
         QUERY_HEAD + "async def row(name):\n    return await Order.objects.aget(customer__town=name)  # <-\n", QUERIES),

    Form("UNKNOWN_MEMBER/query-name", "naming: related_name given by its place", NOT_FLAGGED, {
        "shop/models.py": SUPPORT_FILES["shop/models.py"] + "\n\nclass Tag(models.Model):\n    word = models.CharField(max_length=9)\n\n\n"
                          "class Card(models.Model):\n    tags = models.ManyToManyField(Tag, 'cards')\n",
        "shop/queries.py": "from shop.models import Tag\n\n\ndef rows():\n    return Tag.objects.filter(cards__isnull=True)\n"}),
    Form("UNKNOWN_MEMBER/query-name", "naming: related_name is a constant of the class", NOT_FLAGGED, {
        "shop/models.py": "CARDS = 'cards'\n" + SUPPORT_FILES["shop/models.py"] + "\n\nclass Tag(models.Model):\n    word = models.CharField(max_length=9)\n\n\nclass Card(models.Model):\n    NAME = 'leaves'\n    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name=NAME)\n",
        "shop/queries.py": "from shop.models import Tag\n\n\ndef rows():\n    return Tag.objects.filter(leaves__isnull=True)\n"}),
    Form("UNKNOWN_MEMBER/query-name", "naming: related_name is a constant of the class, another name is asked", FLAGGED, {
        "shop/models.py": "CARDS = 'cards'\n" + SUPPORT_FILES["shop/models.py"] + "\n\nclass Tag(models.Model):\n    word = models.CharField(max_length=9)\n\n\nclass Card(models.Model):\n    NAME = 'leaves'\n    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name=NAME)\n",
        "shop/queries.py": "from shop.models import Tag\n\n\ndef rows():\n    return Tag.objects.filter(leafs__isnull=True)  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "naming: related_name is a constant of the module", NOT_FLAGGED, {
        "shop/models.py": "CARDS = 'cards'\n" + SUPPORT_FILES["shop/models.py"] + "\n\nclass Tag(models.Model):\n    word = models.CharField(max_length=9)\n\n\nclass Card(models.Model):\n    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name=CARDS)\n",
        "shop/queries.py": "from shop.models import Tag\n\n\ndef rows():\n    return Tag.objects.filter(cards__isnull=True)\n"}),
    Form("UNKNOWN_MEMBER/query-name", "naming: add_to_class() with a constant", NOT_FLAGGED, {
        "shop/models.py": "CARDS = 'cards'\n" + SUPPORT_FILES["shop/models.py"] + "\n\nclass Tag(models.Model):\n    word = models.CharField(max_length=9)\n\n\ndef join(model):\n    model.add_to_class(CARDS, models.IntegerField(default=0))\n",
        "shop/queries.py": "from shop.models import Tag\n\n\ndef rows():\n    return Tag.objects.filter(cards__isnull=True)\n"}),
    Form("UNKNOWN_MEMBER/query-name", "arguments: a text that is searched for, no field", NOT_FLAGGED,
         "from django.contrib.postgres.search import SearchQuery, SearchRank, TrigramWordSimilarity\n\n" + rows(
             "    return Order.objects.annotate(near=TrigramWordSimilarity('Stephen', 'title'), rank=SearchRank('title', SearchQuery('cheese')))\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "binding: keys set in a branch that returns", NOT_FLAGGED,
         "from shop.models import Line\n" + rows("    wanted = {}\n    if name:\n        wanted['order__title'] = 1\n        return Line.objects.filter(**wanted)\n"
                                                 "    wanted['title'] = 1\n    return Order.objects.filter(**wanted)\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "binding: the variable gets another value after the test", NOT_FLAGGED,
         rows("    if name in ('newest', 'oldest'):\n        name = {'newest': '-created', 'oldest': 'created'}[name]\n        return Order.objects.order_by(name)\n    return None\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "strings: replace() makes the name", NOT_FLAGGED,
         rows("    return Order.objects.order_by(request.GET.get('s', 'customer_name').replace('customer_', 'customer__'))\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "strings: replace() makes a wrong name", FLAGGED,
         rows("    return Order.objects.order_by(request.GET.get('s', 'customer_town').replace('customer_', 'customer__'))  # <-\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "receiver: create() written on the model class", NOT_FLAGGED, {
        "shop/models.py": SUPPORT_FILES["shop/models.py"] + "\n\nclass Note(models.Model):\n    word = models.CharField(max_length=9)\n\n"
                          "    @classmethod\n    def create(cls, **options):\n        options.pop('notify', None)\n        return cls.objects.create(**options)\n",
        "shop/queries.py": "from shop.models import Note\n\n\ndef add():\n    return Note.create(**{'word': 'a', 'notify': True})\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a manager with a filter() of its own", NOT_FLAGGED, {
        "shop/models.py": SUPPORT_FILES["shop/models.py"] + "\n\nclass NoteManager(models.Manager):\n    def filter(self, *args, **names):\n        names.pop('quiet__now', None)\n"
                          "        return super().filter(*args, **names)\n\n\nclass Note(models.Model):\n    word = models.CharField(max_length=9)\n    objects = NoteManager()\n",
        "shop/queries.py": "from shop.models import Note\n\n\ndef found():\n    return Note.objects.filter(quiet__now=True)\n"}),
    Form("UNKNOWN_MEMBER/query-name", "arguments: defaults in a dictionary", NOT_FLAGGED,
         rows("    return Order.objects.update_or_create(**{'title': 1, 'defaults': {}})\n"), QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "receiver: rows of a relation inside of the function that orders", NOT_FLAGGED,
         "from shop.models import Order\n\n\ndef lines(orders, wanted):\n    return orders.get(pk=1).lines.order_by(wanted)\n\n\n"
         "def shown():\n    return lines(Order.objects.all(), 'count')\n", QUERIES),
    Form("UNKNOWN_MEMBER/query-name", "iteration: two conditions that take each other in", NOT_FLAGGED,
         rows("    first = second = Q(title='a')\n    for word in name:\n        first = second | Q(title=word)\n        second = first | Q(title=word)\n"
              "    return Order.objects.filter(first)\n"), QUERIES),

    Form("UNKNOWN_MEMBER/query-name", "arguments: every kind of argument of every queryset method before the wrong name", FLAGGED, every_argument() +
         "\n\ndef found(name):\n    return Order.objects.filter(customer__town=name)  # <-\n", "shop/calls.py"),
    Form("UNKNOWN_MEMBER/query-name", "wrapping: every kind of callee before the wrong name", FLAGGED, every_call() +
         "\n\ndef found(name):\n    return Order.objects.filter(customer__town=name)  # <-\n", "shop/calls.py"),

    Form("UNKNOWN_MEMBER/view-option", "naming: the model imported under another name", FLAGGED, VIEW_HEAD +
         "from shop.models import Order as Sale\n\n\nclass OrderList(ListView):\n    model = Sale\n    ordering = ['-date']  # <-\n", "shop/views.py"),
    Form("UNKNOWN_MEMBER/view-option", "binding: the names stand in a constant", FLAGGED, VIEW_HEAD +
         "FIELDS = ['title', 'amount']  # <-\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n"
         "    filter_backends = [filters.OrderingFilter]\n    ordering_fields = FIELDS\n", "shop/views.py"),
    Form("UNKNOWN_MEMBER/view-option", "strings: __all__ is no name", NOT_FLAGGED, VIEW_HEAD +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    filter_backends = [filters.OrderingFilter]\n"
         "    ordering_fields = '__all__'\n", "shop/views.py"),
    Form("UNKNOWN_MEMBER/view-option", "wrapping: a tuple with a chained queryset", FLAGGED, VIEW_HEAD +
         "class OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.filter(title='x').order_by('pk')\n"
         "    filter_backends = (filters.OrderingFilter,)\n    ordering_fields = ('title', 'amount')  # <-\n", "shop/views.py"),

    Form("UNKNOWN_MEMBER/admin-option", "naming: a method of the admin class of the same name", NOT_FLAGGED, ADMIN_HEAD +
         "    fields = ['title', 'amount']\n    readonly_fields = ['amount']\n\n    def amount(self, order):\n        return 1\n", "shop/admin.py"),
    Form("UNKNOWN_MEMBER/admin-option", "receiver: list_select_related of the admin class", FLAGGED, ADMIN_HEAD +
         "    list_select_related = ['client__city']  # <-\n", "shop/admin.py"),
    Form("UNKNOWN_MEMBER/admin-option", "binding: the names stand in a constant", FLAGGED,
         "from django.contrib import admin\n\nfrom shop.models import Order\n\nSEARCH = ['client__name']  # <-\n\n\n@admin.register(Order)\n"
         "class OrderAdmin(admin.ModelAdmin):\n    search_fields = SEARCH\n", "shop/admin.py"),
    Form("UNKNOWN_MEMBER/admin-option", "strings: the signs of search_fields", NOT_FLAGGED, ADMIN_HEAD +
         "    search_fields = ['^title', '=customer__name', '@title']\n", "shop/admin.py"),
    Form("UNKNOWN_MEMBER/admin-option", "wrapping: a tuple", FLAGGED, ADMIN_HEAD + "    search_fields = ('client__name',)  # <-\n", "shop/admin.py"),

    Form("UNKNOWN_MEMBER/filter-field", "naming: the name of the filter is the name of the field", FLAGGED, FILTER_HEAD +
         "    amount = django_filters.NumberFilter()  # <-\n" + FILTER_META, "shop/filters.py"),
    Form("UNKNOWN_MEMBER/filter-field", "strings: a computed name", NOT_FLAGGED, FILTER_HEAD +
         "    amount = django_filters.NumberFilter(field_name='am' + str(1))\n" + FILTER_META, "shop/filters.py"),
    Form("UNKNOWN_MEMBER/filter-field", "wrapping: a dictionary of OrderingFilter", NOT_FLAGGED, FILTER_HEAD +
         "    order = django_filters.OrderingFilter(fields={'title': 'name', 'created': 'date'})\n" + FILTER_META, "shop/filters.py"),

    Form("UNKNOWN_MEMBER/method-name", "naming: the method has the name", NOT_FLAGGED, SERIALIZER_HEAD +
         "    size = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Order\n        fields = ['size']\n\n"
         "    def get_size(self, order):\n        return 1\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/method-name", "receiver: a mixin whose child may bring the method", NOT_FLAGGED,
         "from rest_framework import serializers\n\n\nclass SizeMixin(serializers.Serializer):\n    size = serializers.SerializerMethodField()\n\n\n"
         "class Helper:\n    def get_size(self, order):\n        return 1\n\n\nclass OrderSerializer(SizeMixin, Helper):\n    pass\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/method-name", "binding: a method given as a function", NOT_FLAGGED, FILTER_HEAD +
         "    def only_old(self, rows, name, value):\n        return rows\n\n    old = django_filters.BooleanFilter(method=only_old)\n" + FILTER_META,
         "shop/filters.py"),
    Form("UNKNOWN_MEMBER/method-name", "strings: method_name of a SerializerMethodField", FLAGGED, SERIALIZER_HEAD +
         "    size = serializers.SerializerMethodField(method_name='read_sise')  # <-\n\n    class Meta:\n        model = Order\n        fields = ['size']\n\n"
         "    def read_size(self, order):\n        return 1\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/method-name", "wrapping: a decorated method", NOT_FLAGGED, SERIALIZER_HEAD +
         "    size = serializers.SerializerMethodField()\n\n    class Meta:\n        model = Order\n        fields = ['size']\n\n"
         "    @staticmethod\n    def get_size(order):\n        return 1\n", "shop/serializers.py"),

    Form("UNKNOWN_MEMBER/serializer-field", "receiver: a field of a parent serializer", NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Order\n\n\nclass Base(serializers.ModelSerializer):\n"
         "    size = serializers.IntegerField()\n\n\nclass OrderSerializer(Base):\n    class Meta:\n        model = Order\n        fields = ['size']\n",
         "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "binding: the names stand in a constant", NOT_FLAGGED,
         "from rest_framework import serializers\n\nfrom shop.models import Order\n\nFIELDS = ['title', 'label']\n\n\n"
         "class OrderSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Order\n        fields = FIELDS\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "strings: source='*' is the whole object", NOT_FLAGGED, SERIALIZER_HEAD +
         "    all_of_it = serializers.DictField(source='*')\n\n    class Meta:\n        model = Order\n        fields = ['all_of_it']\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-field", "wrapping: a source of a list of children", FLAGGED, SERIALIZER_HEAD +
         "    names = serializers.ListField(child=serializers.CharField(), source='customer.names', read_only=True)  # <-\n\n"
         "    class Meta:\n        model = Order\n        fields = ['names']\n", "shop/serializers.py"),

    Form("UNKNOWN_MEMBER/serializer-meta", "naming: a misspelled read-only field", FLAGGED, SERIALIZER_HEAD +
         "    class Meta:\n        model = Order\n        fields = ['title', 'customer']\n        read_only_fields = ['custmer']  # <-\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-meta", "receiver: a field of the model that is not shown", NOT_FLAGGED, SERIALIZER_HEAD +
         "    class Meta:\n        model = Order\n        fields = ['title', 'customer']\n        read_only_fields = ['created']\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-meta", "arguments: extra_kwargs", FLAGGED, SERIALIZER_HEAD +
         "    class Meta:\n        model = Order\n        fields = ['title', 'customer']\n"
         "        extra_kwargs = {'custmer': {'read_only': True}}  # <-\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-meta", "binding: the same names as fields", NOT_FLAGGED, SERIALIZER_HEAD +
         "    class Meta:\n        model = Order\n        fields = ['title', 'customer']\n        read_only_fields = fields\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-meta", "strings: another word", NOT_FLAGGED, SERIALIZER_HEAD +
         "    class Meta:\n        model = Order\n        fields = ['title', 'customer']\n        read_only_fields = ['pk']\n", "shop/serializers.py"),
    Form("UNKNOWN_MEMBER/serializer-meta", "wrapping: a tuple", FLAGGED, SERIALIZER_HEAD +
         "    class Meta:\n        model = Order\n        fields = ('title', 'customer')\n        read_only_fields = ('titel',)  # <-\n", "shop/serializers.py"),

    Form("UNKNOWN_MEMBER/form-option", "naming: a field the form declares itself", NOT_FLAGGED, FORM_HEAD +
         "    name = forms.CharField()\n\n" + FORM_META + "        labels = {'name': 'Name', 'title': 'Title'}\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-option", "receiver: a form of a package outside the project", NOT_FLAGGED,
         "from django import forms\nfrom outside.forms import BaseForm\n\nfrom shop.models import Order\n\n\nclass OrderForm(BaseForm):\n" + FORM_META +
         "        labels = {'name': 'Name'}\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-option", "binding: labels", FLAGGED, FORM_HEAD + FORM_META + "        labels = {'name': 'Name'}  # <-\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-option", "wrapping: a call around the text of the label", FLAGGED, FORM_HEAD + FORM_META +
         "        help_texts = {'name': str('Name')}  # <-\n", "shop/forms.py"),

    Form("UNKNOWN_MEMBER/form-key", "naming: a field the form declares itself", NOT_FLAGGED, FORM_HEAD + "    name = forms.CharField()\n\n" + FORM_META +
         "\n    def clean(self):\n        return self.cleaned_data['name']\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-key", "receiver: self.fields", FLAGGED, FORM_HEAD + FORM_META +
         "\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.fields['name'].required = False  # <-\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-key", "iteration: a computed key", NOT_FLAGGED, FORM_HEAD + FORM_META +
         "\n    def clean(self):\n        return [self.cleaned_data[key] for key in self.fields]\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-key", "binding: the data is changed first", NOT_FLAGGED, FORM_HEAD + FORM_META +
         "\n    def clean(self):\n        self.cleaned_data.update(name='x')\n        return self.cleaned_data['name']\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-key", "strings: get()", FLAGGED, FORM_HEAD + FORM_META +
         "\n    def clean(self):\n        return self.cleaned_data.get('name')  # <-\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-key", "wrapping: a call around the value", FLAGGED, FORM_HEAD + FORM_META +
         "\n    def clean_title(self):\n        return str(self.cleaned_data['name']).strip()  # <-\n", "shop/forms.py"),

    Form("UNKNOWN_MEMBER/hook-name", "receiver: validate_ of a serializer", FLAGGED, SERIALIZER_HEAD +
         "    class Meta:\n        model = Order\n        fields = ['title']\n\n    def validate_order_title(self, value):  # <-\n        return value\n", "shop/serializers.py"),

    Form("UNKNOWN_MEMBER/form-key", "receiver: a function of the project adds the field", NOT_FLAGGED, "from django import forms\n\nfrom shop.models import Order\n\n\n"
         "def add_captcha(form):\n    form.fields['captcha'] = forms.CharField()\n\n\nclass OrderForm(forms.ModelForm):\n" + FORM_META +
         "\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        add_captcha(self)\n"
         "\n    def clean(self):\n        return self.cleaned_data['captcha']\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-key", "binding: clean() gives a new dictionary", NOT_FLAGGED, FORM_HEAD + FORM_META +
         "\n    def clean(self):\n        return {**super().clean(), 'total': 1}\n\n    def save(self, commit=True):\n        return self.cleaned_data['total']\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/form-option", "receiver: a factory gives the form other fields", NOT_FLAGGED, FORM_HEAD + FORM_META +
         "        widgets = {'created': forms.TextInput()}\n\n\nWide = forms.modelform_factory(Order, OrderForm, fields='__all__')\n", "shop/forms.py"),
    Form("UNKNOWN_MEMBER/view-option", "receiver: a view with a get_ordering() of its own", NOT_FLAGGED, VIEW_HEAD +
         "class OrderList(ListView):\n    model = Order\n    ordering = 'newest'\n\n    def get_ordering(self):\n        return {'newest': '-created'}[self.ordering]\n", "shop/views.py"),

    Form("UNKNOWN_MEMBER/key-as-attribute", "naming: a name of a method of other objects", NOT_FLAGGED,
         "def read():\n    answer = {'state': 1}\n    return hasattr(answer, 'read')\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/key-as-attribute", "arguments: hasattr before the key is read", FLAGGED,
         "def read():\n    answer = {'state': 1}\n    return answer['state'] if hasattr(answer, 'state') else None  # <-\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/key-as-attribute", "iteration: in a loop over names", NOT_FLAGGED,
         "def read(names):\n    answer = {'state': 1}\n    return [getattr(answer, name, None) for name in names]\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/key-as-attribute", "binding: the variable may be an object too", NOT_FLAGGED,
         "def read(answer):\n    if answer is None:\n        answer = {'state': 1}\n    return getattr(answer, 'state', None)\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/key-as-attribute", "strings: a computed name", NOT_FLAGGED,
         "def read(name):\n    answer = {'state': 1}\n    return getattr(answer, 'st' + name, None)\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/key-as-attribute", "wrapping: dict() and a call around", FLAGGED,
         "def read():\n    answer = dict(state=1)\n    return str(getattr(answer, 'state', None))  # <-\n", "shop/tools.py"),

    Form("UNKNOWN_MEMBER/attribute-text", "naming: an attribute some code sets", NOT_FLAGGED,
         "from shop.models import Order\n\n\ndef read():\n    row = Order()\n    row.seen = True\n    return getattr(row, 'seen', None)\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/attribute-text", "naming: attributes with computed names", NOT_FLAGGED,
         "class Options:\n    def __init__(self, values):\n        for name, value in values.items():\n            setattr(self, name, value)\n\n\n"
         "def read(options: Options):\n    return getattr(options, 'color', None)\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/attribute-text", "receiver: a protocol describes objects of others", NOT_FLAGGED,
         "from typing import Protocol\n\n\nclass Command(Protocol):\n    def run(self): ...\n\n\ndef read(command: Command):\n    return getattr(command, 'needs_client', False)\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/attribute-text", "arguments: hasattr", FLAGGED,
         "from shop.models import Order\n\n\ndef read():\n    row = Order()\n    return hasattr(row, 'titel')  # <-\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/attribute-text", "iteration: a row of a query", FLAGGED,
         "from shop.models import Order\n\n\ndef read():\n    for row in Order.objects.all():\n        print(getattr(row, 'titel', None))  # <-\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/attribute-text", "binding: a parameter with an annotation", FLAGGED,
         "from shop.models import Order\n\n\ndef read(row: Order):\n    return getattr(row, 'titel', None)  # <-\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/attribute-text", "strings: a computed name", NOT_FLAGGED,
         "from shop.models import Order\n\n\ndef read(name):\n    return getattr(Order(), 'tit' + name, None)\n", "shop/tools.py"),
    Form("UNKNOWN_MEMBER/attribute-text", "wrapping: a call around the value", FLAGGED,
         "from shop.models import Order\n\n\ndef read(row: Order):\n    return str(getattr(row, 'titel', '')).strip()  # <-\n", "shop/tools.py"),

    Form("UNKNOWN_MEMBER/query-name", "receiver: two services of one repository with a model of the same name", FLAGGED, {
        "billing/shop/__init__.py": "", "billing/shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.CharField(max_length=9)\n",
        "crm/shop/__init__.py": "", "crm/shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    number = models.CharField(max_length=9)\n",
        "billing/shop/views.py": "from .models import Order\n\n\ndef rows():\n    Order.objects.filter(title__in=[1])\n    return Order.objects.filter(number__in=[1])  # <-\n",
        "crm/shop/views.py": "from .models import Order\n\n\ndef rows():\n    Order.objects.filter(number__in=[1])\n    return Order.objects.filter(title__in=[1])  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "arguments: names given to a class that sorts in __init__ and in __call__", FLAGGED, {
        "shop/reports.py": "class Report:\n    def __init__(self, orders, lines, order_names, labels):\n        self.orders, self.labels = orders.order_by(*order_names), labels\n\n"
                           "    def __call__(self, orders, names, labels):\n        return orders.order_by(*names), labels\n",
        "shop/pages.py": "from shop.models import Order\nfrom shop.reports import Report\n\n\ndef page():\n"
                         "    report = Report(Order.objects.all(), [], ['titl'], ['anything'])  # <-\n"
                         "    return report(Order.objects.all(), ['titl'], ['anything'])  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "binding: forty conditions, each made of the two before it", FLAGGED, {
        "shop/pages.py": "from django.db.models import Q\n\nfrom shop.models import Order\n\n\ndef page():\n    q0 = Q(titl__in=[1])  # <-\n    q1 = q0 | Q(pk__in=[1])\n"
                         + "".join("    q{} = q{} | q{}\n".format(number, number - 1, number - 2) for number in range(2, 40)) + "    return Order.objects.filter(q39)\n"}),
    Form("UNKNOWN_MEMBER/query-name", "binding: thirty conditions narrow the rows one after the other", NOT_FLAGGED, {
        "shop/pages.py": "from django.apps import apps\n\n\ndef page(wanted):\n    rows = apps.get_model('shop', 'Order').objects.all()\n"
                         + "".join("    if wanted > {}:\n        rows = rows.filter(pk__gt={})\n".format(number, number) for number in range(30)) +
                         "    return rows.filter(title__in=[1])\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a method under a name of its own, taken from the object and from the class", FLAGGED, {
        "shop/reports.py": "class Report:\n    def sort(self, orders, names, labels):\n        return orders.order_by(*names), labels\n",
        "shop/pages.py": "from shop.models import Order\nfrom shop.reports import Report\n\nsort_any = Report.sort\n\n\ndef page():\n    report = Report()\n"
                         "    sort = report.sort\n    sort(Order.objects.all(), ['titl'], ['anything'])  # <-\n"
                         "    return sort_any(report, Order.objects.all(), ['titl'], ['anything'])  # <-\n"}),

    Form("UNKNOWN_MEMBER/query-name", "receiver: a model file of Python 2 may hold the relation", NOT_FLAGGED, {
        "shop/talks.py": "from django.db import models\n\n\nclass Thread(models.Model):\n    order = models.ForeignKey('shop.Order', help_text=ur'\\w')\n\n\n"
                         "class Message(models.Model):\n    order = models.ForeignKey('shop.Order', related_name='letters')\n",
        "shop/pages.py": "from shop.models import Order\n\n\ndef page():\n    Order.objects.filter(thread__pk__in=[1])\n    return Order.objects.filter(letters__pk__in=[1]).order_by(*['thread'])\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a file of Python 2 that does not speak of the name", FLAGGED, {
        "shop/talks.py": "from django.db import models\n\n\nclass Thread(models.Model):\n    order = models.ForeignKey('shop.Order', help_text=ur'\\w')\n",
        "shop/pages.py": "from shop.models import Order\n\n\ndef page():\n    return Order.objects.filter(titl__in=[1])  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a class whose base is outside of the project may hold the relation", NOT_FLAGGED, {
        "shop/talks.py": "from talks.models import BaseMessage\n\n\nclass Letter(BaseMessage):\n    pass\n",
        "shop/pages.py": "from shop.models import Customer\n\n\ndef page():\n    return Customer.objects.filter(letter__pk__in=[1], shop_letters__pk__in=[1])\n"}),
    Form("UNKNOWN_MEMBER/form-key", "receiver: a file that does not parse may have a child of the form", NOT_FLAGGED, {
        "shop/old.py": "from shop.forms import OrderForm\n\n\nclass NoteForm(OrderForm):\n    note = forms.CharField()\n    print 'made'\n",
        "shop/forms.py": "from django import forms\n\n\nclass OrderForm(forms.Form):\n    title = forms.CharField()\n\n    def clean(self):\n        return super().clean() or self.cleaned_data['note']\n"}),
    Form("UNKNOWN_MEMBER/serializer-field", "naming: extra_kwargs names the attribute behind the field", FLAGGED, {
        "shop/api.py": "from rest_framework import serializers\n\nfrom shop.models import Order\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    class Meta:\n"
                       "        model = Order\n        fields = [\n            'head',\n            'titel',  # <-\n        ]\n        extra_kwargs = {'head': {'source': 'title'}}\n"}),
    Form("UNKNOWN_MEMBER/serializer-field", "binding: extra_kwargs made elsewhere", NOT_FLAGGED, {
        "shop/api.py": "from rest_framework import serializers\n\nfrom shop.models import Order\nfrom shop.options import KWARGS\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n"
                       "    class Meta:\n        model = Order\n        fields = ['head']\n        extra_kwargs = KWARGS\n",
        "shop/options.py": "KWARGS = {'head': {'source': 'title'}}\n"}),
    Form("UNKNOWN_MEMBER/serializer-field", "naming: a setting names the address of the row", FLAGGED, {
        "shop/settings.py": SUPPORT_FILES["shop/settings.py"] + "REST_FRAMEWORK = {'PAGE_SIZE': 5, 'URL_FIELD_NAME': 'href'}\n",
        "shop/api.py": "from rest_framework import serializers\n\nfrom shop.models import Order\n\n\nclass OrderSerializer(serializers.HyperlinkedModelSerializer):\n"
                       "    class Meta:\n        model = Order\n        fields = [\n            'href',\n            'hrf',  # <-\n        ]\n"}),
    Form("UNKNOWN_MEMBER/serializer-field", "naming: the serializer names the address of the row itself", NOT_FLAGGED, {
        "shop/api.py": "from rest_framework import serializers\n\nfrom shop.models import Order\n\n\nclass OrderSerializer(serializers.HyperlinkedModelSerializer):\n"
                       "    url_field_name = 'link'\n\n    class Meta:\n        model = Order\n        fields = ['link', 'title']\n"}),
    Form("UNKNOWN_MEMBER/form-option", "receiver: a mixin without a model writes labels for the model form below it", FLAGGED, {
        "shop/forms.py": "from django import forms\n\nfrom shop.models import Order\n\n\nclass LabelsMixin(forms.Form):\n    class Meta:\n        labels = {\n            'title': 'Title',\n"
                         "            'titel': 'Title',  # <-\n        }\n\n\nclass OrderForm(LabelsMixin, forms.ModelForm):\n    class Meta(LabelsMixin.Meta):\n        model = Order\n"
                         "        fields = ['title']\n"}),
    Form("UNKNOWN_MEMBER/form-option", "receiver: another form takes the options over", NOT_FLAGGED, {
        "shop/forms.py": FORM_HEAD + "    class Meta:\n        model = Order\n        fields = ['title']\n        labels = {'customer': 'Customer'}\n\n\n"
                         "class OtherForm(forms.ModelForm):\n    class Meta(OrderForm.Meta):\n        fields = ['title', 'customer']\n"}),
    Form("UNKNOWN_MEMBER/form-option", "strings: messages for the errors of the whole form", NOT_FLAGGED, {
        "shop/forms.py": FORM_HEAD + "    class Meta:\n        model = Order\n        fields = ['title']\n        error_messages = {'__all__': {'unique': 'x'}, 'title': {}}\n"}),
    Form("UNKNOWN_MEMBER/query-name", "binding: relations that stand in no class of the module", NOT_FLAGGED, {
        "shop/more.py": "from django.db import models\n\nfrom shop.models import Order\n\nOrder.add_to_class('parent', models.ForeignKey('self', null=True, on_delete=models.CASCADE, related_name='children'))\n\n\n"
                        "def copy_of(name):\n    return type(name, (models.Model,), {'__module__': __name__, 'order': models.ForeignKey(Order, on_delete=models.CASCADE, related_name='copies')})\n\n\n"
                        "def build():\n    class Inner(models.Model):\n        order = models.ForeignKey(Order, on_delete=models.CASCADE)\n    return Inner\n",
        "shop/pages.py": "from shop.models import Order\n\n\ndef page():\n    Order.objects.filter(parent__pk__in=[1], children__pk__in=[1])\n"
                         "    return Order.objects.filter(copies__pk__in=[1], inner__pk__in=[1])\n"}),
    Form("UNKNOWN_MEMBER/query-name", "naming: the function has another name after the import", FLAGGED, {
        "shop/sorting.py": "def sort_rows(rows, name):\n    return rows.order_by(name)\n",
        "shop/pages.py": "from shop.models import Order\nfrom shop.sorting import sort_rows as ordered\n\n\ndef page():\n    return ordered(Order.objects.all(), 'no_such')  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "arguments: a call stands before the names", FLAGGED, {
        "shop/sorting.py": "def only_some(rows, names):\n    return rows.filter(title=str('a'), **names)\n",
        "shop/pages.py": "from shop.models import Order\nfrom shop.sorting import only_some\n\n\ndef page():\n    return only_some(Order.objects.all(), {'no_such': 1})  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "naming: the order column of order_with_respect_to", FLAGGED, {
        "shop/steps.py": "from django.db import models\n\nfrom shop.models import Order\n\n\nclass Step(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE)\n\n"
                         "    class Meta:\n        order_with_respect_to = 'order'\n",
        "shop/pages.py": "from shop.models import Order\nfrom shop.steps import Step\n\n\ndef page():\n    Step.objects.filter(_order__in=[1])\n"
                         "    return Order.objects.filter(_order__in=[1])  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: an application of which only the migrations are left", NOT_FLAGGED, {
        "shop/models.py": MODELS, "audit/__init__.py": "", "audit/migrations/__init__.py": "", "audit/migrations/0001_initial.py": AUDIT_MIGRATION,
        "shop/views.py": "from shop.models import Order\n\n\ndef page(request):\n    Order.objects.filter(revisions__isnull=True)  # <-\n    return Order.objects.filter(orderremark__isnull=True)  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a name that these migrations do not give either", FLAGGED, {
        "shop/models.py": MODELS, "audit/__init__.py": "", "audit/migrations/__init__.py": "", "audit/migrations/0001_initial.py": AUDIT_MIGRATION,
        "shop/views.py": "from shop.models import Order\n\n\ndef page(request):\n    return Order.objects.filter(titel__isnull=True)  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: other words of these migrations are no relations", FLAGGED, {
        "shop/models.py": MODELS, "audit/__init__.py": "", "audit/migrations/__init__.py": "", "audit/migrations/0001_initial.py": AUDIT_MIGRATION,
        "shop/views.py": "from shop.models import Order\n\n\ndef page(request):\n    return Order.objects.filter(operations__isnull=True)  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a later migration deletes the model with the relation", FLAGGED, {
        "shop/models.py": MODELS, "audit/__init__.py": "", "audit/migrations/__init__.py": "", "audit/migrations/0001_initial.py": AUDIT_MIGRATION,
        "audit/migrations/0002_drop.py": "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = [migrations.DeleteModel('OrderRevision')]\n",
        "shop/views.py": "from shop.models import Order\n\n\ndef page(request):\n    return Order.objects.filter(revisions__isnull=True)  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a later migration renames the model with the relation", NOT_FLAGGED, {
        "shop/models.py": MODELS, "audit/__init__.py": "", "audit/migrations/__init__.py": "", "audit/migrations/0001_initial.py": AUDIT_MIGRATION,
        "audit/migrations/0002_rename.py": "from django.db import migrations\n\n\nclass Migration(migrations.Migration):\n    operations = [migrations.RenameModel('OrderRemark', 'OrderComment')]\n",
        "shop/views.py": "from shop.models import Order\n\n\ndef page(request):\n    return Order.objects.filter(ordercomment__isnull=True)  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: migrations of an application that has its models", FLAGGED, {
        "shop/models.py": MODELS, "audit/__init__.py": "", "audit/models.py": "from django.db import models\n\n\nclass Note(models.Model):\n    text = models.TextField()\n",
        "audit/migrations/__init__.py": "", "audit/migrations/0001_initial.py": AUDIT_MIGRATION,
        "shop/views.py": "from shop.models import Order\n\n\ndef page(request):\n    return Order.objects.filter(revisions__isnull=True)  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a file of Python 2 with a computed name of a class", FLAGGED, {
        "shop/talks.py": "from django.db import models\n\n\nclass Thread(models.Model):\n    order = models.ForeignKey('shop.Order', related_name='%(class)s_items', help_text=ur'')\n",
        "shop/pages.py": "from shop.models import Order\n\n\ndef page():\n    Order.objects.filter(thread_items__pk__in=[1])\n    return Order.objects.filter(titl__in=[1])  # <-\n"}),
    Form("UNKNOWN_MEMBER/query-name", "receiver: a class with a base outside that is no model", FLAGGED, {
        "shop/kinds.py": "import enum\n\nfrom pydantic import BaseModel\n\n\nclass Titles(enum.Enum):\n    ONE = 1\n\n\nclass Note(BaseModel):\n    pass\n",
        "shop/pages.py": "from shop.models import Order\n\n\ndef page():\n    return Order.objects.filter(titles__in=[1])  # <-\n"}),
    Form("UNKNOWN_MEMBER/serializer-field", "binding: extra_kwargs changed after the class", NOT_FLAGGED, {
        "shop/api.py": "from rest_framework import serializers\n\nfrom shop.models import Order\n\n\nclass OrderSerializer(serializers.ModelSerializer):\n    class Meta:\n"
                       "        model = Order\n        fields = ['head']\n        extra_kwargs = {}\n\n\nOrderSerializer.Meta.extra_kwargs['head'] = {'source': 'title'}\n"}),
    Form("UNKNOWN_MEMBER/admin-option", "receiver: a mixin of a library may bring the column", NOT_FLAGGED, {
        "shop/admin.py": "from django.contrib import admin\nfrom tools.admin import HeadMixin\n\nfrom shop.models import Order\n\n\n@admin.register(Order)\n"
                         "class OrderAdmin(HeadMixin, admin.ModelAdmin):\n    list_display = ['head']\n"}),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: self in a method', FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * self.height  # <-\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'naming: a method with a near name', FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def _log_box(self):\n        return 1\n\n    def show(self):\n        self._log_packet(self.size)  # <-\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'wrapping: a function inside the method', FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def show(self):\n        def inner():\n            return self.hight  # <-\n        return inner\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'async: a coroutine', FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    async def show(self):\n        return await self.load()  # <-\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'binding: cls of a classmethod', FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    @classmethod\n    def make(cls):\n        return cls(cls.default_size)  # <-\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'iteration: read in a loop', FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def show(self):\n        return [part for part in self.parts]  # <-\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: a subclass has it', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * self.height\n\n\nclass Tall(Box):\n    height = 9\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: code outside gives it', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * self.height\n\n\nBOX = Box(3)\nBOX.height = 5\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: a base of a library', NOT_FLAGGED, 'import threading\n\n\nclass Box(threading.Thread):\n    def area(self):\n        return self._target_of_box\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: a mixin', NOT_FLAGGED, 'class SizeMixin:\n    def area(self):\n        return self.size * 2\n\n\nprint(SizeMixin)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: __getattr__', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def __getattr__(self, name):\n        return 1\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'arguments: a function handed self by a decorator of a library', NOT_FLAGGED, 'import celery\n\napp = celery.Celery()\n\n\nclass Box:\n    @staticmethod\n    @app.task(bind=True)\n    def run(self):\n        return self.request.id\n\n\nBOX = Box()\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'strings: the class asks for the name', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        if not hasattr(self, "height"):\n            return 0\n        return self.height\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'strings: names given with setattr', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def fill(self, values):\n        for name, value in values.items():\n            setattr(self, name, value)\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'wrapping: AttributeError is expected', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        try:\n            return self.height\n        except AttributeError:\n            return 0\n\n\nBOX = Box(3)\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'binding: slots and a dataclass', NOT_FLAGGED, 'import dataclasses\n\n\n@dataclasses.dataclass\nclass Box:\n    height: int\n\n    def area(self):\n        return self.height\n\n\nclass Flat:\n    __slots__ = ("width",)\n\n    def area(self):\n        return self.width\n\n\nBOX, FLAT = Box(1), Flat()\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'naming: a class nobody uses', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.height\n', 'shop/box.py'),
    Form("UNKNOWN_MEMBER/own-attribute", 'binding: assigned in a function inside a method', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def fill(self):\n        def inner():\n            self.height = 5\n        inner()\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'binding: a new object that is called self', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    @classmethod\n    def make(klass, height):\n        self = klass(3)\n        self.height = height\n        return self\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'arguments: self and locals() are handed on', NOT_FLAGGED, 'def keep(target, values):\n    for name, value in values.items():\n        setattr(target, name, value)\n\n\nclass Box:\n    def __init__(self, height):\n        keep(self, locals())\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'arguments: self is handed to a function that fills it', NOT_FLAGGED, 'def keep(target, **values):\n    for name in values:\n        setattr(target, name, values[name])\n\n\nclass Box:\n    def __init__(self, tall):\n        keep(self, height=tall)\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'strings: names written into __dict__', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def fill(self, names):\n        for name in names:\n            self.__dict__[name] = 1\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'wrapping: a decorator of the constructor', NOT_FLAGGED, 'def keeps(function):\n    def inner(self, *values):\n        function(self, *values)\n    return inner\n\n\nclass Box:\n    @keeps\n    def __init__(self, height):\n        pass\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: put into the bases of another class', NOT_FLAGGED, 'import tkinter\n\n\nclass Box:\n    def area(self):\n        return self.height\n\n\ntkinter.Widget.__bases__ = tkinter.Widget.__bases__ + (Box,)\nBOX = Box()\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'binding: an import in the class body', NOT_FLAGGED, 'class Box:\n    from json import dumps\n\n    def area(self):\n        return self.dumps(1)\n\n\nBOX = Box()\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: a method every class has', NOT_FLAGGED, 'class Box:\n    @classmethod\n    def names(cls):\n        return [item.__name__ for item in cls.mro()]\n\n\nBOX = Box()\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: a base of a library with a stand-in', NOT_FLAGGED, 'try:\n    from drawing import Shape\n    THERE = True\nexcept ImportError:\n    THERE = False\n\nif not THERE:\n    Shape = object\n\n\nclass Box(Shape):\n    def area(self):\n        return self.canvas\n\n\nBOX = Box()\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: a later class built on another name of it', NOT_FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.height\n\n\nOlder = Box\n\n\nclass Box(Older):\n    def fill(self):\n        return 1\n\n    def height(self):\n        return 5\n\n\nBOX = Box(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'arguments: a function outside of classes gives it', NOT_FLAGGED, 'def build(self):\n    self.height = 5\n\n\nclass Box:\n    def __init__(self, size):\n        self.size = size\n        build(self)\n\n    def area(self):\n        return self.height\n\n\nBOX = Box(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: another name nobody builds on', FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.height  # <-\n\n\nOlder = Box\nBOX = Older(3)\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: a function gives it to an object of another class', FLAGGED, 'class Plan:\n    pass\n\n\ndef draw():\n    plan = Plan()\n    plan.height = 5\n    return plan\n\n\nclass Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.height  # <-\n\n\nBOX = Box(3)\ndraw()\n', "shop/box.py"),
    Form("UNKNOWN_MEMBER/own-attribute", 'receiver: passed on under its own name', FLAGGED, 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.height  # <-\n\n\nclass Tall(Box):\n    pass\n\n\nclass Names:\n    Box = Box\n\n\nBOX = Tall(3)\n', "shop/box.py"),
    # an object whose class is known: UNKNOWN_MEMBER/object-attribute, builtin-attribute, call-arguments
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a parameter with an annotation', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\ndef show(box: Box):\n    return box.volume()  # <-\n\n\nshow(Box(3))\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: an object made in the function', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\ndef show(size):\n    box = Box(size)\n    return box.hight  # <-\n\n\nshow(3)\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: the class itself', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "from shop.box import Box\n\n\ndef show(size):\n    return Box.from_text(size)  # <-\n\n\nshow('3')\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: the result of a function with an annotation', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\ndef make(size) -> Box:\n    return Box(size)\n\n\ndef show(size):\n    return make(size).volume  # <-\n\n\nshow(3)\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'async: an awaited function', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\nasync def make(size) -> Box:\n    return Box(size)\n\n\nasync def show(size):\n    box = await make(size)\n    return box.volume  # <-\n\n\nprint(show(3))\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a row of a model', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pages.py": 'from shop.models import Order\n\n\ndef show(pk):\n    order = Order.objects.get(pk=pk)\n    return order.amount  # <-\n\n\nshow(3)\n'}),
    Form("UNKNOWN_MEMBER/method-attribute", 'receiver: self with a base of a library', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pages.py": 'from django.views import View\n\n\nclass Page(View):\n    def get(self, request):\n        return self.check_rate(request)  # <-\n\n\nPAGE = Page.as_view()\n', "shop/urls.py": "from django.urls import path\n\nfrom shop.pages import PAGE\n\nurlpatterns = [path('box/', PAGE)]\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a member of an enumeration', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "import enum\n\n\nclass State(enum.Enum):\n    NEW = 'new'\n\n\ndef show():\n    return State.OLD  # <-\n\n\nshow()\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a subclass has it', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\nclass Tall(Box):\n    height = 9\n\n\ndef show(box: Box):\n    return box.height\n\n\nshow(Box(3))\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: code outside gives it', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\ndef show(box: Box):\n    box.height = 5\n    return box.height\n\n\nshow(Box(3))\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'binding: the author asks with hasattr', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "from shop.box import Box\n\n\ndef show(box: Box):\n    if hasattr(box, 'height'):\n        return box.height\n    return 0\n\n\nshow(Box(3))\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'binding: the author asks with getattr', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "from shop.box import Box\n\n\ndef show(box: Box):\n    if getattr(box, 'height', None) is None:\n        return 0\n    return box.height\n\n\nshow(Box(3))\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'wrapping: AttributeError is expected', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\ndef show(box: Box):\n    try:\n        return box.height\n    except AttributeError:\n        return 0\n\n\nshow(Box(3))\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'binding: a branch on the class', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\ndef show(box: Box):\n    if isinstance(box, dict):\n        return box.items()\n    return box.size\n\n\nshow(Box(3))\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'comments: the type checker was told', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\ndef show(box: Box):\n    return box.height  # type: ignore[attr-defined]\n\n\nshow(Box(3))\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a base that is not known', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from drawing import Shape\n\n\nclass Card(Shape):\n    pass\n\n\ndef show(card: Card):\n    return card.canvas\n\n\nshow(Card())\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: the class stands in for another one', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'try:\n    from drawing import Shape\nexcept ImportError:\n    class Shape:\n        pass\n\n\ndef show(shape: Shape):\n    return shape.canvas\n\n\nshow(Shape())\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: the class is written twice', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "class Body:\n    text = ''\n\n\ndef show(body: Body):\n    return body.text\n\n\nshow(Body())\n\n\nclass Body:\n    parts = ()\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'arguments: the default is of another class', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "from shop.box import Box\n\n\nclass Settings:\n    address = ''\n\n\ndef show(settings: Box = Settings()):\n    return settings.address\n\n\nshow()\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'naming: a private name Python writes', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'class Box:\n    def __init__(self):\n        self.__key = 1\n\n    def show(self):\n        return self.__key\n\n\ndef show(box: Box):\n    return box._Box__key\n\n\nshow(Box())\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a name annotate() gives by itself', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pages.py": "from django.db.models import Sum\n\nfrom shop.models import Order\n\n\ndef show():\n    for order in Order.objects.annotate(Sum('lines__count')):\n        print(order.lines__count__sum)\n\n\nshow()\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a relation another model brings', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pages.py": 'from shop.models import Order\n\n\ndef show(pk):\n    return Order.objects.get(pk=pk).lines.all()\n\n\nshow(3)\n'}),
    Form("UNKNOWN_MEMBER/object-attribute", 'returned: the annotation says another class than the function gives', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": 'from shop.box import Box\n\n\nclass Card:\n    height = 1\n\n\ndef make() -> Box:\n    return Card()\n\n\ndef show():\n    return make().height\n\n\nshow()\n'}),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a list from split()', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "def show(text: str):\n    words = text.split(' ')\n    return words.lower()  # <-\n\n\nshow('a b')\n"}),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a dict read like an object', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "def person(key) -> dict:\n    return {'name': key}\n\n\ndef show(key):\n    user = person(key)\n    return user.name  # <-\n\n\nshow('a')\n"}),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a text read like a member of choices', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pages.py": 'from shop.models import Order\n\n\ndef show(pk):\n    order = Order.objects.get(pk=pk)\n    return order.title.value  # <-\n\n\nshow(3)\n'}),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a member of choices was just written', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/states.py": "import enum\n\n\nclass State(enum.Enum):\n    NEW = 'new'\n", "shop/pages.py": 'from shop.models import Order\nfrom shop.states import State\n\n\ndef show(pk):\n    order = Order.objects.get(pk=pk)\n    order.title = State.NEW\n    return order.title.value\n\n\nshow(3)\n'}),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'iteration: the answer is a list, the annotation says a dict', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "import json\n\n\ndef load(text) -> dict:\n    return json.loads(text)\n\n\ndef show(text):\n    for row in load(text):\n        print(row.get('name'))\n\n\nshow('[]')\n"}),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a lazy relation', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "from sqlalchemy.orm import relationship\n\n\nclass Ticket:\n    lines: list = relationship('Line', lazy='dynamic')\n\n    def rows(self):\n        return self.lines.all()\n\n\nprint(Ticket().rows())\n"}),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'returned: the annotation says another type than the function gives', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def area(self):\n        return self.size * 2\n\n\n', "shop/pack.py": "def read() -> bool:\n    return 'text'.strip()\n\n\ndef show():\n    return read().upper()\n\n\nshow()\n"}),
    Form("UNKNOWN_MEMBER/call-arguments", 'arguments: a needed one is missing', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": "from shop.box import Box, send\n\n\ndef show(name):\n    return send(name, subject='x')  # <-\n\n\nshow(1)\n"}),
    Form("UNKNOWN_MEMBER/call-arguments", 'arguments: a name the function does not have', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": "from shop.box import Box, send\n\n\ndef show(name):\n    return send(name, subject='x', html='', cc=name)  # <-\n\n\nshow(1)\n"}),
    Form("UNKNOWN_MEMBER/call-arguments", 'arguments: a name it does not have, the rest in **', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'from shop.box import Box, send\n\n\ndef show(name, **rest):\n    return send(name, cc=name, **rest)  # <-\n\n\nshow(1)\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: the constructor gets too many', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'from shop.box import Box, send\n\n\ndef show(name):\n    return Box(3, name)  # <-\n\n\nshow(1)\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a method of an object', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'from shop.box import Box, send\n\n\ndef show(size):\n    box = Box(size)\n    return box.grow(1, until=5)  # <-\n\n\nshow(1)\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a method called on the class', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'from shop.box import Box, send\n\n\ndef show(size):\n    return Box.grow(Box(size))  # <-\n\n\nshow(1)\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'async: an awaited function', FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'async def load(name, key):\n    return name, key\n\n\nasync def show(name):\n    return await load(name)  # <-\n\n\nprint(show(1))\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'arguments: all of them are there', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": "from shop.box import Box, send\n\n\ndef show(name):\n    return send(name, 'x', html=''), Box(3).grow(1, limit=2), Box.grow(Box(3), 1)\n\n\nshow(1)\n"}),
    Form("UNKNOWN_MEMBER/call-arguments", 'arguments: the call hands on * and **', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'from shop.box import Box, send\n\n\ndef show(*parts, **rest):\n    return send(*parts), send(**rest)\n\n\nshow(1)\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'wrapping: a decorator fills one in', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": "def with_key(function):\n    def inner(name):\n        return function(name, 'key')\n    return inner\n\n\n@with_key\ndef load(name, key):\n    return name, key\n\n\ndef show(name):\n    return load(name)\n\n\nshow(1)\n"}),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a subclass takes the argument', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'from shop.box import Box, send\n\n\nclass Tall(Box):\n    def grow(self, by, *, limit=None, until=None):\n        return by, until\n\n\ndef show(box: Box):\n    return box.grow(1, until=5)\n\n\nshow(Tall(3))\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: cls() of a class with subclasses', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'class Box:\n    @classmethod\n    def make(cls, size):\n        return cls(size=size)\n\n\nclass Tall(Box):\n    def __init__(self, size):\n        self.size = size\n\n\nprint(Tall.make(3))\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'binding: the function is written twice', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": 'try:\n    from fast import load\nexcept ImportError:\n    def load(name):\n        return name\n\n\ndef show(name):\n    return load(name, fast=True)\n\n\nshow(1)\n'}),
    Form("UNKNOWN_MEMBER/call-arguments", 'wrapping: TypeError is expected', NOT_FLAGGED, {"shop/box.py": 'class Box:\n    def __init__(self, size):\n        self.size = size\n\n    def grow(self, by, *, limit=None):\n        return self.size + by\n\n\ndef send(to, subject, html):\n    return to, subject, html\n', "shop/pack.py": "from shop.box import Box, send\n\n\ndef show(name):\n    try:\n        return send(name, 'x', '', cc=name)\n    except TypeError:\n        return send(name, 'x', '')\n\n\nshow(1)\n"}),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a class that makes objects of another one', NOT_FLAGGED, 'class Node:\n    def __new__(cls, kind):\n        return FastNode() if kind else object.__new__(cls)\n\n\nclass FastNode:\n    api = 1\n\n\ndef show(node: Node):\n    return node.api\n\n\nshow(Node(1))\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a formset, its library writes the options', NOT_FLAGGED, 'from django.forms import BaseFormSet\n\n\nclass Rows(BaseFormSet):\n    def add_fields(self, form, index):\n        if self.can_delete:\n            return 1\n        return 0\n\n\nprint(Rows)\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a table read from the database', NOT_FLAGGED, "from sqlalchemy import MetaData, Table\nfrom sqlalchemy.orm import declarative_base\n\nBase = declarative_base()\n\n\nclass Price(Base):\n    __table__ = Table('price', MetaData(), autoload=True)\n\n\ndef show():\n    return Price.amount\n\n\nshow()\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a name out of a tuple', NOT_FLAGGED, "class Box:\n    size = 1\n\n\ndef load() -> tuple[Box, str]:\n    return Box(), 'x'\n\n\ndef show():\n    box, text = load()\n    return box.size, text.upper()\n\n\nshow()\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a namedtuple as a base', NOT_FLAGGED, "from collections import namedtuple\n\n\nclass Point(namedtuple('Point', 'x y')):\n    def total(self):\n        return self.x + self.y\n\n\nprint(Point(1, 2).x)\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: register() of an abstract class', NOT_FLAGGED, 'import abc\n\n\nclass Shape(metaclass=abc.ABCMeta):\n    pass\n\n\n@Shape.register\nclass Box:\n    pass\n\n\nprint(Box)\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'binding: the name is given values of two classes', NOT_FLAGGED, 'class Box:\n    size = 1\n\n\nclass Card:\n    height = 1\n\n\ndef show(tall):\n    item = Box()\n    if tall:\n        item = Card()\n        return item.height\n    return item.size\n\n\nshow(1)\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a parameter hides the module of the same name', FLAGGED, "from rest_framework import status\n\n\ndef show(status: str):\n    return status.HTTP_200_OK  # <-\n\n\nshow('new')\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a text subclass behind an annotation', NOT_FLAGGED, "class Prompt(str):\n    round_at = 0\n\n\ndef show(base: str):\n    return base.round_at\n\n\nshow(Prompt('x'))\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'binding: a value of a dict with values of several types', NOT_FLAGGED, "def show(names):\n    row = {'count': 0, 'names': set()}\n    for name in names:\n        row['names'].add(name)\n    return row\n\n\nshow([])\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a type, not an object', NOT_FLAGGED, 'def show(model: type):\n    return model.objects.all()\n\n\nshow(int)\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a serializer, its library takes many', NOT_FLAGGED, 'from rest_framework import serializers\n\n\nclass EventSerializer(serializers.Serializer):\n    def __init__(self, data=None):\n        super().__init__(data=data)\n\n\ndef show(rows):\n    return EventSerializer(data=rows, many=True).data\n\n\nshow([])\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a variable with the name of a function', NOT_FLAGGED, "def engine(name):\n    return name\n\n\nCLIENTS = {'a': dict}\n\n\ndef show(name):\n    engine = CLIENTS[name]\n    return engine(name=1, smooth=2)\n\n\nshow('a')\nengine('a')\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: the class is replaced by its object', NOT_FLAGGED, 'class Focus:\n    def register(self, widget):\n        return widget\n\n\nFocus = Focus()\n\n\ndef show(widget):\n    return Focus.register(widget)\n\n\nshow(1)\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: an exception of the project', FLAGGED, "class Missing(Exception):\n    def __init__(self, text):\n        self.text = text\n\n\ndef show(name):\n    raise Missing('row', name)  # <-\n\n\nshow(1)\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'binding: the name gets one class in each branch', FLAGGED, 'class Box:\n    size = 1\n\n\nclass Card:\n    height = 1\n\n\ndef show(tall):\n    if tall:\n        item = Card()\n        return item.height\n    item = Box()\n    return item.height  # <-\n\n\nshow(input())\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'binding: another class may come from the last round of the loop', NOT_FLAGGED, "class Box:\n    size = 1\n\n\nclass Card:\n    height = 1\n\n\ndef show(names):\n    item = Box()\n    for name in names:\n        if name:\n            print(item.height)\n        item = Card()\n    return item\n\n\nshow('ab')\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: the name of a loop hides the module', FLAGGED, 'from rest_framework import status\n\n\ndef show(rows: dict[str, int]):\n    for status, count in rows.items():\n        print(status, count)\n    return status.HTTP_200_OK  # <-\n\n\nshow({})\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: the name of a comprehension does not hide the module', NOT_FLAGGED, 'from rest_framework import status\n\n\ndef show(rows: list[str]):\n    print([status for status in rows])\n    return status.HTTP_200_OK\n\n\nshow([])\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a method written without self', NOT_FLAGGED, 'class Booking:\n    def of_user(user):\n        return user.name\n\n\nprint(Booking.of_user(1))\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a dict with __getattr__ = dict.get', NOT_FLAGGED, 'class Options(dict):\n    __getattr__ = dict.get\n\n\ndef show():\n    options = Options(a=1)\n    return options.path\n\n\nshow()\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a metaclass', NOT_FLAGGED, "class Named(type):\n    def __repr__(cls):\n        return cls.title\n\n\nclass Box(metaclass=Named):\n    title = 'box'\n\n\nprint(Box)\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a table of SQLModel takes a dict', NOT_FLAGGED, "from sqlmodel import SQLModel\n\n\nclass Shop(SQLModel, table=True):\n    name: str\n\n\ndef rename(shop: Shop, data: dict):\n    shop.sqlmodel_update(data)\n    return shop\n\n\nrename(Shop(name='a'), {})\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: the subclass gives another class than the annotation says', NOT_FLAGGED, "class Plan:\n    def __init__(self):\n        self.model = self.make()\n\n    def make(self) -> 'Plan':\n        raise NotImplementedError\n\n\nclass Machine:\n    def run(self):\n        return 1\n\n\nclass Ghost(Plan):\n    def make(self) -> 'Plan':\n        return Machine()\n\n\ndef show():\n    plan = Plan()\n    return plan.model.run()\n\n\nshow()\nGhost()\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a protocol', NOT_FLAGGED, "from typing import Protocol\n\n\nclass Events(Protocol):\n    def progress(self, done, total): ...\n\n\nclass Window:\n    title = 'w'\n\n    def progress(self, done):\n        return done\n\n\ndef show(events: Events):\n    return events.title\n\n\nshow(Window())\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a protocol', NOT_FLAGGED, "from typing import Protocol\n\n\nclass Events(Protocol):\n    def progress(self, done, total): ...\n\n\nclass Window:\n    title = 'w'\n\n    def progress(self, done):\n        return done\n\n\ndef show(events: Events):\n    return events.progress(1)\n\n\nshow(Window())\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'receiver: a field of another library than Django', NOT_FLAGGED, "from django.db import models\nfrom shop.texts import WordsField\n\n\nclass Page(models.Model):\n    slug = WordsField(max_length=9)\n\n    def fill(self):\n        self.slug.map(str)\n\n\ndef show():\n    Page.objects.get(pk=1).fill()\n\n\nshow()\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: a function nobody calls', NOT_FLAGGED, 'class Box:\n    size = 1\n\n\ndef show(box: Box):\n    return box.height\n\n\nprint(Box())\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: only a function nobody calls asks for it', NOT_FLAGGED, 'class Box:\n    size = 1\n\n\ndef show(box: Box):\n    return box.height\n\n\ndef show_all(boxes):\n    return [show(box) for box in boxes]\n\n\nprint(Box())\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: a function calls it that runs', FLAGGED, 'class Box:\n    size = 1\n\n\ndef show(box: Box):\n    return box.height  # <-\n\n\ndef show_all(boxes):\n    return [show(box) for box in boxes]\n\n\nshow_all([Box()])\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: a method nobody calls', NOT_FLAGGED, "class Tag:\n    text = 'x'\n\n\nclass Box:\n    def label(self, tag: Tag):\n        return tag.height\n\n    def area(self):\n        return 1\n\n\nprint(Box().area(), Tag())\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'reach: a method of an object of an unknown class', FLAGGED, "class Tag:\n    text = 'x'\n\n\nclass Box:\n    def stick(self, tag: Tag):\n        return tag.height  # <-\n\n\ndef show(boxes):\n    for box in boxes:\n        box.stick(Tag())\n\n\nshow([Box()])\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'reach: a command of manage.py', FLAGGED, 'from django.core.management.base import BaseCommand\n\n\nclass Box:\n    size = 1\n\n\nclass Command(BaseCommand):\n    def handle(self, *args, **options):\n        self.show(Box())\n\n    def show(self, box: Box):\n        print(box.height)  # <-\n', "shop/management/commands/boxes.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: a task of celery', FLAGGED, {"shop/pack.py": 'from celery import shared_task\n\n\nclass Box:\n    size = 1\n\n\n@shared_task\ndef show():\n    return Box().height  # <-\n', "shop/worker.py": "from celery import Celery\n\napp = Celery('shop', include=['shop.pack'])\n"}, "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: a class with a method that is still abstract', NOT_FLAGGED, "from abc import ABC, abstractmethod\n\n\nclass Tag:\n    text = 'x'\n\n\nclass Store(ABC):\n    @abstractmethod\n    def start(self): ...\n\n    @abstractmethod\n    def find(self): ...\n\n\nclass Files(Store):\n    def find(self):\n        return Tag().height\n\n\nprint(Files().find())\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: a try of the author in a module others import', NOT_FLAGGED, {'shop/pack.py': "class Box:\n    size = 1\n\n\nif __name__ == '__main__':\n    print(Box().height)\n", 'shop/use.py': 'from shop.pack import Box\n\nprint(Box())\n'}, "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: a script', FLAGGED, "class Box:\n    size = 1\n\n\nif __name__ == '__main__':\n    print(Box().height)  # <-\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: code left behind', NOT_FLAGGED, 'class Box:\n    size = 1\n\n\nprint(Box().height)\n', "shop/legacy/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: the name stands in __slots__', NOT_FLAGGED, "class Box:\n    __slots__ = ('size', 'height')\n\n    def __init__(self, values):\n        for name, value in zip(self.__slots__, values):\n            object.__setattr__(self, name, value)\n\n\nprint(Box([1, 2]).height)\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a class whose metaclass has the name', NOT_FLAGGED, 'class Meta(type):\n    def table(cls):\n        return cls.__name__\n\n\nclass Box(metaclass=Meta):\n    def show(self):\n        return self.__class__.table()\n\n\nprint(Box().show())\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a parameter of the function around', NOT_FLAGGED, 'class Rules:\n    def keep(kind):\n        def run(text):\n            return kind.Error, text\n        return run\n\n    size = keep(int)\n\n\nprint(Rules().size)\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'returned: the row a form saved, the annotation says the form', NOT_FLAGGED, "from django import forms\n\nfrom shop.models import Order\n\n\nclass OrderForm(forms.ModelForm):\n    class Meta:\n        model = Order\n        fields = '__all__'\n\n    def save(self, commit=True) -> 'OrderForm':\n        order = super().save(commit=commit)\n        return order\n\n\ndef show(data):\n    form = OrderForm(data)\n    order = form.save()\n    return order.pk\n\n\nshow({})\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a config OmegaConf makes after a dataclass', NOT_FLAGGED, 'from dataclasses import dataclass\n\nfrom omegaconf import OmegaConf\n\n\n@dataclass\nclass Prior:\n    size: int = 1\n\n\ndef show(prior: Prior):\n    return list(prior.items())\n\n\nshow(OmegaConf.structured(Prior))\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'comments: the line shows the mistake', NOT_FLAGGED, 'class Box:\n    size = 1\n\n\nprint(Box().height)  # AttributeError\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a function nobody calls', NOT_FLAGGED, "def send(to, text):\n    return to, text\n\n\ndef show():\n    return send('a')\n\n\nprint(send('a', 'b'))\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: an action of a viewset', FLAGGED, {'shop/pages.py': 'from rest_framework import viewsets\nfrom rest_framework.decorators import action\n\n\ndef note(user, text):\n    return user, text\n\n\nclass BoxViewSet(viewsets.ViewSet):\n    @action(detail=False)\n    def sheet(self, request):\n        note(request.user)  # <-\n', 'shop/urls.py': "from rest_framework.routers import DefaultRouter\n\nfrom shop.pages import BoxViewSet\n\nrouter = DefaultRouter()\nrouter.register('boxes', BoxViewSet, basename='box')\nurlpatterns = router.urls\n"}, "shop/pages.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a program for another language', NOT_FLAGGED, "__pragma__('skip')\n\n\ndef log(x, base):\n    return x if base is None else base\n\n\nprint(log(1))\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'receiver: an attribute of the object', FLAGGED, "class Tag:\n    text = 'x'\n\n\nclass Box:\n    def __init__(self):\n        self.tag = Tag()\n\n    def label(self):\n        return self.tag.height  # <-\n\n\nprint(Box().label())\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'reach: a method nobody calls', NOT_FLAGGED, "class Tag:\n    text = 'x'\n\n\nclass Box:\n    def label(self, tag: Tag):\n        return tag.height\n\n    def area(self):\n        return 1\n\n\nprint(Box().area(), Tag())\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'receiver: the subclass has it', NOT_FLAGGED, "class Tag:\n    text = 'x'\n\n\nclass Tall(Tag):\n    height = 1\n\n\nclass Box:\n    def label(self, tag: Tag):\n        return tag.height\n\n\nprint(Box().label(Tall()))\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'binding: setattr() gives the attributes of the class other values', NOT_FLAGGED, "class Proxy:\n    size = 1\n\n\nclass Context:\n    step = Proxy()\n\n\ndef register(key, plugin):\n    setattr(Context, key, plugin)\n\n\ndef show():\n    return Context.step.start()\n\n\nregister('step', print)\nshow()\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/object-attribute", 'reach: a file a test reads', NOT_FLAGGED, 'class Box:\n    size = 1\n\n\nprint(Box().height)\n', "shop/fixtures/pack.py"),
    Form("UNKNOWN_MEMBER/template-file", 'reach: a view without a route, a page has the same word', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p>report</p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'shop/list.html')\n\n\ndef report(request):\n    return render(request, 'shop/report.html')\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}, "shop/views.py"),
    Form("UNKNOWN_MEMBER/template-file", 'reach: a view without a route, an attribute of a row has its name', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p>report</p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'shop/list.html')\n\n\ndef report(request):\n    return render(request, 'shop/report.html')\n", 'shop/rows.py': 'def total(user):\n    return user.report\n', 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}, "shop/views.py"),
    Form("UNKNOWN_MEMBER/template-file", 'reach: a view with a route', FLAGGED, {'shop/templates/shop/list.html': '<p>report</p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'shop/list.html')\n\n\ndef report(request):\n    return render(request, 'shop/report.html')  # <-\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show), path('report/', views.report)]\n"}, "shop/views.py"),
    Form("UNKNOWN_MEMBER/template-file", 'reach: another view calls it', FLAGGED, {'shop/templates/shop/list.html': '<p>report</p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    if request.GET:\n        return report(request)\n    return render(request, 'shop/list.html')\n\n\ndef report(request):\n    return render(request, 'shop/report.html')  # <-\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}, "shop/views.py"),
    Form("UNKNOWN_MEMBER/template-file", 'reach: a route takes the view by its own name', FLAGGED, {'shop/templates/shop/list.html': '<p>report</p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'shop/list.html')\n\n\ndef report(request):\n    return render(request, 'shop/report.html')  # <-\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop.views import report, show\n\nurlpatterns = [path('', show), path('report/', report)]\n"}, "shop/views.py"),
    Form("UNKNOWN_MEMBER/template-file", 'reach: a class of a view without a route', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p>report</p>\n', 'shop/views.py': "from django.views.generic import TemplateView\n\n\nclass Page(TemplateView):\n    template_name = 'shop/list.html'\n\n\nclass Report(TemplateView):\n    template_name = 'shop/report.html'\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop.views import Page\n\nurlpatterns = [path('', Page.as_view())]\n"}, "shop/views.py"),
    Form("UNKNOWN_MEMBER/template-file", 'reach: only the class below it has a route', FLAGGED, {'shop/templates/shop/list.html': '<p>report</p>\n', 'shop/views.py': "from django.views.generic import TemplateView\n\n\nclass Page(TemplateView):\n    template_name = 'shop/list.html'\n\n\nclass Report(TemplateView):\n    template_name = 'shop/report.html'  # <-\n\n\nclass Month(Report):\n    pass\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop.views import Month, Page\n\nurlpatterns = [path('', Page.as_view()), path('month/', Month.as_view())]\n"}, "shop/views.py"),
    Form("UNKNOWN_MEMBER/builtin-attribute", 'wrapping: AttributeError is expected', NOT_FLAGGED, "def show():\n    words = 'a b'.split()\n    try:\n        return words.lower()\n    except AttributeError:\n        return ''\n\n\nshow()\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'iteration: the call stands in a comprehension', FLAGGED, "def send(to, text):\n    return to, text\n\n\ndef show(names):\n    return [send(name) for name in names]  # <-\n\n\nshow(['a'])\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/call-arguments", 'signature: a method without self', FLAGGED, 'class Box:\n    def show():\n        return 1\n\n    def page(self):\n        return self.show(3)  # <-\n\n\nBox().page()\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'signature: brackets and comments between the parameters', FLAGGED, "def send(\n    to=(1, 2),   # (whom)\n    *,\n    text: 'dict[str, int]',\n) -> None:\n    return to, text\n\n\nsend((3, 4))  # <-\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'signature: another function of the name takes the call', NOT_FLAGGED, 'class Box:\n    def send(self, to):\n        return to\n\n\nclass Card:\n    def send(self, to, text):\n        return to, text\n\n\nBox().send(1)\nCard().send(1, 2)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'signature: only the other function of the name takes the call', FLAGGED, 'class Box:\n    def send(self, to):\n        return to\n\n\nclass Card:\n    def send(self, to, text):\n        return to, text\n\n\nBox().send(1)\nCard().send(1)  # <-\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'signature: called on the class, self is missing', FLAGGED, 'class Box:\n    def send(self, to):\n        return to\n\n\nBox.send(1)  # <-\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'signature: a second name of the function', FLAGGED, 'def send(to, text):\n    return to, text\n\n\nrun = send\nrun(1)  # <-\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'signature: imported under a second name', FLAGGED, {'shop/tools.py': 'def send(to, text):\n    return to, text\n', 'shop/pack.py': 'from shop.tools import send as run\n\n\nrun(1)  # <-\n'}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a class nobody makes only describes what comes', NOT_FLAGGED, "class Book:\n    def __init__(self):\n        self.name = ''\n\n\ndef show(book: Book):\n    return book.save()\n\n\nshow(open('x'))\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: the same class, somebody makes one', FLAGGED, "class Book:\n    def __init__(self):\n        self.name = ''\n\n\ndef show(book: Book):\n    return book.save()  # <-\n\n\nshow(Book())\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: a descriptor gives another object', NOT_FLAGGED, 'class Later:\n    def __init__(self, make):\n        self.make = make\n\n    def __get__(self, holder, owner=None):\n        return self.make()\n\n\nclass Store:\n    size = 1\n\n\nclass Shop:\n    store = Later(Store)\n\n\ndef show():\n    return Shop().store.size\n\n\nshow()\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'receiver: the same class without __get__', FLAGGED, 'class Later:\n    def __init__(self, make):\n        self.make = make\n\n\nclass Store:\n    size = 1\n\n\nclass Shop:\n    store = Later(Store)\n\n\ndef show():\n    return Shop().store.size  # <-\n\n\nshow()\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'class: the base is made after a class of the project', NOT_FLAGGED, "from sqlalchemy import Column, Integer\nfrom sqlalchemy.orm import declarative_base\n\n\nclass Shared:\n    @classmethod\n    def by_id(cls, number):\n        return cls, number\n\n\nBase = declarative_base(cls=Shared)\n\n\nclass Order(Base):\n    __tablename__ = 'orders'\n    id = Column(Integer, primary_key=True)\n\n\ndef show(number):\n    return Order.by_id(number)\n\n\nshow(1)\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'class: computed names on the class of an object', NOT_FLAGGED, "class Options:\n    pass\n\n\nOPTIONS = Options()\n\n\ndef add(name, value, root=OPTIONS):\n    setattr(root.__class__, name, value)\n\n\nadd('size', 1)\n\n\ndef show():\n    return OPTIONS.size\n\n\nshow()\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'class: computed names on type() of an object', NOT_FLAGGED, "class Options:\n    pass\n\n\nOPTIONS = Options()\n\n\ndef add(name, value, root=OPTIONS):\n    setattr(type(root), name, value)\n\n\nadd('size', 1)\n\n\ndef show():\n    return OPTIONS.size\n\n\nshow()\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'class: computed names on the class of another object', FLAGGED, "class Options:\n    pass\n\n\nOPTIONS = Options()\n\n\ndef add(name, value, root=ValueError()):\n    setattr(root.__class__, name, value)\n\n\nadd('size', 1)\n\n\ndef show():\n    return OPTIONS.size  # <-\n\n\nshow()\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: the only call of the function is refused itself', FLAGGED, 'def send(to, text):\n    return to, text\n\n\ndef warn(**context):\n    return send(context)\n\n\ndef page(name):\n    return warn(name)  # <-\n\n\npage(1)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a main block of a module that takes names from its own folder', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/tools.py': 'def pack(name):\n    return name\n', 'shop/pack.py': "from .tools import pack\n\n\ndef send(to, text):\n    return to, text\n\n\nif __name__ == '__main__':\n    send(pack(1))\n"}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a main block of a module that takes names from its own folder, a text runs it', FLAGGED, {'shop/__init__.py': '', 'README.md': 'Run `python -m shop.pack`.\n', 'shop/tools.py': 'def pack(name):\n    return name\n', 'shop/pack.py': "from .tools import pack\n\n\ndef send(to, text):\n    return to, text\n\n\nif __name__ == '__main__':\n    send(pack(1))  # <-\n"}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: the module takes a module only Python 2 has', NOT_FLAGGED, 'import cPickle\n\n\ndef send(to, text):\n    return to, text\n\n\nsend(cPickle.dumps(1))\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a module of the project has the name of one of Python 2', FLAGGED, {'commands.py': 'def pack(name):\n    return name\n', 'shop/pack.py': 'import commands\n\n\ndef send(to, text):\n    return to, text\n\n\nsend(commands.pack(1))  # <-\n'}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a class names an imported class of its own name', NOT_FLAGGED, {'shop/forms.py': 'class Pack:\n    @classmethod\n    def post(cls, body):\n        return body\n', 'shop/pack.py': 'from shop.forms import Pack\n\n\nclass View:\n    pass\n\n\nclass Pack(View):\n    pack_class = Pack\n\n    def post(self, request, body):\n        return self.pack_class.post(request)\n\n\nPack().post(1, 2)\n'}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a condition no caller makes true', NOT_FLAGGED, 'def send(to, text):\n    return to, text\n\n\ndef show(name, encode=False):\n    if encode:\n        return send(name)\n    return name\n\n\nshow(1)\nshow(2, encode=False)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: one caller makes the condition true', FLAGGED, 'def send(to, text):\n    return to, text\n\n\ndef show(name, encode=False):\n    if encode:\n        return send(name)  # <-\n    return name\n\n\nshow(1)\nshow(2, True)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a condition with a value that is not known', FLAGGED, 'def send(to, text):\n    return to, text\n\n\ndef show(name, encode=False):\n    if encode:\n        return send(name)  # <-\n    return name\n\n\nshow(2, encode=input())\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: everybody leaves the function before the line', NOT_FLAGGED, 'def send(to, text):\n    return to, text\n\n\ndef show(name, plain=True):\n    if plain:\n        return name\n    return send(name)\n\n\nshow(1)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: an attribute only a method sets that nobody calls', NOT_FLAGGED, 'def send(to, text):\n    return to, text\n\n\nclass Shelf:\n    def __init__(self):\n        self.kept = None\n\n    def keep(self, box):\n        self.kept = box\n\n    def show(self, name):\n        if self.kept is not None:\n            return send(name)\n        return name\n\n\nShelf().show(1)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: an attribute a method sets that is called', FLAGGED, 'def send(to, text):\n    return to, text\n\n\nclass Shelf:\n    def __init__(self):\n        self.kept = None\n\n    def keep(self, box):\n        self.kept = box\n\n    def show(self, name):\n        if self.kept is not None:\n            return send(name)  # <-\n        return name\n\n\nshelf = Shelf()\nshelf.keep(3)\nshelf.show(1)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: the caller has no caller itself', NOT_FLAGGED, 'def send(to, text):\n    return to, text\n\n\ndef show(name):\n    return send(name)\n\n\ndef page(name):\n    return show(name)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a function of the same name is called in another module', NOT_FLAGGED, {'shop/pack.py': 'def send(to, text):\n    return to, text\n\n\ndef show(name):\n    return send(name)\n', 'shop/other.py': 'def show(name):\n    return name\n\n\nshow(1)\n'}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a parameter has the name of the function', NOT_FLAGGED, 'def send(to, text):\n    return to, text\n\n\ndef compare(name):\n    return send(name)\n\n\ndef show(name, compare):\n    return compare(name)\n\n\nshow(1, str)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: the class is never made', NOT_FLAGGED, 'def send(to, text):\n    return to, text\n\n\nclass Shelf:\n    def show(self, name):\n        return send(name)\n\n    def page(self, name):\n        return self.show(name)\n\n\ndef about(shelf: Shelf):\n    return isinstance(shelf, Shelf)\n\n\nabout(1)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: no object can be made of the class, a method is abstract', NOT_FLAGGED, 'def send(to, text):\n    return to, text\n\n\nfrom abc import ABC, abstractmethod\n\n\nclass Store(ABC):\n    @abstractmethod\n    def open(self): ...\n\n    @abstractmethod\n    def find(self, name): ...\n\n\nclass Memory(Store):\n    def open(self):\n        return self\n\n    def find(self, name):\n        return name\n\n\nclass Remote(Store):\n    def find(self, name):\n        return send(name)\n\n\ndef show(store: Store, name):\n    return store.find(name)\n\n\nshow(Memory(), 1)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: the module takes a name another module does not have', NOT_FLAGGED, {'shop/tools.py': 'def pack(name):\n    return name\n', 'shop/pack.py': "from shop.tools import unpack\n\n\ndef send(to, text):\n    return to, text\n\n\ndef show(name):\n    return send(unpack(name))\n\n\nif __name__ == '__main__':\n    show(1)\n"}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a try of the author in a module others import', NOT_FLAGGED, {'shop/pack.py': "def send(to, text):\n    return to, text\n\n\nif __name__ == '__main__':\n    print(send(1))\n", 'shop/main.py': 'from shop.pack import send\n\nprint(send(1, 2))\n'}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a main() in a module others import', FLAGGED, {'shop/pack.py': "def send(to, text):\n    return to, text\n\n\ndef main():\n    print(send(1))  # <-\n\n\nif __name__ == '__main__':\n    main()\n", 'shop/main.py': 'from shop.pack import send\n\nprint(send(1, 2))\n'}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: of two mistakes on one way the first one stops the program', FLAGGED, "def send(to, text):\n    return to, text\n\n\ndef show(name):\n    first = send(name)  # <-\n    return first, send(name, 'x', 'y')\n\n\nshow(1)\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: the first mistake is caught', FLAGGED, "def send(to, text):\n    return to, text\n\n\ndef show(name):\n    try:\n        first = send(name)  # <-\n    except Exception:\n        first = None\n    return first, send(name, 'x', 'y')  # <-\n\n\nshow(1)\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: the call before this one stops the caller', FLAGGED, "def send(to, text):\n    return to, text\n\n\ndef show(name):\n    return send(name, 'x', 'y')\n\n\ndef page(name):\n    send(name)  # <-\n    return show(name)\n\n\npage(1)\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: handed over as a value', FLAGGED, 'def send(to, text):\n    return to, text\n\n\nfrom threading import Thread\n\n\ndef show():\n    return send(1)  # <-\n\n\nThread(target=show).start()\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a module nobody imports only defines things', NOT_FLAGGED, 'import enum\n\n\nclass Size(enum.Enum):\n    BIG = 1\n\n\nclass Box:\n    def __init__(self, size):\n        self.size = size\n\n\nclass Shelf:\n    first = Box()\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a route of a program', FLAGGED, {'shop/pack.py': "from fastapi import APIRouter\n\nrouter = APIRouter()\n\n\ndef send(to, text):\n    return to, text\n\n\n@router.get('/')\ndef show(name):\n    return send(name)  # <-\n", 'shop/main.py': 'from fastapi import FastAPI\n\nfrom shop.pack import router\n\napp = FastAPI()\napp.include_router(router)\n'}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'reach: a route of a router no program takes', NOT_FLAGGED, {'shop/pack.py': "from fastapi import APIRouter\n\nrouter = APIRouter()\n\n\ndef send(to, text):\n    return to, text\n\n\n@router.get('/')\ndef show(name):\n    return send(name)\n", 'shop/main.py': 'from fastapi import FastAPI\n\napp = FastAPI()\n'}, 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: the constructor kept under another name', NOT_FLAGGED, 'class Box:\n    def __init__(self, size, text):\n        self.size = size, text\n\n\nbefore = Box.__init__\n\n\ndef make(self, size, text):\n    before(self, size, text)\n\n\nBox.__init__ = make\nBox(1, 2)\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a dataclass below a class with a constructor', NOT_FLAGGED, "from dataclasses import dataclass\n\n\nclass Node:\n    def __init__(self):\n        self.left = None\n\n\n@dataclass\nclass Count(Node):\n    column: str\n\n\nprint(Count('id'))\n", 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/call-arguments", 'receiver: a class below names another class to make', NOT_FLAGGED, 'class Table:\n    def __init__(self, rows):\n        self.rows = rows\n\n\nclass Wide(Table):\n    def __init__(self, rows, width):\n        self.rows = rows, width\n\n\nclass Page:\n    table_class = Table\n\n    def show(self):\n        return self.table_class([], 3)\n\n\nclass WidePage(Page):\n    table_class = Wide\n\n\nWidePage().show()\n', 'shop/pack.py'),
    Form("UNKNOWN_MEMBER/object-attribute", 'iteration: the rows of a list', FLAGGED, 'class Box:\n    size = 1\n\n\ndef show(boxes: list[Box]):\n    return [box.height for box in boxes]  # <-\n\n\nshow([Box()])\n', "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'iteration: the rows of a list', FLAGGED, "class Tag:\n    text = 'x'\n\n\nclass Box:\n    def label(self, tags: list[Tag]):\n        return [tag.height for tag in tags]  # <-\n\n\nprint(Box().label([Tag()]))\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'binding: an object made in the method', FLAGGED, "class Tag:\n    text = 'x'\n\n\nclass Box:\n    def label(self):\n        tag = Tag()\n        return tag.height  # <-\n\n\nprint(Box().label())\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'wrapping: AttributeError is expected', NOT_FLAGGED, "class Tag:\n    text = 'x'\n\n\nclass Box:\n    def label(self, tag: Tag):\n        try:\n            return tag.height\n        except AttributeError:\n            return 1\n\n\nprint(Box().label(Tag()))\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/method-attribute", 'async: a method that is awaited', FLAGGED, "import asyncio\n\n\nclass Tag:\n    text = 'x'\n\n\nclass Box:\n    async def label(self, tag: Tag):\n        return tag.height  # <-\n\n\nasyncio.run(Box().label(Tag()))\n", "shop/pack.py"),
    Form("UNKNOWN_MEMBER/template-file", 'async: an async view', FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\nasync def show(request):\n    return render(request, 'shop/confirm.html')  # <-\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}, "shop/views.py"),
    Form("UNKNOWN_MEMBER/template-file", 'call: render()', FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'shop/confirm.html')  # <-\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'arguments: the name by its keyword', FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, template_name='shop/confirm.html')  # <-\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'call: render_to_string()', FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.template.loader import render_to_string\n\n\ndef show(request):\n    return render_to_string('shop/mail.txt', {})  # <-\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'call: a template that is there', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'shop/list.html')\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'place: templates of the whole project', NOT_FLAGGED, {'templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'shop/list.html')\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'place: the page of a library', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'registration/login.html')\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n", 'templates/registration/logout.html': '<p></p>\n'}),
    Form("UNKNOWN_MEMBER/template-file", 'wrapping: the code knows that it may be missing', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.shortcuts import render\nfrom django.template import TemplateDoesNotExist\n\n\ndef show(request):\n    try:\n        return render(request, 'shop/confirm.html')\n    except TemplateDoesNotExist:\n        return render(request, 'shop/list.html')\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'author: git does not know the built page', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.shortcuts import render\n\n\ndef show(request):\n    return render(request, 'shop/built.html')\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n", '.gitignore': 'built.html\n'}),
    Form("UNKNOWN_MEMBER/template-file", 'receiver: render() of another library', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from shop.helpers import sort_rows as render\n\n\ndef show(request):\n    return render(request, 'shop/confirm.html')\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.show)]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'view: template_name', FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.views.generic import TemplateView\n\n\nclass Page(TemplateView):\n    template_name = 'shop/page.html'  # <-\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.Page.as_view())]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'view: every view below names its own', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.views.generic import TemplateView\n\n\nclass Part(TemplateView):\n    template_name = 'shop/page.html'\n\n\nclass Page(Part):\n    template_name = 'shop/list.html'\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.Page.as_view())]\n"}),
    Form("UNKNOWN_MEMBER/template-file", 'strings: the name is put together', NOT_FLAGGED, {'shop/templates/shop/list.html': '<p></p>\n', 'shop/views.py': "from django.views.generic import TemplateView\n\n\nclass Page(TemplateView):\n    template_name = 'shop/page.html'\n\n    def get_template_names(self):\n        return ['shop/list.html']\n", 'shop/urls.py': "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.Page.as_view())]\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'binding: a module that is not there', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.taxes import rate  # <-\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'binding: a name the module does not have', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.prices import rate  # <-\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'binding: the module itself', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nimport shop.taxes  # <-\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'binding: relative, a module', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/orders.py': 'from .taxes import rate  # <-\n\nprint(rate)\n', 'shop/main.py': "from shop import orders\n\n\nif __name__ == '__main__':\n    print(orders)\n"}, 'shop/orders.py'),
    Form("UNKNOWN_MEMBER/project-import", 'binding: relative, a name of the package', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/orders.py': 'from . import taxes  # <-\n\nprint(taxes)\n', 'shop/main.py': "from shop import orders\n\n\nif __name__ == '__main__':\n    print(orders)\n"}, 'shop/orders.py'),
    Form("UNKNOWN_MEMBER/project-import", 'binding: a package that is no package', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.prices.taxes import rate  # <-\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'binding: inside a function that runs', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "def show():\n    from shop.taxes import rate  # <-\n    print(rate)\n\n\nif __name__ == '__main__':\n    show()\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'binding: several names, one of them is there', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.prices import (  # <-\n    rate,\n    total as summed,\n)\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'naming: made by with, walrus, global', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': "import io\n\nwith io.StringIO() as rates:\n    pass\nif (size := len('x')):\n    pass\n\n\ndef load():\n    global rate\n    rate = 1\n", 'shop/main.py': "from shop.prices import total\nfrom shop.names import rate, rates, size\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'naming: out of a star import', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'from shop.prices import *\n', 'shop/main.py': "from shop.names import total\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'naming: a star import of a library', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'from decimal import *\n', 'shop/main.py': "from shop.prices import total\nfrom shop.names import Decimal\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'naming: __getattr__ of the module', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'def __getattr__(name):\n    return name\n', 'shop/main.py': "from shop.prices import total\nfrom shop.names import rate\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'naming: globals()', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': "globals().update({'rate': 1})\n", 'shop/main.py': "from shop.prices import total\nfrom shop.names import rate\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'naming: a module of the package', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop import names\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'naming: another file puts it there', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/setup_names.py': 'from shop import names\n\nnames.rate = 1\n', 'shop/main.py': "from shop.prices import total\nfrom shop.names import rate\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'wrapping: try', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\ntry:\n    from shop.taxes import rate\nexcept ImportError:\n    rate = None\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'wrapping: the second choice', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\ntry:\n    from shop.prices import rate\nexcept ImportError:\n    from shop.taxes import rate\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'wrapping: suppress', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nimport contextlib\n\nwith contextlib.suppress(ImportError):\n    from shop.taxes import rate\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'wrapping: TYPE_CHECKING', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    from shop.taxes import Rate\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'wrapping: a condition', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nimport sys\n\nif sys.version_info < (3, 0):\n    from shop.taxes import rate\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'strings: .gitignore names it', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.taxes import rate\n\nif __name__ == '__main__':\n    print(total([]))\n", '.gitignore': 'taxes.py\n'}),
    Form("UNKNOWN_MEMBER/project-import", 'strings: protobuf', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.taxes_pb2 import Rate\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'strings: a script writes it', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.taxes import rate\n\nif __name__ == '__main__':\n    print(total([]))\n", 'tools/make.py': "open('shop/taxes.py', 'w').write('rate = 1')\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'strings: an extension in C', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.taxes import rate\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/taxes.pyx': 'rate = 1\n'}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'strings: setup.py builds it', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom shop.taxes import rate\n\nif __name__ == '__main__':\n    print(total([]))\n", 'setup.py': "from setuptools import Extension, setup\n\nsetup(name='shop', ext_modules=[Extension('shop.taxes', ['src/rates.c'])])\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'receiver: a folder with the name of an installed package', NOT_FLAGGED, {'requirements.txt': 'supabase==2.0\n', 'supabase/seed.py': 'ROWS = []\n', 'supabase/load.py': 'from supabase.seed import ROWS\n', 'main.py': "from supabase import create_client\n\n\nif __name__ == '__main__':\n    print(create_client('x'))\n"}, 'main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'receiver: a first name nobody knows', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/main.py': "from shop.prices import total\nfrom billing.taxes import rate\n\nif __name__ == '__main__':\n    print(total([]))\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'place: another program of the repository has it', NOT_FLAGGED, {'api/app/__init__.py': '', 'api/app/rates.py': 'rate = 1\n', 'jobs/app/__init__.py': '', 'jobs/app/names.py': 'KINDS = []\n', 'jobs/main.py': "from app.names import KINDS\nfrom app.rates import rate\n\n\nif __name__ == '__main__':\n    print(rate, KINDS)\n"}, 'jobs/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'place: a project inside a folder of its name', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/manage.py': "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n", 'shop/shop/__init__.py': '', 'shop/shop/tasks.py': 'app = 1\n', 'shop/shop/settings.py': 'ROOT_URLCONF = "shop.urls"\n', 'shop/orders/__init__.py': '', 'shop/orders/run.py': "from shop.tasks import app\n\n\nif __name__ == '__main__':\n    print(app)\n"}, 'shop/orders/run.py'),
    Form("UNKNOWN_MEMBER/project-import", 'place: another program has a package of the name, without the module', FLAGGED, {'web/shop/__init__.py': '', 'web/shop/prices.py': 'KINDS = []\n', 'jobs/shop/__init__.py': '', 'web/main.py': "from shop.prices import rate, total  # <-\n\nif __name__ == '__main__':\n    print(rate, total)\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'reach: nobody loads the file', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/old_orders.py': 'from shop.taxes import rate\n\n\ndef show():\n    return rate\n', 'shop/main.py': "from shop.prices import total\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/old_orders.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: only a file nobody loads takes it', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/old_orders.py': 'from shop.taxes import rate\n', 'shop/older.py': 'from shop.old_orders import rate\n', 'shop/main.py': "from shop.prices import total\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/old_orders.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: only a test takes it', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/orders.py': 'from shop.taxes import rate\n', 'tests/test_orders.py': 'from shop.orders import rate\n'}, 'shop/orders.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: whoever takes it expects it to fail', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/orders.py': 'from shop.taxes import rate\n', 'shop/main.py': "from shop.prices import total\n\ntry:\n    from shop.orders import rate\nexcept ImportError:\n    rate = 0\n\n\nif __name__ == '__main__':\n    print(total([]))\n"}, 'shop/orders.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a command of the Dockerfile starts it', FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'shop/orders.py': 'from shop.taxes import rate  # <-\n\nprint(rate)\n', 'Dockerfile': 'FROM python:3.12\nCOPY . .\nCMD ["python", "-m", "shop.orders"]\n'}, 'shop/orders.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: include() of the routes', FLAGGED, {'manage.py': "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'shop.settings')\n", 'shop/__init__.py': '', 'shop/settings.py': "INSTALLED_APPS = ['orders']\nROOT_URLCONF = 'shop.urls'\n", 'shop/urls.py': "from django.urls import include, path\n\nurlpatterns = [path('', include('orders.urls'))]\n", 'orders/__init__.py': '', 'orders/urls.py': "from django.urls import path\n\nfrom orders import views\n\nurlpatterns = [path('', views.show)]\n", 'orders/views.py': 'from django.http import HttpResponse\n\nfrom orders.serializers import OrderSerializer  # <-\n\n\ndef show(request):\n    return HttpResponse(OrderSerializer())\n'}, 'orders/views.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a sample', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'shop/names.py': 'KINDS = []\n', 'examples/try_it.py': "from shop.prices import rate\n\n\nif __name__ == '__main__':\n    print(rate)\n"}, 'examples/try_it.py'),
    Form("UNKNOWN_MEMBER/project-import", 'receiver: the own package as it was released', NOT_FLAGGED, {'core/pyproject.toml': '[project]\nname = "shop-core"\nversion = "2.0"\n', 'core/src/shop/__init__.py': '', 'core/src/shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'web/main.py': "from shop.prices import rate\n\nif __name__ == '__main__':\n    print(rate)\n", 'web/requirements.txt': 'shop-core==1.4\nflask\n'}, 'web/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'receiver: the own package from the folder', FLAGGED, {'core/pyproject.toml': '[project]\nname = "shop-core"\nversion = "2.0"\n', 'core/src/shop/__init__.py': '', 'core/src/shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'web/main.py': "from shop.prices import rate  # <-\n\nif __name__ == '__main__':\n    print(rate)\n", 'web/requirements.txt': '-e ../core\nflask\n'}),
    Form("UNKNOWN_MEMBER/project-import", 'receiver: the own package pinned, asked by itself', FLAGGED, {'core/pyproject.toml': '[project]\nname = "shop-core"\nversion = "2.0"\n', 'core/src/shop/__init__.py': '', 'core/src/shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'web/main.py': "from shop.prices import rate\n\nif __name__ == '__main__':\n    print(rate)\n", 'web/requirements.txt': 'shop-core==1.4\n', 'core/src/shop/main.py': "from shop.prices import rate  # <-\n\nif __name__ == '__main__':\n    print(rate)\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'receiver: the own package with a lowest version', NOT_FLAGGED, {'core/pyproject.toml': '[project]\nname = "shop-core"\nversion = "2.0"\n', 'core/src/shop/__init__.py': '', 'core/src/shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'web/main.py': "from shop.prices import rate\n\nif __name__ == '__main__':\n    print(rate)\n", 'web/run.sh': 'python main.py\n', 'web/pyproject.toml': '[project]\nname = "shop-web"\ndependencies = ["shop-core>=1.4"]\n'}, 'web/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'receiver: the own package of the workspace', FLAGGED, {'core/pyproject.toml': '[project]\nname = "shop-core"\nversion = "2.0"\n', 'core/src/shop/__init__.py': '', 'core/src/shop/prices.py': 'def total(rows):\n    return sum(rows)\n', 'web/main.py': "from shop.prices import rate  # <-\n\nif __name__ == '__main__':\n    print(rate)\n", 'web/run.sh': 'python main.py\n', 'web/pyproject.toml': '[project]\nname = "shop-web"\ndependencies = ["shop-core>=1.4"]\n\n[tool.uv.sources]\nshop-core = { workspace = true }\n'}),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a folder a Dockerfile copies', NOT_FLAGGED, {'tools/python/__init__.py': '', 'tools/python/counts.py': 'def total():\n    return 1\n', 'tools/python/load.py': 'from tools.python import counter\n\nprint(counter)\n', 'Dockerfile': 'FROM python:3.12\nCOPY tools/python/load.py /opt/python tools/python/load.py\n'}, 'tools/python/load.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a folder with the name of a program', NOT_FLAGGED, {'tools/python/__init__.py': '', 'tools/python/counts.py': 'def total():\n    return 1\n', 'tools/python/load.py': 'from tools.python import counter\n\nprint(counter)\n', 'Makefile': 'run:\n\tpython -m python -c 1\n'}, 'tools/python/load.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a word of a list that is spelled like the module', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/names.py': 'KINDS = []\n', 'health.py': 'from shop.names import rate\n\n\ndef serve():\n    return rate\n', 'checks.yml': 'names:\n  - health:ready\n'}, 'health.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: an entry point of the package', FLAGGED, {'shop/__init__.py': '', 'shop/names.py': 'KINDS = []\n', 'health.py': 'from shop.names import rate  # <-\n\n\ndef serve():\n    return rate\n', 'pyproject.toml': '[project]\nname = "shop"\n\n[project.scripts]\nhealth = "health:serve"\n'}),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a link of the documentation', NOT_FLAGGED, {'tools/__init__.py': '', 'tools/names.py': 'KINDS = []\n', 'tools/python/health.py': 'from tools.names import rate\n\nprint(rate)\n', 'README.md': '- [python/health.py](tools/python/health.py)\n'}, 'tools/python/health.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a function only __all__ names', NOT_FLAGGED, {'shop/__init__.py': "def get_prices():\n    from shop.prices import rate\n    return rate\n\n\n__all__ = ['get_prices']\n", 'shop/prices.py': 'KINDS = []\n', 'shop/main.py': "import shop\n\nif __name__ == '__main__':\n    print(shop.__name__)\n"}, 'shop/__init__.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a function of __all__ somebody calls', FLAGGED, {'shop/__init__.py': "def get_prices():\n    from shop.prices import rate  # <-\n    return rate\n\n\n__all__ = ['get_prices']\n", 'shop/prices.py': 'KINDS = []\n', 'shop/main.py': "import shop\n\nif __name__ == '__main__':\n    print(shop.get_prices())\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a task nobody sends', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/names.py': 'KINDS = []\n', 'shop/tasks.py': 'from celery import shared_task\n\n\n@shared_task\ndef count():\n    from shop.names import rate\n    return rate\n', 'shop/main.py': "from shop import tasks\n\nif __name__ == '__main__':\n    print(tasks.__name__)\n"}, 'shop/tasks.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: a task somebody sends', FLAGGED, {'shop/__init__.py': '', 'shop/names.py': 'KINDS = []\n', 'shop/tasks.py': 'from celery import shared_task\n\n\n@shared_task\ndef count():\n    from shop.names import rate  # <-\n    return rate\n', 'shop/main.py': "from shop.tasks import count\n\nif __name__ == '__main__':\n    count.delay()\n"}, 'shop/tasks.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: settings.py of a program without Django that nobody imports', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/names.py': 'KINDS = []\n', 'shop/settings.py': 'from shop.names import rate\n\nRATE = rate\n'}, 'shop/settings.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: the program of a package copied into a folder', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/names.py': 'KINDS = []\n', 'shop/tools/pack/__init__.py': '', 'shop/tools/pack/__main__.py': 'from .names import rate\n\nprint(rate)\n', 'shop/tools/pack/names.py': 'KINDS = []\n'}, 'shop/tools/pack/__main__.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: the program of a package at the top', FLAGGED, {'shop/__init__.py': '', 'shop/names.py': 'KINDS = []\n', 'shop/__main__.py': 'from .names import rate  # <-\n\nprint(rate)\n'}, 'shop/__main__.py'),
    Form("UNKNOWN_MEMBER/project-import", 'reach: the try of its author in a module others import', NOT_FLAGGED, {'shop/__init__.py': '', 'shop/names.py': 'KINDS = []\n', 'shop/solve.py': "from shop.names import rate\n\n\ndef main():\n    return rate\n\n\nif __name__ == '__main__':\n    main()\n", 'shop/orders.py': 'from shop.solve import main\n\nprint(main())\n'}, 'shop/solve.py'),
    Form("UNKNOWN_MEMBER/project-import", 'place: .gitignore names *.so, the project compiles nothing', FLAGGED, {'shop/__init__.py': '', '.gitignore': '*.so\n', 'shop/main.py': "from shop.prices import rate  # <-\n\nif __name__ == '__main__':\n    print(rate)\n"}),
    Form("UNKNOWN_MEMBER/project-import", 'place: .gitignore names *.so, the project has a source in C', NOT_FLAGGED, {'shop/__init__.py': '', '.gitignore': '*.so\n', 'native/rates.c': 'int rate;\n', 'shop/main.py': "from shop.prices import rate\n\nif __name__ == '__main__':\n    print(rate)\n"}),
    # project-import, the other side: the branch takes the name away, the file that imports it is not changed
    Form("UNKNOWN_MEMBER/project-import", 'lost: the function has another name now', FLAGGED, {"__base__": {'shop/__init__.py': '', 'shop/main.py': "from shop.prices import total\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n'}, **{'shop/__init__.py': '', 'shop/main.py': "from shop.prices import total  # <-\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def summed(rows):\n    return sum(rows)\n'}}),
    Form("UNKNOWN_MEMBER/project-import", 'lost: the package gives the name on no more', FLAGGED, {"__base__": {'shop/__init__.py': 'from shop.prices import total\n', 'shop/main.py': "from shop import total\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n'}, **{'shop/__init__.py': '', 'shop/main.py': "from shop import total  # <-\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n'}}),
    Form("UNKNOWN_MEMBER/project-import", 'lost: it has moved and is given on', NOT_FLAGGED, {"__base__": {'shop/__init__.py': '', 'shop/main.py': "from shop.prices import total\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n'}, **{'shop/__init__.py': '', 'shop/main.py': "from shop.prices import total\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'from shop.sums import total\n', 'shop/sums.py': 'def total(rows):\n    return sum(rows)\n'}}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'lost: it is a class now', NOT_FLAGGED, {"__base__": {'shop/__init__.py': '', 'shop/main.py': "from shop.prices import total\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n'}, **{'shop/__init__.py': '', 'shop/main.py': "from shop.prices import total\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'class total:\n    pass\n'}}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'lost: the import expects it', NOT_FLAGGED, {"__base__": {'shop/__init__.py': '', 'shop/main.py': "try:\n    from shop.prices import total\nexcept ImportError:\n    total = sum\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n'}, **{'shop/__init__.py': '', 'shop/main.py': "try:\n    from shop.prices import total\nexcept ImportError:\n    total = sum\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def summed(rows):\n    return sum(rows)\n'}}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'lost: it was not there before the branch', NOT_FLAGGED, {"__base__": {'shop/__init__.py': '', 'shop/main.py': "from shop.prices import total\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def summed(rows):\n    return sum(rows)\n'}, **{'shop/__init__.py': '', 'shop/main.py': "from shop.prices import total\n\nif __name__ == '__main__':\n    print(total([]))\n", 'shop/prices.py': 'def summed(rows):\n    return sum(rows)\n\nKIND = 1\n'}}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/project-import", 'lost: nothing loads the file', NOT_FLAGGED, {"__base__": {'shop/__init__.py': '', 'shop/main.py': 'from shop.prices import total\n\nprint(total([]))\n', 'shop/prices.py': 'def total(rows):\n    return sum(rows)\n'}, **{'shop/__init__.py': '', 'shop/main.py': 'from shop.prices import total\n\nprint(total([]))\n', 'shop/prices.py': 'def summed(rows):\n    return sum(rows)\n'}}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'binding: only in the branch that has left', FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = form.save()\n        return found\n    print(found)  # <-\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}),
    Form("UNKNOWN_MEMBER/local-name", 'binding: only in the other branch', FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = form.save()\n        print(found)\n    else:\n        print(found)  # <-\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}),
    Form("UNKNOWN_MEMBER/local-name", 'binding: only in another branch of elif', FLAGGED, {'shop/main.py': "def show(request, form):\n    if request == 1:\n        found = form.save()\n    elif request == 2:\n        print(found)  # <-\n    else:\n        print(1)\n\n\nif __name__ == '__main__':\n    show(int(input()), None)\n"}),
    Form("UNKNOWN_MEMBER/local-name", 'binding: out of itself', FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = form.save()\n    else:\n        found = found + 1  # <-\n    print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}),
    Form("UNKNOWN_MEMBER/local-name", 'wrapping: in the except of another error', FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        try:\n            form.save()\n        except ValueError:\n            error = 1\n            print(error)\n        print(1)\n    else:\n        print(error)  # <-\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}),
    Form("UNKNOWN_MEMBER/local-name", 'iteration: loop variable of another branch', FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        for row in form:\n            print(row)\n    else:\n        print(row)  # <-\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}),
    Form("UNKNOWN_MEMBER/local-name", 'binding: import in another branch', FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        import json\n        print(json.dumps(1))\n    else:\n        print(json.dumps(2))  # <-\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}),
    Form("UNKNOWN_MEMBER/local-name", 'naming: imported by the module, and in a branch', NOT_FLAGGED, {'shop/main.py': "import json\n\n\ndef show(request, form):\n    if request:\n        import json\n        print(json.dumps(1))\n    else:\n        print(json.dumps(2))\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'binding: on one way of two', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = form.save()\n    print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'iteration: from the round before', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    for row in form:\n        if row:\n            print(found)\n        else:\n            found = row\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'iteration: in the while before', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    while request:\n        if form:\n            found = 1\n            form = None\n            continue\n        print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'wrapping: try, read in finally', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    try:\n        found = form.save()\n        print(found)\n    finally:\n        print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'wrapping: try, read in its handler', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    try:\n        found = form.save()\n    except ValueError:\n        print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'wrapping: the code expects it to be missing', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = 1\n    else:\n        try:\n            print(found)\n        except NameError:\n            print(1)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'binding: given below only', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        print(found)\n    else:\n        found = 1\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'arguments: a parameter', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        form = 1\n    else:\n        print(form)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'naming: global', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    global found\n    if request:\n        found = 1\n    else:\n        print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'naming: nonlocal of a function inside', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    def fill():\n        nonlocal found\n        found = 1\n\n    if request:\n        found = 2\n    else:\n        fill()\n        print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'binding: read by a function inside, later', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = 1\n    else:\n        print(lambda: found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'naming: walrus', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if (found := form) and request:\n        print(1)\n    else:\n        print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'binding: match', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    match request:\n        case [found]:\n            print(found)\n        case found:\n            print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'binding: match, another case may have bound it', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    match request:\n        case [found]:\n            print(found)\n        case _:\n            print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'wrapping: with around', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    with form as found:\n        print(found)\n    print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'binding: annotation only', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = 1\n    else:\n        row: found = 2\n        print(row)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'iteration: a comprehension of its own', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        row = 1\n    else:\n        print([row for row in form])\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'reach: a branch that never runs', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = 1\n    else:\n        return\n        print(found)\n\n\nif __name__ == '__main__':\n    show(None, None)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'reach: a function nobody calls', NOT_FLAGGED, {'shop/main.py': "def show(request, form):\n    if request:\n        found = 1\n        print(found)\n    else:\n        print(found)\n\n\nif __name__ == '__main__':\n    print(1)\n"}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'reach: a file nobody loads', NOT_FLAGGED, {'shop/main.py': 'def show(request, form):\n    if request:\n        found = 1\n        print(found)\n    else:\n        print(found)\n\n\nprint(show)\n'}, 'shop/main.py'),
    Form("UNKNOWN_MEMBER/local-name", 'async: async for of another branch', FLAGGED, {'shop/main.py': "import asyncio\n\n\nasync def show(request, form):\n    if request:\n        async for row in form:\n            print(row)\n    else:\n        print(row)  # <-\n\n\nif __name__ == '__main__':\n    asyncio.run(show(None, None))\n"}),
    Form("UNKNOWN_MEMBER/local-name", 'async: async with before', NOT_FLAGGED, {'shop/main.py': "import asyncio\n\n\nasync def show(request, form):\n    async with form as row:\n        print(1)\n    print(row)\n\n\nif __name__ == '__main__':\n    asyncio.run(show(None, None))\n"}, 'shop/main.py'),
    # lost-in-this-branch: models.py is changed, the file that names the field is not
    Form("UNKNOWN_MEMBER/lost-in-this-branch", "binding: the serializer still lists the field", FLAGGED, {
        "__base__": {"shop/models.py": LOST_MODELS + LOST_FIELD, "shop/api.py": LOST_API}, "shop/models.py": LOST_MODELS, "shop/api.py": LOST_API.replace("'state']", "'state']  # <-")}),
    Form("UNKNOWN_MEMBER/lost-in-this-branch", "receiver: a query of another file", FLAGGED, {
        "__base__": {"shop/models.py": LOST_MODELS + LOST_FIELD, "shop/pages.py": LOST_PAGE}, "shop/models.py": LOST_MODELS, "shop/pages.py": LOST_PAGE.replace("'new'])", "'new'])  # <-")}),
    Form("UNKNOWN_MEMBER/lost-in-this-branch", "binding: the field became a property", NOT_FLAGGED, {
        "__base__": {"shop/models.py": LOST_MODELS + LOST_FIELD, "shop/api.py": LOST_API},
        "shop/models.py": LOST_MODELS + "\n    @property\n    def state(self):\n        return 'new'\n", "shop/api.py": LOST_API}),
    Form("UNKNOWN_MEMBER/lost-in-this-branch", "receiver: the field moved to a base class", NOT_FLAGGED, {
        "__base__": {"shop/models.py": LOST_MODELS + LOST_FIELD, "shop/pages.py": LOST_PAGE},
        "shop/models.py": LOST_MODELS.replace("class Parcel(models.Model):", "class Kept(models.Model):\n    state = models.CharField(max_length=9)\n\n    class Meta:\n        abstract = True\n\n\nclass Parcel(Kept):"),
        "shop/pages.py": LOST_PAGE}),
    Form("UNKNOWN_MEMBER/lost-in-this-branch", "receiver: another model has a field of this name", NOT_FLAGGED, {
        "__base__": {"shop/models.py": LOST_MODELS + LOST_FIELD + LOST_OTHER, "shop/pages.py": LOST_PAGE.replace("Parcel", "Letter")},
        "shop/models.py": LOST_MODELS + LOST_OTHER, "shop/pages.py": LOST_PAGE.replace("Parcel", "Letter")}),
    # dotted-path
    Form("UNKNOWN_MEMBER/dotted-path", "strings: a middleware that is not there", FLAGGED, {
        "shop/middleware.py": "class CountMiddleware:\n    pass\n", "shop/settings.py": "INSTALLED_APPS = ['shop']\nMIDDLEWARE = [\n    'shop.middleware.CounterMiddleware',  # <-\n]\n"}),
    Form("UNKNOWN_MEMBER/dotted-path", "strings: a middleware that is there", NOT_FLAGGED, {
        "shop/middleware.py": "class CountMiddleware:\n    pass\n", "shop/settings.py": "INSTALLED_APPS = ['shop']\nMIDDLEWARE = ['shop.middleware.CountMiddleware']\n"}),
    Form("UNKNOWN_MEMBER/dotted-path", "receiver: a class of a package from outside", NOT_FLAGGED, {
        "shop/settings.py": "INSTALLED_APPS = ['shop', 'django_filters']\nMIDDLEWARE = ['corsheaders.middleware.NoSuchMiddleware']\n"}),
    Form("UNKNOWN_MEMBER/dotted-path", "naming: a task of the schedule was renamed", FLAGGED, {
        "shop/tasks.py": "from celery import shared_task\n\n\n@shared_task\ndef clean_carts():\n    pass\n",
        "shop/settings.py": "INSTALLED_APPS = ['shop']\nCELERY_BEAT_SCHEDULE = {\n    'clean': {\n        'task': 'shop.tasks.clean_old_carts',  # <-\n        'schedule': 60,\n    },\n}\n"}),
    Form("UNKNOWN_MEMBER/dotted-path", "arguments: import_string() of a class that is not there", FLAGGED, {
        "shop/kinds.py": "class Plain:\n    pass\n", "shop/load.py": "from django.utils.module_loading import import_string\n\n\ndef kind():\n    return import_string('shop.kinds.Fancy')()  # <-\n"}),
    Form("UNKNOWN_MEMBER/dotted-path", "wrapping: the module may be missing", NOT_FLAGGED, {
        "shop/load.py": "from django.utils.module_loading import import_string\n\n\ndef extra():\n    try:\n        return import_string('shop.local.Extra')\n    except ImportError:\n        return None\n"}),
    Form("UNKNOWN_MEMBER/dotted-path", "binding: the branch renames the task, the schedule stands in another file", FLAGGED, {
        "__base__": {"shop/tasks.py": TASK, "shop/settings.py": SCHEDULE}, "shop/tasks.py": TASK.replace("clean_carts", "clean_old_carts"),
        "shop/settings.py": SCHEDULE.replace("'shop.tasks.clean_carts',", "'shop.tasks.clean_carts',  # <-")}),
    Form("UNKNOWN_MEMBER/dotted-path", "naming: the task was commented out", FLAGGED, {
        "shop/tasks.py": TASK + "\n\n# @shared_task\n# def clean_old_carts():\n#     pass\n", "shop/settings.py": SCHEDULE.replace("'shop.tasks.clean_carts',", "'shop.tasks.clean_old_carts',  # <-")}),
    Form("UNKNOWN_MEMBER/dotted-path", "naming: a task with a name of its own", NOT_FLAGGED, {
        "shop/tasks.py": "from celery import shared_task\n\n\n@shared_task(name='shop.tasks.clean_old_carts')\ndef clean_carts():\n    pass\n",
        "shop/settings.py": "INSTALLED_APPS = ['shop']\nCELERY_BEAT_SCHEDULE = {'clean': {'task': 'shop.tasks.clean_old_carts', 'schedule': 60}}\n"}),
    Form("UNKNOWN_MEMBER/log-field", "strings: a field nobody sets", FLAGGED, log_config("%(levelname)s %(trace_id)s %(message)s", "  # <-"), "shop/logs.py"),
    Form("UNKNOWN_MEMBER/log-field", "strings: fields every record has", NOT_FLAGGED, log_config("%(levelname)s %(asctime)s %(message)s"), "shop/logs.py"),
    Form("UNKNOWN_MEMBER/log-field", "receiver: a filter of the handler sets it", NOT_FLAGGED, {"shop/logs.py": log_config("%(trace_id)s %(message)s", "", "'filters': ['trace'], "), "shop/trace.py": TRACE_FILTER}, ),
    Form("UNKNOWN_MEMBER/log-field", "receiver: the filter is not attached", FLAGGED, {"shop/logs.py": log_config("%(trace_id)s %(message)s", "  # <-"), "shop/trace.py": TRACE_FILTER}),
    Form("UNKNOWN_MEMBER/log-field", "arguments: extra= gives it", NOT_FLAGGED, {"shop/logs.py": log_config("%(trace_id)s %(message)s"), "shop/pay.py": "import logging\n\n\ndef pay():\n    logging.getLogger().info('paid', extra={'trace_id': 1})\n"}),
    Form("UNKNOWN_MEMBER/log-field", "naming: logging.Formatter()", FLAGGED, "import logging\n\nhandler = logging.StreamHandler()\nhandler.setFormatter(logging.Formatter('%(trace_id)s %(message)s'))  # <-\n", "shop/logs.py"),
    Form("UNKNOWN_MEMBER/log-field", "receiver: a LoggerAdapter gives it", NOT_FLAGGED, {"shop/logs.py": log_config("%(trace_id)s %(message)s"),
         "shop/pay.py": "import logging\n\nlog = logging.LoggerAdapter(logging.getLogger(), {'trace_id': 1})\n"}),
    Form("UNKNOWN_MEMBER/log-field", "receiver: a record factory sets it", NOT_FLAGGED, {"shop/logs.py": log_config("%(trace_id)s %(message)s"),
         "shop/records.py": "import logging\n\nold = logging.getLogRecordFactory()\n\n\ndef make(*args, **kwargs):\n    record = old(*args, **kwargs)\n    record.trace_id = 1\n    return record\n\n\nlogging.setLogRecordFactory(make)\n"}),
    Form("UNKNOWN_MEMBER/log-field", "arguments: defaults= of the formatter", NOT_FLAGGED,
         "import logging\n\nhandler = logging.StreamHandler()\nhandler.setFormatter(logging.Formatter('%(trace_id)s %(message)s', defaults={'trace_id': '-'}))\n", "shop/logs.py"),
    Form("UNKNOWN_MEMBER/log-field", "receiver: the filter of a library may set it", NOT_FLAGGED, {
         "shop/logs.py": log_config("%(trace_id)s %(message)s", "", "'filters': ['trace'], ").replace("shop.trace.TraceFilter", "tracing_tools.TraceFilter")}),
    Form("UNKNOWN_MEMBER/log-field", "receiver: code attaches the filter", NOT_FLAGGED, {"shop/trace.py": TRACE_FILTER,
         "shop/logs.py": "import logging\n\nfrom shop.trace import TraceFilter\n\nhandler = logging.StreamHandler()\nhandler.addFilter(TraceFilter())\nhandler.setFormatter(logging.Formatter('%(trace_id)s %(message)s'))\n"}),
    Form("UNKNOWN_MEMBER/log-field", "receiver: the formatter of a library fills it", NOT_FLAGGED, {
         "shop/logs.py": log_config("%(trace_id)s %(message)s").replace("'plain': {", "'plain': {'()': 'tracing_tools.TraceFormatter', ", 1)}),
]

AXES = {
    "UNKNOWN_MEMBER/lost-in-this-branch": {
        "naming": "n/a: only the name of the field counts",
        "arguments": "n/a: the places are those of the other checks of names",
        "strings": "n/a: every place is a text",
        "wrapping": "n/a: a text of an option has nothing around it",
        "iteration": "n/a: a class attribute stands outside of loops",
        "async": "n/a: the options of a class have no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/dotted-path": {
        "iteration": "n/a: a setting stands outside of loops",
        "async": "n/a: a setting has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/query-name": {
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/view-option": {
        "iteration": "n/a: a class attribute stands outside of loops",
        "async": "n/a: a class attribute has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/admin-option": {
        "iteration": "n/a: a class attribute stands outside of loops",
        "async": "n/a: a class attribute has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/filter-field": {
        "iteration": "n/a: a class attribute stands outside of loops",
        "async": "n/a: a class attribute has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/method-name": {
        "iteration": "n/a: a class attribute stands outside of loops",
        "async": "n/a: a class attribute has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/serializer-field": {
        "iteration": "n/a: a class attribute stands outside of loops",
        "async": "n/a: a class attribute has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/serializer-meta": {
        "iteration": "n/a: a class attribute stands outside of loops",
        "async": "n/a: a class attribute has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/form-option": {
        "iteration": "n/a: a class attribute stands outside of loops",
        "strings": "n/a: a name is a plain text, a computed one is not read",
        "async": "n/a: a class attribute has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/form-key": {
        "async": "n/a: forms have no async form of clean()",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/hook-name": {
        "arguments": "n/a: the method takes only self",
        "iteration": "n/a: a class attribute stands outside of loops",
        "binding": "n/a: a method is not bound to a variable",
        "strings": "n/a: the name is the one of the method, no text",
        "wrapping": "n/a: a decorator does not change the name",
        "async": "n/a: a class attribute has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/key-as-attribute": {
        "async": "n/a: getattr() has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/object-attribute": {
        "strings": "n/a: a name in a text is attribute-text",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/method-attribute": {
        "naming": "n/a: the names are those of object-attribute, one search for both",
        "arguments": "n/a: an attribute takes none",
        "strings": "n/a: a name in a text is attribute-text",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/builtin-attribute": {
        "async": "n/a: what an awaited function gives is not followed yet",
        "naming": "n/a: Python fixes the names of its types",
        "arguments": "n/a: an attribute takes none",
        "strings": "n/a: a name in a text is attribute-text",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/call-arguments": {
        "naming": "n/a: the function is found by its definition",
        "strings": "n/a: a function named by a text is not followed",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/template-file": {
        "naming": "n/a: the name of the template is the whole question",
        "iteration": "n/a: one page an answer",
        "binding": "n/a: only a text written in the call counts",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/project-import": {
        "arguments": "n/a: an import takes none",
        "iteration": "n/a: a module is loaded once",
        "async": "n/a: an import has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/local-name": {
        "receiver": "n/a: a name of the function itself, nothing stands before it",
        "strings": "n/a: a name in a text is not a variable",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/own-attribute": {
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/attribute-text": {
        "async": "n/a: getattr() has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "UNKNOWN_MEMBER/log-field": {
        "iteration": "n/a: a setting stands outside of loops",
        "binding": "n/a: the text is read through its name",
        "wrapping": "n/a: nothing wraps a setting",
        "async": "n/a: a setting has no async form",
        "py2": "n/a: the check reads Python 3 code only",
        "js": "n/a: Python only",
    },
}
