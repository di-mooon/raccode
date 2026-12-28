"""Forms of the ENDPOINT_TESTS sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is the
place of the ENDPOINT_TESTS line with that sub-rule (FLAGGED) or no such line is there (NOT_FLAGGED). files= holds the
models, the routes and a test file (without any test file the list is not printed)."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files base")
Form.__new__.__defaults__ = ("shop/views.py", None, None)

OWNED = {
    "shop/models.py": '''from django.conf import settings
from django.db import models


class Order(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    total = models.IntegerField()
''',
    "shop/tests/test_health.py": "def test_health():\n    assert 1\n",
    # the other code keeps the orders to their owner
    "shop/mine.py": '''from django.http import HttpResponse

from shop.models import Order


def mine(request):
    return HttpResponse(len(Order.objects.filter(owner=request.user)))


def total(request, pk):
    return HttpResponse(Order.objects.get(pk=pk, owner=request.user).total)
''',
}
ORDER_SERIALIZER = '''from rest_framework import serializers

from shop.models import Order


class OrderSerializer(serializers.ModelSerializer):
    owner_name = serializers.CharField(source="owner.username")

    class Meta:
        model = Order
        fields = ("id", "owner_name")
'''
MARK_MODEL = '''

class Mark(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    order = models.ForeignKey(Order, on_delete=models.CASCADE)
'''
FORGET_URLS = 'from django.urls import path\n\nfrom shop.views import forget\n\nurlpatterns = [path("marks/<int:pk>/", forget)]\n'
ORDER_DETAIL_URLS = 'from django.urls import path\n\nfrom shop.views import OrderDetail\n\nurlpatterns = [path("orders/<int:pk>/", OrderDetail.as_view())]\n'
ORDER_CREATE_URLS = 'from django.urls import path\n\nfrom shop.views import OrderCreate\n\nurlpatterns = [path("orders/", OrderCreate.as_view())]\n'
ALONE = {key: OWNED[key] for key in ("shop/models.py", "shop/tests/test_health.py")}   # no other code reads the orders
VIEWSET_HEAD = '''from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet

from shop.models import Order
from shop.serializers import OrderSerializer


'''
IS_OWNER = '''class IsOwner(BasePermission):
    def has_object_permission(self, request, view, obj):
        return obj.owner == request.user


'''
OWNER_VIEWSET = '''class OrderViewSet(ModelViewSet):  # <-
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    permission_classes = [IsOwner]
'''
ROUTED_ALONE = dict(ALONE, **{"shop/serializers.py": ORDER_SERIALIZER, "shop/urls.py": "from rest_framework.routers import DefaultRouter\n\n"
                              "from shop.views import OrderViewSet\n\nrouter = DefaultRouter()\nrouter.register(\"orders\", OrderViewSet)\nurlpatterns = router.urls\n"})


def routed(view_name, files=None):
    """OWNED (or files) with a shop/urls.py whose one route serves views.<view_name>."""
    return dict(files or OWNED, **{"shop/urls.py": "from django.urls import path\n\nfrom shop import views\n\n"
                                   "urlpatterns = [path(\"x/<int:pk>/\", views.{})]\n".format(view_name)})


NO_OWNERS = {
    "shop/models.py": '''from django.db import models


class Report(models.Model):
    title = models.CharField(max_length=99)
''',
    "shop/tests/test_health.py": "def test_health():\n    assert 1\n",
}

FORMS = [
    Form("ENDPOINT_TESTS/no-denial-test", "naming: a view with the argument queryset is no action of the admin site", FLAGGED, '''
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import get_object_or_404

from shop.models import Order


@login_required
def show(request, queryset):  # <-
    return HttpResponse(get_object_or_404(Order, pk=queryset).total)
''', "shop/views.py", routed("show").copy()),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: an APIView that answers the caller's own account", NOT_FLAGGED, '''
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order
from shop.serializers import OrderSerializer, UserSerializer


class MeView(APIView):  # <-
    def get(self, request):
        return Response(UserSerializer(request.user).data)
''', "shop/views.py", routed("MeView.as_view()")),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: the caller's own account through names and a context", NOT_FLAGGED, '''
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order
from shop.serializers import OrderSerializer, UserSerializer


class MeView(APIView):  # <-
    def get(self, request, format=None):
        user = self.request.user
        serializer = UserSerializer(instance=user, context={"request": request})
        return Response(serializer.data)
''', "shop/views.py", routed("MeView.as_view()")),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: rows reached from the caller", NOT_FLAGGED, '''
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order
from shop.serializers import OrderSerializer, UserSerializer


class MyOrdersView(APIView):  # <-
    def get(self, request):
        return Response(OrderSerializer(request.user.order_set.all(), many=True).data)
''', "shop/views.py", routed("MyOrdersView.as_view()")),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: rows of everybody in a serializer, no id of a row", NOT_FLAGGED, '''
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order
from shop.serializers import OrderSerializer, UserSerializer


class OrdersView(APIView):  # <-
    def get(self, request):
        return Response(OrderSerializer(Order.objects.all(), many=True).data)
''', "shop/views.py", routed("OrdersView.as_view()")),
    Form("ENDPOINT_TESTS/no-denial-test", "arguments: a row of the caller chosen by an id of the client", FLAGGED, '''
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order
from shop.serializers import OrderSerializer, UserSerializer


class MyOrderView(APIView):  # <-
    def get(self, request):
        order = request.user.order_set.get(pk=request.query_params["id"])
        return Response(OrderSerializer(order).data)
''', "shop/views.py", routed("MyOrderView.as_view()")),
    Form("ENDPOINT_TESTS/no-denial-test", "arguments: the data of the client goes into the serializer, no id of a row", NOT_FLAGGED, '''
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order
from shop.serializers import OrderSerializer, UserSerializer


class MeView(APIView):
    def patch(self, request):  # <-
        serializer = UserSerializer(request.user, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)
''', "shop/views.py", routed("MeView.as_view()")),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: the name holds the caller first and another row later, no id of a row", NOT_FLAGGED, '''
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order
from shop.serializers import OrderSerializer, UserSerializer


class CardView(APIView):  # <-
    def get(self, request):
        row = request.user
        if request.user.is_staff:
            row = load_newest_order()
        return Response(OrderSerializer(row).data)
''', "shop/views.py", routed("CardView.as_view()")),
    Form("ENDPOINT_TESTS/no-denial-test", "naming: a view function with an object id", FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py", routed("order_detail")),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a DRF RetrieveAPIView of an owned model", FLAGGED, '''
from rest_framework.generics import RetrieveAPIView

from shop.models import Order


class OrderDetailView(RetrieveAPIView):  # <-
    queryset = Order.objects.all()
''', "shop/views.py", routed("OrderDetailView.as_view()")),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a view that no route and no other code names", NOT_FLAGGED, '''
from rest_framework.generics import RetrieveAPIView

from shop.models import Order


class OrderDetailView(RetrieveAPIView):
    queryset = Order.objects.all()
''', "shop/views.py", dict(OWNED, **{"shop/urls.py": "from django.urls import path\n\nfrom shop import mine\n\nurlpatterns = [path(\"mine/\", mine.mine)]\n"})),
    Form("ENDPOINT_TESTS/no-denial-test", "arguments: a member who may only read is refused, he signs in for a passing test too", NOT_FLAGGED, '''
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404

from shop.models import Order


def close_order(request, pk):
    order = get_object_or_404(Order, pk=pk)
    if order.owner != request.user:
        raise PermissionDenied
    return HttpResponse("ok")
''', "shop/views.py", dict(OWNED, **{
        "shop/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path(\"orders/<int:pk>/close_order/\", views.close_order)]\n",
        "shop/tests/test_close.py": "from django.test import TestCase\n\n\nclass CloseTest(TestCase):\n    def setUp(self):\n"
                                    "        self.url = f\"/orders/{self.order.pk}/close_order/\"\n\n"
                                    "    def test_team(self):\n        self.client.login(username=\"bob\")\n        self.assertEqual(self.client.get(self.url).status_code, 200)\n\n"
                                    "    def test_rw(self):\n        self.membership.role = \"r\"\n        self.client.login(username=\"bob\")\n"
                                    "        self.assertEqual(self.client.get(self.url).status_code, 403)\n"})),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: no code asks who the user is (one shared login, rows of nobody)",
         NOT_FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Report


def report_detail(request, report_id):  # <-
    report = get_object_or_404(Report, pk=report_id)
    return render(request, "report.html", {"report": report})
''', "shop/views.py", routed("report_detail", NO_OWNERS)),
    Form("ENDPOINT_TESTS/no-denial-test", "naming: a Slack Bolt listener (@app.action with ack) is no url", NOT_FLAGGED, '''
from shop.bolt import app
from shop.models import Order


@app.action("order_next")
def handle_next_order(ack, body, client, order_id):  # <-
    ack()
    Order.objects.get(pk=order_id)
''', "shop/views.py", OWNED),
    Form("ENDPOINT_TESTS/no-denial-test", "arguments: a signed link checked by TimestampSigner reaches no row by the id",
         NOT_FLAGGED, '''
from django.core.signing import TimestampSigner
from django.shortcuts import render


def change_address_verify(request, signed_payload):  # <-
    payload = TimestampSigner().unsign_object(signed_payload, max_age=900)
    return render(request, "done.html", {"email": payload["e"]})
''', "shop/views.py", routed("change_address_verify")),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: an API root that only builds urls with reverse()", NOT_FLAGGED, '''
from django.urls import reverse
from rest_framework.response import Response
from rest_framework.views import APIView


class APIRootView(APIView):  # <-
    def get(self, request, *args, **kwargs):
        return Response({"orders": reverse("order-list", args=args, kwargs=kwargs)})
''', "shop/views.py", OWNED),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: a test the branch adds calls the endpoint as another user and gets 404",
         NOT_FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id, owner=request.user)
    return render(request, "order.html", {"order": order})
''', "shop/views.py", dict(OWNED, **{"shop/tests/test_order_detail.py": '''def test_other_user_gets_404(client, other_user, order):
    client.force_login(other_user)
    assert client.get("/orders/{}/".format(order.pk)).status_code == 404
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: a views function no route and no other code names is a helper",
         NOT_FLAGGED, '''
from shop.models import Order


def central_open_report(request, task_id):  # <-
    return Order.objects.get(pk=task_id)
''', "shop/views.py", OWNED),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: a function urls.py names is an endpoint", FLAGGED, '''
from shop.models import Order


def order_dump(request, task_id):  # <-
    return Order.objects.get(pk=task_id)
''', "shop/views.py", routed("order_dump")),
    Form("ENDPOINT_TESTS/no-denial-test", "arguments: fmt of a format suffix and flags (force: bool) are no object id",
         NOT_FLAGGED, '''
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from shop.models import Order


class CurrencyViewSet(viewsets.GenericViewSet):
    @action(detail=False, methods=["get"])
    def exchange(self, request, fmt=None, force: bool = False):  # <-
        return Response({"count": Order.objects.filter(owner=request.user).count()})
''', "shop/views.py", OWNED),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a route to a view of Django itself (sitemaps)", NOT_FLAGGED, '''
from django.contrib.sitemaps import views
from django.urls import path

urlpatterns = [
    path("sitemap-<slug:section>.xml", views.sitemap, {"sitemaps": {}}),  # <-
]
''', "shop/urls.py", OWNED),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a route with an id to a view of the project", FLAGGED, '''
from django.urls import path

from shop import api

urlpatterns = [
    path("orders/<int:pk>/", api.order_detail),  # <-
]
''', "shop/urls.py", dict(OWNED, **{"shop/api.py": '''from django.http import HttpResponse

from shop.models import Order


def order_detail(request, pk):
    return HttpResponse(Order.objects.get(pk=pk).total)
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: rows with an owner, no other code keeps them to him", FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py", routed("order_detail", dict(OWNED, **{"shop/mine.py": ""}))),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: rows of a table that leads to no person", NOT_FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.places import Country


def country_detail(request, country_id):
    country = get_object_or_404(Country, pk=country_id)
    return render(request, "country.html", {"country": country})
''', "shop/views.py", routed("country_detail", dict(OWNED, **{
        "shop/places.py": "from django.db import models\n\n\nclass Country(models.Model):\n    title = models.TextField()\n"}))),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: only the endpoint itself refuses a stranger", FLAGGED, '''
from django.http import Http404, HttpResponse

from shop.models import Order


def order_total(request, pk):  # <-
    order = Order.objects.get(pk=pk)
    if order.owner != request.user:
        raise Http404
    return HttpResponse(order.total)
''', files=dict(ALONE, **{"shop/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path(\"orders/<int:pk>/total/\", views.order_total)]\n"})),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: a permission class of the project compares the row with who asks", FLAGGED,
         VIEWSET_HEAD + IS_OWNER + OWNER_VIEWSET, files=ROUTED_ALONE),
    Form("ENDPOINT_TESTS/refusal-not-found", "binding: the permission class of the project looks at no row, the rows have an owner", FLAGGED,
         VIEWSET_HEAD + IS_OWNER.replace("obj.owner == request.user", "request.method == \"GET\"") + OWNER_VIEWSET, files=ROUTED_ALONE),
    Form("ENDPOINT_TESTS/no-denial-test", "wrapping: an action takes the row from get_object() of a view that narrows its rows", FLAGGED, VIEWSET_HEAD + '''class OrderViewSet(ModelViewSet):
    queryset = Order.objects.all()
    serializer_class = OrderSerializer

    def get_queryset(self):
        return Order.objects.filter(owner=self.request.user)

    @action(detail=True)
    def total(self, request, pk=None):  # <-
        return Response(self.get_object().total)
''', files=ROUTED_ALONE),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a list alone takes no id, its rows are narrowed", NOT_FLAGGED, VIEWSET_HEAD.replace("import ModelViewSet", "import GenericViewSet")
         + '''from rest_framework.mixins import ListModelMixin


class OrderViewSet(ListModelMixin, GenericViewSet):
    queryset = Order.objects.all()
    serializer_class = OrderSerializer

    def get_queryset(self):
        return Order.objects.filter(owner=self.request.user)
''', files=ROUTED_ALONE),
    Form("ENDPOINT_TESTS/no-denial-test", "strings: an older test in another folder names the route and gets 404", NOT_FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py", dict(OWNED, **{
        "shop/urls.py": "from django.urls import path\n\nfrom shop import views\n\n"
                        "urlpatterns = [path(\"x/<int:order_id>/\", views.order_detail, name=\"order-page\")]\n",
        "tests/test_access.py": "from django.urls import reverse\n\n\ndef test_stranger(client, other_user, order):\n"
                                "    client.force_login(other_user)\n"
                                "    assert client.get(reverse(\"order-page\", args=[order.pk])).status_code == 404\n"})),
    Form("ENDPOINT_TESTS/no-denial-test", "strings: the route is an f-string and a helper of the test file compares the status", NOT_FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py", dict(OWNED, **{
        "shop/urls.py": "from django.urls import re_path\n\nfrom shop import views\n\nPK = \"[0-9]+\"\n"
                        "urlpatterns = [re_path(rf\"^customer-orders/(?P<order_id>{PK})/$\", views.order_detail)]\n",
        "tests/test_access.py": "def assert_hidden(client, url):\n    assert client.get(url).status_code == 404\n\n\n"
                                "def test_stranger(client, other_user, order):\n    client.force_login(other_user)\n"
                                "    assert_hidden(client, f\"/customer-orders/{order.pk}/\")\n"})),
    Form("ENDPOINT_TESTS/no-denial-test", "strings: the route is an f-string and no test calls it", FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py", dict(OWNED, **{
        "shop/urls.py": "from django.urls import re_path\n\nfrom shop import views\n\nPK = \"[0-9]+\"\n"
                        "urlpatterns = [re_path(rf\"^customer-orders/(?P<order_id>{PK})/$\", views.order_detail)]\n"})),
    Form("ENDPOINT_TESTS/no-denial-test", "strings: a test names a short route with its namespaces and gets 403", NOT_FLAGGED, '''from django.contrib.auth.decorators import login_required
from django.http import HttpResponse

from shop.models import Order


@login_required
def copy_order(request, pk):
    order = Order.objects.get(pk=pk)
    return HttpResponse(order.total)
''', files=dict(OWNED, **{"shop/urls.py": "from django.urls import include, path\n\nfrom shop import views\n\norders = [path(\"<int:pk>/copy\", views.copy_order, name=\"copy\")]\nurlpatterns = [path(\"shop/\", include((orders, \"order\"), namespace=\"order\"))]\n",
         "tests/test_copy.py": '''from django.test import TestCase
from django.urls import reverse


class CopyTest(TestCase):
    def test_copy_of_another_user(self):
        self.client.force_login(self.stranger)
        response = self.client.get(reverse("shop:order:copy", args=[self.order.pk]))
        self.assertEqual(response.status_code, 403)
'''})),
    Form("ENDPOINT_TESTS/refusal-not-found", "strings: a test names the short route of another application", FLAGGED, '''from django.contrib.auth.decorators import login_required
from django.http import HttpResponse

from shop.models import Order


@login_required
def copy_order(request, pk):  # <-
    order = Order.objects.get(pk=pk)
    return HttpResponse(order.total)
''', files=dict(OWNED, **{"shop/urls.py": "from django.urls import include, path\n\nfrom shop import views\n\norders = [path(\"<int:pk>/copy\", views.copy_order, name=\"copy\")]\nurlpatterns = [path(\"shop/\", include((orders, \"order\"), namespace=\"order\"))]\n",
         "tests/test_copy.py": '''from django.test import TestCase
from django.urls import reverse


class CopyTest(TestCase):
    def test_copy_of_another_user(self):
        self.client.force_login(self.stranger)
        response = self.client.get(reverse("blog:post:copy", args=[self.order.pk]))
        self.assertEqual(response.status_code, 403)
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "naming: the name of the test says who is refused, it compares rows and no status", NOT_FLAGGED, '''from django.contrib.auth.decorators import login_required
from django.http import HttpResponse

from shop.models import Order


@login_required
def copy_order(request, pk):
    order = Order.objects.get(pk=pk)
    return HttpResponse(order.total)
''', files=dict(OWNED, **{"shop/urls.py": "from django.urls import include, path\n\nfrom shop import views\n\norders = [path(\"<int:pk>/copy\", views.copy_order, name=\"copy\")]\nurlpatterns = [path(\"shop/\", include((orders, \"order\"), namespace=\"order\"))]\n",
         "tests/test_copy.py": '''from django.test import TestCase
from django.urls import reverse


class CopyTest(TestCase):
    def test_copy_denies_a_non_owner(self):
        self.client.force_login(self.colleague)
        response = self.client.get(reverse("shop:order:copy", args=[self.order.pk]))
        self.assertNotIn("total", response.content.decode())
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "naming: a test of the owner compares rows", FLAGGED, '''from django.contrib.auth.decorators import login_required
from django.http import HttpResponse

from shop.models import Order


@login_required
def copy_order(request, pk):  # <-
    order = Order.objects.get(pk=pk)
    return HttpResponse(order.total)
''', files=dict(OWNED, **{"shop/urls.py": "from django.urls import include, path\n\nfrom shop import views\n\norders = [path(\"<int:pk>/copy\", views.copy_order, name=\"copy\")]\nurlpatterns = [path(\"shop/\", include((orders, \"order\"), namespace=\"order\"))]\n",
         "tests/test_copy.py": '''from django.test import TestCase
from django.urls import reverse


class CopyTest(TestCase):
    def test_copy_gives_the_total(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("shop:order:copy", args=[self.order.pk]))
        self.assertIn("total", response.content.decode())
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "naming: foreign_key in the name of a test is no foreign user", FLAGGED, '''from django.contrib.auth.decorators import login_required
from django.http import HttpResponse

from shop.models import Order


@login_required
def copy_order(request, pk):  # <-
    order = Order.objects.get(pk=pk)
    return HttpResponse(order.total)
''', files=dict(OWNED, **{"shop/urls.py": "from django.urls import include, path\n\nfrom shop import views\n\norders = [path(\"<int:pk>/copy\", views.copy_order, name=\"copy\")]\nurlpatterns = [path(\"shop/\", include((orders, \"order\"), namespace=\"order\"))]\n",
         "tests/test_copy.py": '''from django.test import TestCase
from django.urls import reverse


class CopyTest(TestCase):
    def test_copy_keeps_the_foreign_key(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("shop:order:copy", args=[self.order.pk]))
        self.assertIn("total", response.content.decode())
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "strings: a route for other services of the project", NOT_FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py", dict(OWNED, **{
        "shop/urls.py": "from django.urls import path\n\nfrom shop import views\n\n"
                        "urlpatterns = [path(\"internal/orders/<int:order_id>/\", views.order_detail)]\n"})),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a view that lets everybody in", NOT_FLAGGED, '''
from rest_framework import permissions
from rest_framework.generics import RetrieveAPIView

from shop.models import Order


class OrderDetailView(RetrieveAPIView):  # <-
    queryset = Order.objects.all()
    permission_classes = [permissions.AllowAny]
''', "shop/views.py", OWNED),
    Form("ENDPOINT_TESTS/no-denial-test", "arguments: the client sends only the secret of the row", NOT_FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, access_token=request.GET["token"])
    return render(request, "order.html", {"order": order})
''', "shop/views.py", routed("order_detail")),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a CreateView gives nobody an existing row", NOT_FLAGGED, '''
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import CreateView

from shop.models import Order


class OrderCreate(LoginRequiredMixin, CreateView):
    model = Order
    fields = ["total"]

    def form_valid(self, form):
        form.instance.owner = self.request.user
        return super().form_valid(form)
''', "shop/views.py", dict(OWNED, **{"shop/urls.py": ORDER_CREATE_URLS})),
    Form("ENDPOINT_TESTS/no-denial-test", "arguments: the client names an order, of the marks only his own is found", NOT_FLAGGED, '''
from django.http import HttpResponse

from shop.models import Mark


def forget(request, pk):
    Mark.objects.get(user=request.user, order=pk).delete()
    return HttpResponse()
''', "shop/views.py", dict(OWNED, **{"shop/models.py": OWNED["shop/models.py"] + MARK_MODEL, "shop/urls.py": FORGET_URLS})),
    Form("ENDPOINT_TESTS/no-denial-test", "wrapping: get() hands over to retrieve() of the class", FLAGGED, '''
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from shop.models import Order
from shop.serializers import OrderSerializer


class OrderDetail(generics.RetrieveAPIView):  # <-
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        return self.retrieve(request, *args, **kwargs)
''', "shop/views.py", dict(OWNED, **{"shop/serializers.py": ORDER_SERIALIZER, "shop/urls.py": ORDER_DETAIL_URLS})),
    Form("ENDPOINT_TESTS/no-denial-test", "wrapping: delete() asks a method that finds the row by the queryset", FLAGGED, '''
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from shop.models import Order
from shop.serializers import OrderSerializer


class OrderDetail(generics.DestroyAPIView):
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def delete(self, request, *args, **kwargs):  # <-
        return self.remove(request)

    def remove(self, request):
        self.get_object().delete()
        return None
''', "shop/views.py", dict(OWNED, **{"shop/serializers.py": ORDER_SERIALIZER, "shop/urls.py": ORDER_DETAIL_URLS})),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a mixin of another file finds the row by the queryset", FLAGGED, '''
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from shop.models import Order
from shop.removing import RemoveMixin
from shop.serializers import OrderSerializer


class OrderDetail(RemoveMixin, generics.DestroyAPIView):  # <-
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def delete(self, request, *args, **kwargs):
        return self.remove(request)
''', "shop/views.py", dict(OWNED, **{"shop/serializers.py": ORDER_SERIALIZER, "shop/urls.py": ORDER_DETAIL_URLS, "shop/removing.py": '''from rest_framework.response import Response


class RemoveMixin:
    def remove(self, request):
        self.get_object().delete()
        return Response()
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: the handler of the base class is called by its name", FLAGGED, '''
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from shop.models import Order
from shop.serializers import OrderSerializer


class OrderDetail(generics.RetrieveAPIView):  # <-
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        return generics.RetrieveAPIView.get(self, request, *args, **kwargs)
''', "shop/views.py", dict(OWNED, **{"shop/serializers.py": ORDER_SERIALIZER, "shop/urls.py": ORDER_DETAIL_URLS})),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a view that makes and changes rows", FLAGGED, '''
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views.generic import CreateView, UpdateView

from shop.models import Order


class OrderDetail(LoginRequiredMixin, UpdateView, CreateView):  # <-
    model = Order
    fields = ["total"]
''', "shop/views.py", dict(OWNED, **{"shop/urls.py": ORDER_DETAIL_URLS})),
    Form("ENDPOINT_TESTS/no-denial-test", "arguments: exclude(user=request.user) finds the marks of the others", FLAGGED, '''
from django.http import HttpResponse

from shop.models import Mark


def forget(request, pk):  # <-
    Mark.objects.exclude(user=request.user).get(order=pk).delete()
    return HttpResponse()
''', "shop/views.py", dict(OWNED, **{"shop/models.py": OWNED["shop/models.py"] + MARK_MODEL, "shop/urls.py": FORGET_URLS})),
    Form("ENDPOINT_TESTS/no-denial-test", "strings: no other file takes in the file of the route", NOT_FLAGGED, '''
from django.http import HttpResponse

from shop.models import Order


def show(request, pk):
    return HttpResponse(Order.objects.get(pk=pk, owner=request.user).total)
''', "shop/views.py", dict(OWNED, **{"config/settings.py": 'ROOT_URLCONF = "config.urls"\nINSTALLED_APPS = ["shop"]\n',
                                     "config/urls.py": 'from django.urls import path\n\nfrom shop.mine import mine\n\nurlpatterns = [path("mine/", mine)]\n',
                                     "shop/old_routes_urls.py": 'from django.urls import path\n\nfrom shop.views import show\n\nurlpatterns = [path("orders/<int:pk>/", show)]\n'})),
    Form("ENDPOINT_TESTS/no-denial-test", "naming: the tests.py of startapp holds no test", NOT_FLAGGED, '''
from django.http import HttpResponse

from shop.models import Order


def show(request, pk):
    return HttpResponse(Order.objects.get(pk=pk, owner=request.user).total)
''', "shop/views.py", dict({key: text for key, text in OWNED.items() if "tests" not in key}, **{
        "shop/tests.py": "from django.test import TestCase\n\n# Create your tests here.\n",
        "shop/urls.py": 'from django.urls import path\n\nfrom shop.views import show\n\nurlpatterns = [path("orders/<int:pk>/", show)]\n'})),
    Form("ENDPOINT_TESTS/no-query-count-test", "naming: a new ListAPIView", FLAGGED, '''
from rest_framework.generics import ListAPIView

from shop.models import Order
from shop.serializers import OrderSerializer


class OrderListView(ListAPIView):  # <-
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
''', "shop/views.py", dict(OWNED, **{"shop/serializers.py": '''from rest_framework import serializers

from shop.models import Order


class OrderSerializer(serializers.ModelSerializer):
    owner_name = serializers.CharField(source="owner.username")

    class Meta:
        model = Order
        fields = ("id", "owner_name")
'''})),
    Form("ENDPOINT_TESTS/no-query-count-test", "receiver: the serializer reads only plain columns of the model",
         NOT_FLAGGED, '''
from rest_framework.generics import ListAPIView

from shop.models import Order
from shop.serializers import OrderSerializer


class OrderListView(ListAPIView):  # <-
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
''', "shop/views.py", dict(OWNED, **{"shop/serializers.py": '''from rest_framework import serializers

from shop.models import Order


class OrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ("id", "total")
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "iteration: one suite parametrized over the models expects 403 for each",
         NOT_FLAGGED, '''
from rest_framework.generics import RetrieveAPIView

from shop.models import Order


class OrderDetailView(RetrieveAPIView):
    queryset = Order.objects.all()
''', "shop/views.py", dict(OWNED, **{"shop/tests/test_permissions.py": '''import pytest
from django.urls import reverse


@pytest.mark.parametrize("model", ALL_MODELS)
def test_detail_denied(model, other_client):
    instance = model_factory(model)
    url = reverse(f"{model._meta.model_name}-detail", kwargs={"pk": instance.pk})
    response = other_client.delete(url)
    assert response.status_code == 403
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "binding: the table stands in get_queryset() only", FLAGGED, VIEWSET_HEAD + '''class OrderViewSet(ModelViewSet):
    serializer_class = OrderSerializer

    def get_queryset(self):
        return Order.objects.filter(owner=self.request.user)

    @action(detail=True)
    def receipt(self, request, pk=None):  # <-
        return Response(self.get_object().total)
''', "shop/views.py", dict(ROUTED_ALONE, **{"BASE:shop/views.py": VIEWSET_HEAD + '''class OrderViewSet(ModelViewSet):
    serializer_class = OrderSerializer

    def get_queryset(self):
        return Order.objects.filter(owner=self.request.user)
'''})),
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: a project without any routes yet", FLAGGED, VIEWSET_HEAD + IS_OWNER + OWNER_VIEWSET, "shop/views.py",
         dict(ALONE, **{"shop/serializers.py": ORDER_SERIALIZER})),
    Form("ENDPOINT_TESTS/refusal-not-found", "naming: a test file calls the endpoint and has a second user", FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py",
         dict(routed("order_detail"), **{"shop/tests/test_orders.py": '''
def test_order(client, order, other_user):
    client.force_login(other_user)
    page = client.get(reverse("order_detail", args=[order.pk]))
    assert "total" not in page.content
'''})),
    Form("ENDPOINT_TESTS/refusal-not-found", "naming: the helper the test calls asks as another user", FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py",
         dict(routed("order_detail"), **{"shop/tests/test_orders.py": '''
from shop.tests_helpers import check_private


def test_order(client, order, owner):
    check_private(client, reverse("order_detail", args=[order.pk]))
''', "shop/tests_helpers.py": '''
def check_private(client, address):
    assert client.get(address).status_code == 404
'''})),
    Form("ENDPOINT_TESTS/refusal-not-found", "naming: the file is about staff", FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):  # <-
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/staff/views.py", dict(OWNED, **{"shop/urls.py": routed("order_detail")["shop/urls.py"].replace("from shop import views", "from shop.staff import views")})),
    Form("ENDPOINT_TESTS/refusal-not-found", "naming: the test file has only the owner", NOT_FLAGGED, '''
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "order.html", {"order": order})
''', "shop/views.py",
         dict(routed("order_detail"), **{"shop/tests/test_orders.py": '''
def test_order(client, order, owner):
    client.force_login(owner)
    assert client.get(reverse("order_detail", args=[order.pk])).status_code == 200
'''})),
]

# ---------- a second person asks for a row of the first one ----------
OWN_ORDER = """
from django.shortcuts import get_object_or_404, render

from shop.models import Order


def order_detail(request, order_id):{mark}
    order = get_object_or_404(Order, pk=order_id, owner=request.user)
    return render(request, "order.html", {{"order": order}})
"""
TWO_PEOPLE = """
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from shop.models import Order


class OrderTest(TestCase):
    def setUp(self):
        self.anna = get_user_model().objects.create_user("anna")
        self.bert = get_user_model().objects.create_user("bert")
        self.order = Order.objects.create(owner=self.anna)
        self.mine = Order.objects.create(owner=self.bert){more}

    def test_page(self):
{body}
"""
FIXTURES = """
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework.test import APIClient

from shop.models import Order


@pytest.fixture
def anna(db):
    return get_user_model().objects.create_user("anna")


@pytest.fixture
def bert(db):
    return get_user_model().objects.create_user("bert")


@pytest.fixture
def order(anna):
    return Order.objects.create(owner=anna)


@pytest.fixture
def visitor(bert):
    client = APIClient()
    client.force_authenticate(user=bert)
    return client


def test_page(visitor, order):
    assert visitor.get(reverse("order_detail", args=[order.pk])).status_code == 404
"""
COMPUTE_VIEW = """
from django.shortcuts import get_object_or_404
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.models import Order


class OrderTotalComputeView(APIView):{mark}
    def post(self, request, order_id):
        order = get_object_or_404(Order, pk=order_id, owner=request.user)
        order.total = 0
        order.save()
        return Response({{"total": order.total}})
"""
NAMED_ROUTE = "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('x/<int:order_id>/', views.order_detail, name='order_detail')]\n"
SIGN_IN, ASK = "        self.client.force_login(self.{})\n", "        self.assertEqual(self.client.get(reverse('order_detail', args=[self.{}])).status_code, 404)"
RAISES = "        with self.assertRaises({}):\n            self.client.get(reverse('order_detail', args=[self.order.pk]))"
FORMS += [
    Form("ENDPOINT_TESTS/" + kind, "receiver: " + name, FLAGGED if flagged else NOT_FLAGGED, OWN_ORDER.format(mark="  # <-" if flagged else ""),
         "shop/views.py", dict(OWNED, **{"shop/urls.py": NAMED_ROUTE, "shop/tests/test_orders.py": tests}))
    for kind in ("refusal-not-found", "no-denial-test") for name, tests, flagged in (
        ("the second person of setUp gets 404 for the row of the first", TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + ASK.format("order.pk")), False),
        ("setUp signs the second person in", TWO_PEOPLE.format(more="\n        self.client.force_login(self.bert)", body=ASK.format("order.pk")), False),
        ("DoesNotExist for the second person", TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + RAISES.format("Order.DoesNotExist")), False),
        ("Http404 for the second person", TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + RAISES.format("Http404")), False),
        ("the second person must not delete the row", TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + ASK.format("order.pk").replace("client.get", "client.delete")), False),
        ("a helper of the test asks", TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + "        self.assertEqual(self.page(self.order).status_code, 404)\n\n"
                                                        "    def page(self, order):\n        return self.client.get(reverse('order_detail', args=[order.pk]))"), False),
        ("setUp of the class above makes the people", TWO_PEOPLE.format(more="", body="        pass") + "\n\nclass PageTest(OrderTest):\n    def setUp(self):\n        super().setUp()\n"
         "        self.client.force_login(self.bert)\n\n    def test_order(self):\n" + ASK.format("order.pk") + "\n", False),
        ("the client of a fixture belongs to the second person", FIXTURES, False),
        ("the second person deletes the row, then it is gone", TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + "        self.client.delete(reverse('order_detail', args=[self.order.pk]))\n"
                                                                                  + ASK.format("order.pk")), True),
        ("setUp of the class above signs the owner in", TWO_PEOPLE.format(more="", body="        pass") + "\n\nclass PageTest(OrderTest):\n    def setUp(self):\n        super().setUp()\n"
         "        self.client.force_login(self.anna)\n\n    def test_order(self):\n" + ASK.format("order.pk + 100") + "\n", True),
        ("the owner gets 404 for an id that is not there", TWO_PEOPLE.format(more="", body=SIGN_IN.format("anna") + ASK.format("order.pk + 100")), True),
        ("the second person gets 404 for a row of his own", TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + "        self.mine.delete()\n" + ASK.format("mine.pk")), True),
    )
    if not flagged or kind == "refusal-not-found"
] + [
    Form("ENDPOINT_TESTS/no-denial-test", "receiver: the row the second person deleted is not in the table", FLAGGED, OWN_ORDER.format(mark="  # <-"), "shop/views.py",
         dict(OWNED, **{"shop/urls.py": NAMED_ROUTE, "shop/tests/test_orders.py": TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + "        self.client.delete(reverse('order_detail', args=[self.order.pk]))\n"
                        "        with self.assertRaises(Order.DoesNotExist):\n            self.order.refresh_from_db()")})),
] + [
    Form("ENDPOINT_TESTS/refusal-not-found", "naming: the second person is refused at " + name, FLAGGED if flagged else NOT_FLAGGED, COMPUTE_VIEW.format(mark="  # <-" if flagged else ""), "shop/views.py",
         dict(OWNED, **{"shop/urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('x/<int:order_id>/', views.OrderTotalComputeView.as_view(), name='ordertotalcompute')]\n",
                        "shop/tests/test_orders.py": TWO_PEOPLE.format(more="", body=SIGN_IN.format("bert") + "        self.assertEqual(self.client.post({}).status_code, 404)".format(address))}), base="tree")
    for name, address, flagged in (("/total/recompute/, not at /total/compute/", 'f"/orders/{self.order.pk}/total/recompute/"', True),
                                   ("/total/compute/", 'f"/orders/{self.order.pk}/total/compute/"', False),
                                   ("the route named like the class in one piece", "reverse('ordertotalcompute', args=[self.order.pk])", False))
]

AXES = {
    "ENDPOINT_TESTS/no-denial-test": {
        "iteration": "n/a: an endpoint is a definition, not a loop",
        "wrapping": "n/a: decorators are read in naming (a Bolt listener, @api_view)",
        "async": "n/a: an async view function is read like a def",
        "py2": "n/a: a views file that does not parse is not checked",
        "js": "n/a: Python web frameworks only",
    },
    "ENDPOINT_TESTS/no-query-count-test": {
        "arguments": "n/a: a list endpoint has no object id",
        "iteration": "n/a: an endpoint is a definition, not a loop",
        "binding": "n/a: the serializer is found by its name in the repository index",
        "strings": "n/a: url texts only name the route",
        "wrapping": "n/a: list views are classes; decorators do not make one",
        "async": "n/a: DRF list views are synchronous",
        "py2": "n/a: a views file that does not parse is not checked",
        "js": "n/a: Python web frameworks only",
    },
    "ENDPOINT_TESTS/refusal-not-found": {
        "arguments": "n/a: forms of no-denial-test",
        "receiver": "n/a: forms of no-denial-test",
        "iteration": "n/a: an endpoint is a definition, not a loop",
        "strings": "n/a: forms of no-denial-test",
        "wrapping": "n/a: decorators are read in naming (a Bolt listener, @api_view)",
        "async": "n/a: an async view function is read like a def",
        "py2": "n/a: a views file that does not parse is not checked",
        "js": "n/a: Python web frameworks only",
    },
}
