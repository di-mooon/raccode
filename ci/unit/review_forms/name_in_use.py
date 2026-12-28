"""Forms of the UNKNOWN_MEMBER and ROUTE_MISMATCH sub-rules about code nobody reaches and rows of another model (data for
ci/unit/test_review_checks__forms.py): the line marked # <- is reported (FLAGGED) or not reported (NOT_FLAGGED)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("shop/views.py",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

URLS = "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [\n    path('', views.home, name='home'),\n    path('one/<int:number>/', views.OrderOne.as_view(), name='one')]\n"
SUPPORT_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n", "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n", "proj/urls.py": URLS,
    "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.CharField(max_length=50)\n\n\n"
                      "class Line(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='lines')\n    count = models.IntegerField()\n",
    "shop/views.py": "",
}
HEAD = "import django_filters\nfrom django.shortcuts import render\nfrom rest_framework import generics, serializers\nfrom rest_framework.response import Response\n\n" \
       "from shop.models import Line, Order\n\n\n"
SERIALIZER = "class OrderSerializer(serializers.ModelSerializer):\n    town = serializers.CharField(source='town_name', read_only=True)  # <-\n\n" \
             "    class Meta:\n        model = Order\n        fields = ['town']\n\n\n"
HOME = "def home(request):\n    return render(request, 'shop/shown.html')\n\n\n"
ONE = "class OrderOne(generics.RetrieveAPIView):\n    queryset = Order.objects.all()\n"
FILTERS = "class OrderFilter(django_filters.FilterSet):\n    count = django_filters.NumberFilter(field_name='count')  # <-\n\n    class Meta:\n        model = Order\n        fields = []\n\n\n"
LINK = "<a href=\"{% url 'nowhere' %}\">x</a> {# <- #}\n"
FIELD, FILTER, OPTION, QUERY, NAME = "UNKNOWN_MEMBER/serializer-field", "UNKNOWN_MEMBER/filter-field", "UNKNOWN_MEMBER/view-option", "UNKNOWN_MEMBER/query-name", "ROUTE_MISMATCH/route-name"
ROUTER = "from rest_framework import routers, viewsets\n\nfrom shop.models import Order\n\n\nclass Orders(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n\n\nrouter = routers.DefaultRouter()\n"
WITH_ROUTER = URLS.replace("import path", "import include, path").replace("from shop import views", "from shop import views\nfrom shop.api import router").replace(
    "name='one')]", "name='one'), path('api/', include(router.urls))]")
PAGE_VIEW = "from django.views.generic import DetailView\n\n\nclass OrderOne(DetailView):\n    model = Order\n"
POSTED = "from django.views import View\n\n\nclass OrderOne(View):\n    def post(self, request, number):\n        return Response({})\n"
GET_FORM = "<form method=\"get\" action=\"{% url 'one' number=1 %}\"> {# <- #}\n  INSIDE\n</form>\n"
ARGUMENTS, METHOD = "ROUTE_MISMATCH/route-arguments", "ROUTE_MISMATCH/route-method"
MANAGER = "from django.db import models\n\nfrom shop.models import Order\n\n\nclass Parcels(models.Manager):\n    def heavy_ones(self):\n        return Order.objects.filter(title__town=1)  # <-\n\n\n" \
          "class Parcel(models.Model):\n    title = models.CharField(max_length=9)\n    objects = Parcels()\n"
HOOK, KEY, FORM_OPTION = "UNKNOWN_MEMBER/hook-name", "UNKNOWN_MEMBER/form-key", "UNKNOWN_MEMBER/form-option"
UPDATE = "from django.views.generic import UpdateView\n\n\n"
ACCOUNT_FORM = "from django import forms\n\n\nclass AccountForm(forms.Form):\n    phone_number = forms.CharField()\n\n    def HOOK(self):  # <-\n        raise forms.ValidationError(1)\n\n\nFORMS = [AccountForm]\n"
FORMS = [
    Form(FIELD, "a routed view uses the serializer", FLAGGED, HEAD + SERIALIZER + HOME + ONE + "    serializer_class = OrderSerializer\n"),
    Form(FIELD, "nobody uses the serializer", NOT_FLAGGED, HEAD + SERIALIZER + HOME + ONE),
    Form(FIELD, "only a view without a route uses it", NOT_FLAGGED, HEAD + SERIALIZER + HOME + ONE + "\n\nclass Old(generics.ListAPIView):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n"),
    Form(FILTER, "the view lists rows of Meta.model", FLAGGED, HEAD + FILTERS + HOME + ONE.replace("Retrieve", "List") + "    filterset_class = OrderFilter\n"),
    Form(FILTER, "the view lists rows of another model that has the name", NOT_FLAGGED, HEAD + FILTERS + HOME + ONE.replace("Retrieve", "List").replace("Order.objects", "Line.objects") + "    filterset_class = OrderFilter\n"),
    Form(OPTION, "lookup_field that get_object() reads", FLAGGED, HEAD + HOME + ONE + "    lookup_field = 'number'  # <-\n"),
    Form(OPTION, "lookup_field nobody reads: the method is written by hand", NOT_FLAGGED, HEAD + HOME + "class OrderOne(generics.GenericAPIView):\n    queryset = Order.objects.all()\n    lookup_field = 'number'  # <-\n\n"
         "    def get(self, request, number):\n        return Response({'title': Order.objects.get(pk=number).title})\n"),
    Form(NAME, "a page that is shown", FLAGGED, {"shop/templates/shop/shown.html": LINK, "shop/views.py": HEAD + HOME + ONE}),
    Form(NAME, "a page nobody shows", NOT_FLAGGED, {"shop/templates/shop/left.html": LINK, "shop/views.py": HEAD + HOME + ONE}),
    Form(NAME, "the routes of a router of the project are read", FLAGGED, {
        "shop/views.py": HEAD + HOME + ONE, "shop/templates/shop/shown.html": LINK,
        "shop/api.py": ROUTER + "router.register('orders', Orders)\n",
        "proj/urls.py": WITH_ROUTER}),
    Form(NAME, "a function gets the router and may add the route", NOT_FLAGGED, {
        "shop/views.py": HEAD + HOME + ONE, "shop/templates/shop/shown.html": LINK,
        "shop/api.py": ROUTER.replace("from shop.models", "from outside.more import add_routes\nfrom shop.models") + "add_routes(router)\n",
        "proj/urls.py": WITH_ROUTER}),
    Form(QUERY, "a second copy of the app has the field", NOT_FLAGGED, {
        "one/shop/__init__.py": "", "one/shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.CharField(max_length=50)\n",
        "two/shop/__init__.py": "", "two/shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    town = models.CharField(max_length=50)\n",
        "jobs/reads.py": "from shop.models import Order\n\n\ndef rows():\n    return Order.objects.filter(town=1)  # <-\n"}),
    Form(NAME, "a page a generic view names by its model", FLAGGED, {
        "shop/templates/shop/order_detail.html": LINK, "shop/views.py": HEAD + HOME + PAGE_VIEW,
        "proj/urls.py": URLS}),
    Form(NAME, "a page of a generic view without a route", NOT_FLAGGED, {
        "shop/templates/shop/order_detail.html": LINK, "shop/views.py": HEAD + HOME + ONE + "\n\n" + PAGE_VIEW.replace("OrderOne", "Old")}),
    Form(ARGUMENTS, "to= is an argument of redirect() itself", NOT_FLAGGED, HEAD + "from django.shortcuts import redirect\n\n\ndef home(request):\n    return redirect(to='one', number=1)  # <-\n\n\n" + ONE),
    Form(ARGUMENTS, "redirect() with a wrong keyword", FLAGGED, HEAD + "from django.shortcuts import redirect\n\n\ndef home(request):\n    return redirect(to='one', pk=1)  # <-\n\n\n" + ONE),
    Form(ARGUMENTS, "the prefix of a router has a parameter", NOT_FLAGGED, {
        "shop/api.py": ROUTER + "router.register(r'shops/(?P<shop>\\d+)/orders', Orders)\n", "proj/urls.py": WITH_ROUTER,
        "shop/views.py": HEAD + "from django.urls import reverse\n\n\ndef home(request):\n    return reverse('order-detail', kwargs={'shop': 1, 'pk': 2})  # <-\n\n\n" + ONE}),
    Form(ARGUMENTS, "the prefix of a router has a parameter that is not given", FLAGGED, {
        "shop/api.py": ROUTER + "router.register(r'shops/(?P<shop>\\d+)/orders', Orders)\n", "proj/urls.py": WITH_ROUTER,
        "shop/views.py": HEAD + "from django.urls import reverse\n\n\ndef home(request):\n    return reverse('order-detail', kwargs={'pk': 2})  # <-\n\n\n" + ONE}),
    Form(METHOD, "a form of GET with a button", FLAGGED, {"shop/templates/shop/shown.html": GET_FORM.replace("INSIDE", "<button>Go</button>"), "shop/views.py": HEAD + HOME + POSTED}),
    Form(METHOD, "a form of GET that only a script sends", NOT_FLAGGED, {"shop/templates/shop/shown.html": GET_FORM.replace("INSIDE", "<a href=\"javascript:void(0)\">Go</a>"), "shop/views.py": HEAD + HOME + POSTED}),
    Form(QUERY, "a child of a model of Django under the same name", NOT_FLAGGED, {
        "shop/rights.py": "from django.contrib.auth.models import Group, Permission\n\n\nclass Permission(Permission):\n    pass\n\n\nclass Team(Group):\n    pass\n",
        "jobs/reads.py": "from shop.rights import Permission, Team\n\n\ndef rows():\n    Team.objects.filter(user__pk=1)  # <-\n    return Permission.objects.filter(codename='a', content_type__app_label='b')  # <-\n\n\nROWS = rows()\n"}),
    Form(QUERY, "a method of a manager that is called", FLAGGED, {
        "shop/rows.py": MANAGER, "jobs/reads.py": "from shop.rows import Parcel\n\nROWS = Parcel.objects.heavy_ones()\n"}),
    Form(QUERY, "a method of a manager nobody calls", NOT_FLAGGED, {"shop/rows.py": MANAGER, "jobs/reads.py": "from shop.rows import Parcel\n\nROWS = Parcel.objects.all()\n"}),
    Form(HOOK, "the field is written a little longer, another module has the name too (else it is UNUSED_NEW_CODE/unused-hook)", FLAGGED, {
        "shop/forms.py": ACCOUNT_FORM.replace("HOOK", "clean_phone"), "shop/phones.py": "def clean_phone(text):\n    return text.strip()\n"}),
    Form(HOOK, "no field it could be meant for: only left over", NOT_FLAGGED, ACCOUNT_FORM.replace("HOOK", "clean_colour"), "shop/forms.py"),
    Form(KEY, "clean() of the parent form puts the key in", NOT_FLAGGED, "from django import forms\n\n\nclass Base(forms.Form):\n    title = forms.CharField()\n\n    def clean(self):\n"
         "        cleaned_data = super().clean()\n        cleaned_data['matter'] = 1\n        return cleaned_data\n\n\n"
         "class Child(Base):\n    def clean(self):\n        super().clean()\n        return {**self.cleaned_data, 'a': self.cleaned_data['matter']}  # <-\n", "shop/forms.py"),
    Form(FORM_OPTION, "all fields of a user of Django", NOT_FLAGGED, "from django import forms\nfrom django.contrib.auth.models import AbstractUser\n\n\nclass Person(AbstractUser):\n    pass\n\n\n"
         "class PersonForm(forms.ModelForm):\n    class Meta:\n        model = Person\n        fields = '__all__'\n        help_texts = {\n            'password': 'x',  # <-\n        }\n", "shop/forms.py"),
    Form(FIELD, "a field of another library computes its value", NOT_FLAGGED, HEAD + "from outside.fields import RightsField\n\n\n" + SERIALIZER.replace(
        "serializers.CharField(source='town_name', read_only=True)", "RightsField(read_only=True)") + HOME + ONE + "    serializer_class = OrderSerializer\n"),
    Form(FIELD, "the view puts the value in", NOT_FLAGGED, HEAD + SERIALIZER.replace("source='town_name', ", "") + HOME + ONE.replace("generics.Retrieve", "generics.Retrieve") +
         "    serializer_class = OrderSerializer\n\n    def get(self, request, number):\n        data = OrderSerializer(self.get_object()).data\n        data['town'] = 1\n        return Response(data)\n"),
    Form(QUERY, "one variable holds the conditions of two queries", NOT_FLAGGED, {
        "jobs/reads.py": "from shop.models import Line, Order\n\n\ndef rows(a, b):\n    wanted = {'title__in': a}  # <-\n    found = Order.objects.filter(**wanted)\n    if a:\n"
                         "        wanted = {'order__in': found}\n    elif b:\n        wanted = {'count__in': b}\n    return Line.objects.filter(**wanted)\n"}),
    Form(NAME, "a view of an application whose urls nobody includes", NOT_FLAGGED, {
        "shop/templates/toys/index.html": LINK, "toys/__init__.py": "", "shop/views.py": HEAD + HOME + ONE,
        "toys/views.py": "from django.shortcuts import render\n\n\ndef index(request):\n    return render(request, 'toys/index.html')\n",
        "toys/urls.py": "from django.urls import path\n\nfrom toys import views\n\nurlpatterns = [path('', views.index)]\n"}),
    Form(NAME, "a view of an application whose urls are included", FLAGGED, {
        "shop/templates/toys/index.html": LINK, "toys/__init__.py": "", "shop/views.py": HEAD + HOME + ONE,
        "toys/views.py": "from django.shortcuts import render\n\n\ndef index(request):\n    return render(request, 'toys/index.html')\n",
        "toys/urls.py": "from django.urls import path\n\nfrom toys import views\n\nurlpatterns = [path('', views.index)]\n",
        "proj/urls.py": URLS.replace("import path", "import include, path").replace("name='one')]", "name='one'), path('toys/', include('toys.urls'))]")}),
    Form(ARGUMENTS, "a second route of the name in a list that grows under a condition", NOT_FLAGGED, {
        "shop/views.py": HEAD + "from django.urls import reverse\n\n\ndef home(request):\n    return reverse('one', args=[1, 2])  # <-\n\n\n" + ONE,
        "toys/__init__.py": "", "toys/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('<int:a>/<int:b>/', views.home, name='one')]\n",
        "proj/urls.py": URLS.replace("import path", "import include, path").replace("urlpatterns = [", "more = []\nif DEBUG:\n    more.append(path('toys/', include('toys.urls')))\nurlpatterns = [\n    *more,")
                        .replace("from shop import views", "from proj.settings import DEBUG\nfrom shop import views"), "proj/settings.py": SUPPORT_FILES["proj/settings.py"] + "DEBUG = True\n"}),
    Form(NAME, "a page of an application the settings leave out", NOT_FLAGGED, {
        "toys/templates/toys/index.html": LINK, "toys/__init__.py": "", "shop/views.py": HEAD + HOME + ONE + "\n\ndef more(request):\n    return render(request, 'toys/index.html')\n",
        "toys/models.py": "", "proj/urls.py": URLS.replace("name='one')]", "name='one'), path('more/', views.more)]")}),
    Form(NAME, "the view has its own ending of the page", FLAGGED, {"shop/templates/shop/order_update_form.html": LINK, "shop/views.py": HEAD + UPDATE + HOME +
         "class OrderOne(UpdateView):\n    model = Order  # the rows\n    fields = ['title']\n    template_name_suffix = '_update_form'\n"}),
    Form(NAME, "the view stands on a base of the project", FLAGGED, {"shop/templates/shop/order_list.html": LINK,
         "shop/base.py": "from django.views.generic import ListView\n\n\nclass Rows(ListView):\n    paginate_by = 5\n",
         "shop/views.py": HEAD + "from shop.base import Rows\n\n\n" + HOME + "class OrderOne(Rows):\n    queryset = Order.published.all()\n"}),
    Form(NAME, "a nested router only reads the router", FLAGGED, {"shop/views.py": HEAD + HOME + ONE, "shop/templates/shop/shown.html": LINK,
         "shop/api.py": ROUTER + "from rest_framework_nested.routers import NestedSimpleRouter\nrouter.register('orders', Orders)\nlines = NestedSimpleRouter(router, 'orders', lookup='order')\n",
         "proj/urls.py": WITH_ROUTER}),
    Form(FIELD, "another dict gets a key of that name", FLAGGED, {
        "shop/views.py": HEAD + SERIALIZER.replace("source='town_name', ", "") + HOME + ONE + "    serializer_class = OrderSerializer\n",
        "shop/other.py": "from shop.serializers import OrderSerializer\n\n\ndef export(headers):\n    headers['town'] = len(OrderSerializer.Meta.fields)\n"}),
    *[Form(QUERY, "a method of the protocol: " + method, FLAGGED, HEAD + "from rest_framework.views import APIView\n\n\n" + HOME +
           "class OrderOne(APIView):\n    def %s(self, request, number):\n        return Response(list(Order.objects.filter(title__town=1)))  # <-\n" % method) for method in ("get", "patch", "delete")],
    Form(QUERY, "the code asks first whether the model has it", NOT_FLAGGED, HEAD + HOME + "class OrderOne(generics.ListAPIView):\n    def get_queryset(self):\n        rows = Order.objects.all()\n"
         "        if hasattr(Order, 'town'):\n            rows = rows.filter(town__iexact='x')  # <-\n        return rows\n"),
    Form(QUERY, "hasattr() asks another object", FLAGGED, HEAD + HOME + "class OrderOne(generics.ListAPIView):\n    def get_queryset(self):\n        rows = Order.objects.all()\n"
         "        if hasattr(self.request.user, 'town'):\n            rows = rows.filter(town__iexact='x')  # <-\n        return rows\n"),
    Form(NAME, "a page that a comment behind the code names", NOT_FLAGGED, {"shop/templates/shop/left.html": LINK, "shop/views.py": HEAD + HOME + ONE + "    limit = 5  # shop/left.html\n"}),
    Form(FIELD, "only the description of the API names the serializer", NOT_FLAGGED, HEAD + "from drf_spectacular.utils import extend_schema\n\n\n" + SERIALIZER + HOME +
         "class OrderOne(generics.GenericAPIView):\n    @extend_schema(responses=OrderSerializer)\n    def get(self, request, number):\n        return Response({})\n"),
    Form(HOOK, "a function builds the field", NOT_FLAGGED, HEAD + "def _numbers():\n    return serializers.ListField()\n\n\nclass NumberSerializer(serializers.Serializer):\n    number_text = serializers.CharField()\n    number = _numbers()\n\n"
         "    def validate_number(self, value):  # <-\n        return value\n\n\n" + HOME + ONE + "    serializer_class = NumberSerializer\n"),
    Form(NAME, "a page that only a comment names", NOT_FLAGGED, {"shop/templates/shop/left.html": LINK, "shop/views.py": HEAD + HOME + ONE + "    # see shop/left.html\n"}),
    Form(NAME, "a page whose name is the end of another name", NOT_FLAGGED, {
        "shop/templates/shop/left.html": LINK, "shop/templates/workshop/left.html": "x", "shop/views.py": HEAD + HOME.replace("shop/shown", "workshop/left") + ONE}),
    Form(NAME, "a component nobody includes, no library for components", NOT_FLAGGED, {"shop/templates/components/left.html": LINK, "shop/views.py": HEAD + HOME + ONE}),
    Form(NAME, "a component with a library that finds it by its name", FLAGGED, {
        "shop/templates/components/left.html": LINK, "shop/views.py": HEAD + HOME + ONE, "proj/settings.py": SUPPORT_FILES["proj/settings.py"].replace("['shop']", "['shop', 'django_components']")}),
    Form(NAME, "a page of the admin for a model that is there", FLAGGED, {"shop/templates/admin/shop/order/change_list.html": LINK, "shop/views.py": HEAD + HOME + ONE}),
    Form(NAME, "a page of the admin for a model that is gone", NOT_FLAGGED, {"shop/templates/admin/shop/parcel/change_list.html": LINK, "shop/views.py": HEAD + HOME + ONE}),
    Form(NAME, "a view kept under a name that only a comment uses", NOT_FLAGGED, {
        "shop/views.py": HEAD + HOME + ONE + "\n\nfrom django.urls import reverse\n" + UPDATE + "class Change(UpdateView):\n    model = Order\n\n    def get_success_url(self):\n        return reverse('nowhere')  # <-\n\n\nchange = Change.as_view()\n",
        "proj/urls.py": URLS.replace("urlpatterns", "# path('change/', views.change)\nurlpatterns")}),
    Form(NAME, "a view kept under a name that the urls import as another one", FLAGGED, {
        "shop/views.py": HEAD + HOME + ONE + "\n\nfrom django.urls import reverse\n" + UPDATE + "class Change(UpdateView):\n    model = Order\n\n    def get_success_url(self):\n        return reverse('nowhere')  # <-\n\n\nchange = Change.as_view()\n",
        "proj/urls.py": URLS.replace("urlpatterns = [", "from shop.views import change as edit\n\nurlpatterns = [\n    path('change/', edit),")}),
    Form("ROUTE_MISMATCH/route-arguments", "a route whose name a loop gives", NOT_FLAGGED, {
        "shop/views.py": HEAD + HOME.replace("def home", "def go(request):\n    return redirect('one')  # <-\n\n\ndef home").replace("def go", "from django.shortcuts import redirect\n\n\ndef go", 1) + ONE,
        "proj/urls.py": URLS.replace("]\n", "] + [path(kind + '/', views.go, name=kind) for kind in ('one', 'two')]\n")}),
    Form(QUERY, "a lookup registered for relations", NOT_FLAGGED, {
        "shop/looks.py": "from django.db.models import ForeignKey, Lookup, OneToOneField\n\n\n@OneToOneField.register_lookup\n@ForeignKey.register_lookup\nclass Near(Lookup):\n    lookup_name = 'near'\n",
        "shop/more.py": "from django.db import models\n\nfrom shop.models import Order\n\n\nclass Box(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE)\n",
        "shop/views.py": HEAD.replace("import django_filters", "import django_filters\nfrom shop.more import Box") + "def home(request):\n    return Response(Box.objects.filter(order__near=1))  # <-\n\n\n" + ONE}),
    Form(QUERY, "a lookup registered for texts only", FLAGGED, {
        "shop/looks.py": "from django.db.models import CharField, Lookup\n\n\n@CharField.register_lookup\nclass Near(Lookup):\n    lookup_name = 'near'\n",
        "shop/more.py": "from django.db import models\n\nfrom shop.models import Order\n\n\nclass Box(models.Model):\n    order = models.ForeignKey(Order, on_delete=models.CASCADE)\n",
        "shop/views.py": HEAD.replace("import django_filters", "import django_filters\nfrom shop.more import Box") + "def home(request):\n    return Response(Box.objects.filter(order__near=1))  # <-\n\n\n" + ONE}),
    Form(QUERY, "a constant of a class gives the field its name", NOT_FLAGGED, {
        "tags/__init__.py": "", "tags/models.py": "from django.db import models\n\n\nclass Names:\n    DAY = 'day'\n\n\nclass Tag(models.Model):\n    created = models.DateField(name=Names.DAY)\n",
        "tags/lines.py": "from django.db import models\n\nfrom tags.models import Tag\n\n\nclass Mark(models.Model):\n    tag = models.ForeignKey(Tag, on_delete=models.CASCADE)\n",
        "shop/views.py": HEAD.replace("import django_filters", "import django_filters\nfrom tags.lines import Mark") + "def home(request):\n    return Response(Mark.objects.filter(tag__day=1))  # <-\n\n\n" + ONE}),
    Form(QUERY, "a question that leaves nearly every value", FLAGGED, {
        "shop/views.py": HEAD + "def home(request):\n    wanted = {'title': 'title', 'size': 'size'}  # <-\n    field = wanted.get(request.GET.get('sort'), 'title')\n    rows = Order.objects.all()\n"
                                "    if field != '':\n        rows = rows.order_by(field)\n    return Response(rows)\n\n\n" + ONE}),
    Form(QUERY, "a list decides which of the values gets here", NOT_FLAGGED, {
        "shop/views.py": HEAD + "def home(request):\n    wanted = {'title': 'title', 'size': 'size'}\n    field = wanted.get(request.GET.get('sort'), 'title')  # <-\n    rows = Order.objects.all()\n"
                                "    if field in ['title', '-title']:\n        rows = rows.order_by(field)\n    return Response(rows)\n\n\n" + ONE}),
    Form(NAME, "a module that a folder of the same name hides", NOT_FLAGGED, {
        "shop/pages.py": "from django.urls import reverse\n\n\ndef go(request):\n    return reverse('nowhere')  # <-\n", "shop/pages/__init__.py": "def go(request):\n    return None\n",
        "shop/views.py": HEAD + HOME + ONE, "proj/urls.py": URLS.replace("urlpatterns = [", "from shop.pages import go\n\nurlpatterns = [\n    path('go/', go),")}),
    Form(NAME, "a page of a library with a link of the project", FLAGGED, {"shop/templates/admin/base.html": LINK, "shop/views.py": HEAD + HOME + ONE}),
    Form(NAME, "a page of a library with a link for an application that may be there", NOT_FLAGGED, {
        "shop/templates/admin/base.html": "{% if 'django.contrib.admindocs'|app_is_installed %}\n" + LINK + "{% endif %}\n", "shop/views.py": HEAD + HOME + ONE}),
    Form(QUERY, "the field says its name itself", NOT_FLAGGED, {
        "tags/__init__.py": "", "tags/models.py": "from django.db import models\n\n\nclass Tag(models.Model):\n    created = models.DateField(name='day')\n",
        "jobs/reads.py": "from tags.models import Tag\n\n\ndef rows():\n    return Tag.objects.filter(day=1)  # <-\n"}),
]
