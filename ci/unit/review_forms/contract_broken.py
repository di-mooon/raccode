"""Forms of CONTRACT_BROKEN sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
SIGNALS = "from django.db.models.signals import post_delete, post_save\nfrom django.dispatch import Signal, receiver\n\npaid = Signal()\n\n\n"
API = "from fastapi import APIRouter\n\nrouter = APIRouter()\nother = APIRouter()\n\n\n@router.get('/status/{model_id}')\ndef status(model_id: str):\n    return model_id\n\n\n"
URLS = "from django.urls import include, path\n\nfrom shop import views\n\nurlpatterns = [\n"
VIEWS = "from rest_framework import generics, viewsets\nfrom rest_framework.decorators import action\nfrom rest_framework.response import Response\n\nfrom shop.models import Order\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n\n"
MODELS = "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.CharField(max_length=50)\n"
ROUTES = "from rest_framework.routers import DefaultRouter\n\nfrom shop.views import OrderViewSet\n\nrouter = DefaultRouter()\nrouter.register('orders', OrderViewSet)\nurlpatterns = router.urls\n"
BY_HAND = "from django.urls import path\n\nfrom shop.views import OrderViewSet\n\nurlpatterns = [path('settings/', OrderViewSet.as_view({'get': 'get_settings', 'put': 'put_settings'}))]\n"
MERGING = ROUTES.replace("router = DefaultRouter()", "\nclass MergingRouter(DefaultRouter):\n    pass\n\n\nrouter = MergingRouter()")
TWO = "    @action(detail=False, methods=['get'], url_path='settings')\n    def get_settings(self, request):\n        return Response()\n\n    @action(detail=False, methods=['put'], url_path='settings')\n    def put_settings(self, request):\n        return Response()\n"
LISTED = "    def list(self, request):\n        return Response(self.get_serializer(self.queryset, many=True).data)\n"


def signal(head):
    return SIGNALS + head + "\n    print(instance)\n"


def mounted(code):
    return {"shop/__init__.py": "", "shop/api.py": code, "shop/main.py": "from fastapi import FastAPI\n\nfrom shop.api import other, router\n\napp = FastAPI()\napp.include_router(router)\napp.include_router(other)\n"}


def included(code):
    return {"shop/__init__.py": "", "shop/urls.py": code, "site/urls.py": "from django.urls import include, path\n\nurlpatterns = [path('shop/', include('shop.urls'))]\n"}


def view(body, routes=ROUTES, head=VIEWS, **more):
    files = {"requirements.txt": "Django==5.2.1\ndjangorestframework==3.16.0\n", "shop/__init__.py": "", "shop/models.py": MODELS, "shop/urls.py": routes, "shop/views.py": head + body}
    files.update({name.replace("__", "/").replace("_dot_", "."): text for name, text in more.items()})
    return files


def page(rows, made="LineFormSet(request.POST or None)"):
    return {"shop/__init__.py": "", "shop/forms.py": "from django import forms\n\n\nclass LineForm(forms.Form):\n    title = forms.CharField()\n\n\nLineFormSet = forms.formset_factory(LineForm)\n",
            "shop/views.py": "from django.shortcuts import render\n\nfrom shop.forms import LineForm, LineFormSet\n\n\ndef edit(request):\n    line_formset = {}\n    return render(request, 'order.html', {{'line_formset': line_formset}})\n".format(made),
            "shop/templates/order.html": rows}


FORMS = [
    Form("CONTRACT_BROKEN/signal-receiver", "naming: sender under another name", FLAGGED, signal("@receiver(post_save)\ndef keep(_sender, instance, **kwargs):  # <-"), "shop/signals.py"),
    Form("CONTRACT_BROKEN/signal-receiver", "arguments: no **kwargs", FLAGGED, signal("@receiver([post_save, post_delete])\ndef keep(sender, instance):  # <-"), "shop/signals.py"),
    Form("CONTRACT_BROKEN/signal-receiver", "binding: connect()", FLAGGED, SIGNALS + "def keep(order, **kwargs):  # <-\n    print(order)\n\n\npost_save.connect(keep)\n", "shop/signals.py"),
    Form("CONTRACT_BROKEN/signal-receiver", "naming: only instance", NOT_FLAGGED, signal("@receiver(post_save)\ndef keep(instance, created=False, **kwargs):"), "shop/signals.py"),
    Form("CONTRACT_BROKEN/signal-receiver", "arguments: any arguments", NOT_FLAGGED, signal("@receiver(post_save)\ndef keep(*args, instance, **kwargs):"), "shop/signals.py"),
    Form("CONTRACT_BROKEN/signal-receiver", "receiver: a signal of the project", NOT_FLAGGED, signal("@receiver(paid)\ndef keep(order, instance, **kwargs):"), "shop/signals.py"),
    Form("CONTRACT_BROKEN/signal-receiver", "wrapping: another decorator below", NOT_FLAGGED, signal("@receiver(post_save)\n@only_once\ndef keep(order, instance):"), "shop/signals.py"),
    Form("CONTRACT_BROKEN/shadowed-route", "strings: a fixed address after a parameter", FLAGGED, mounted(API + "@router.get('/status/all')  # <-\ndef every():\n    return []\n")),
    Form("CONTRACT_BROKEN/shadowed-route", "strings: Django", FLAGGED, included(URLS + "    path('orders/<str:title>/', views.order),\n    path('orders/new/', views.new_order),  # <-\n]\n")),
    Form("CONTRACT_BROKEN/shadowed-route", "binding: nobody takes the router", NOT_FLAGGED, API + "@router.get('/status/all')\ndef every():\n    return []\n", "shop/api.py"),
    Form("CONTRACT_BROKEN/shadowed-route", "binding: nobody includes the list", NOT_FLAGGED, URLS + "    path('orders/<str:title>/', views.order),\n    path('orders/new/', views.new_order),\n]\n", "shop/urls.py"),
    Form("CONTRACT_BROKEN/shadowed-route", "receiver: another method", NOT_FLAGGED, mounted(API + "@router.post('/status/all')\ndef every():\n    return []\n")),
    Form("CONTRACT_BROKEN/shadowed-route", "wrapping: two addresses of one function", NOT_FLAGGED, mounted(API.replace("@router.get(", "@router.get('/status/all')\n@router.get(").rstrip() + "\n")),
    Form("CONTRACT_BROKEN/shadowed-route", "receiver: another router", NOT_FLAGGED, mounted(API + "@other.get('/status/all')\ndef every():\n    return []\n")),
    Form("CONTRACT_BROKEN/shadowed-route", "strings: one part more", NOT_FLAGGED, mounted(API + "@router.get('/status/all/names')\ndef every():\n    return []\n")),
    Form("CONTRACT_BROKEN/shadowed-route", "strings: the converter does not take the text", NOT_FLAGGED, included(URLS + "    path('orders/<int:pk>/', views.order),\n    path('orders/new/', views.new_order),\n]\n")),
    Form("CONTRACT_BROKEN/shadowed-route", "strings: include() goes on", NOT_FLAGGED, included(URLS + "    path('<str:shop>/', include('shop.more')),\n    path('new/', views.new_order),\n]\n")),
    Form("CONTRACT_BROKEN/two-actions-one-path", "strings: one url_path", FLAGGED, view("    @action(detail=False, methods=['get'], url_path='settings')\n    def get_settings(self, request):\n        return Response()\n\n    @action(detail=False, methods=['put'], url_path='settings')  # <-\n    def put_settings(self, request):\n        return Response()\n")),
    Form("CONTRACT_BROKEN/two-actions-one-path", "wrapping: mapping", NOT_FLAGGED, view("    @action(detail=False, methods=['get'], url_path='settings')\n    def get_settings(self, request):\n        return Response()\n\n    @get_settings.mapping.put\n    def put_settings(self, request):\n        return Response()\n")),
    Form("CONTRACT_BROKEN/two-actions-one-path", "arguments: one is for a single object", NOT_FLAGGED, view("    @action(detail=False, methods=['get'], url_path='notes')\n    def all_notes(self, request):\n        return Response()\n\n    @action(detail=True, methods=['get'], url_path='notes')\n    def notes(self, request, pk=None):\n        return Response()\n")),
    Form("CONTRACT_BROKEN/queryset-of-class", "arguments: a serializer of many rows", FLAGGED, view("    def list(self, request):\n        return Response(self.get_serializer(self.queryset, many=True).data)  # <-\n")),
    Form("CONTRACT_BROKEN/queryset-of-class", "iteration: a loop", FLAGGED, view("    def list(self, request):\n        found = []\n        for order in self.queryset:  # <-\n            found.append(order.title)\n        return Response(found)\n")),
    Form("CONTRACT_BROKEN/queryset-of-class", "receiver: a copy", NOT_FLAGGED, view("    def list(self, request):\n        return Response(self.get_serializer(self.queryset.all(), many=True).data)\n")),
    Form("CONTRACT_BROKEN/queryset-of-class", "binding: the view sets it", NOT_FLAGGED, view("    def list(self, request):\n        self.queryset = Order.objects.filter(title='')\n        return Response(self.get_serializer(self.queryset, many=True).data)\n")),
    Form("CONTRACT_BROKEN/formset-without-management", "iteration: the forms one by one", FLAGGED, page("<form method='post'>\n{% for form in line_formset %}  {# <- #}\n  {{ form.as_p }}\n{% endfor %}\n</form>\n")),
    Form("CONTRACT_BROKEN/formset-without-management", "strings: management_form is there", NOT_FLAGGED, page("<form method='post'>{{ line_formset.management_form }}\n{% for form in line_formset %}\n  {{ form.as_p }}\n{% endfor %}\n</form>\n")),
    Form("CONTRACT_BROKEN/formset-without-management", "receiver: a template around it", NOT_FLAGGED, {"shop/templates/lines.html": "{% for form in line_formset %}\n  {{ form.as_p }}\n{% endfor %}\n", "shop/templates/order.html": "<form>{{ line_formset.management_form }}{% include 'lines.html' %}</form>\n"}),
    Form("CONTRACT_BROKEN/formset-without-management", "naming: a list of formsets", NOT_FLAGGED, page("<form method='post'>\n{% for formset in inline_formsets %}\n  {{ formset }}\n{% endfor %}\n</form>\n")),
    Form("CONTRACT_BROKEN/name-in-class-body", "naming: the parameter", FLAGGED, "def make(oid):\n    class Dumper:\n        oid = oid  # <-\n\n    return Dumper\n", "shop/probe.py"),
    Form("CONTRACT_BROKEN/name-in-class-body", "naming: another name", NOT_FLAGGED, "def make(oid):\n    class Dumper:\n        kept = oid\n\n    return Dumper\n", "shop/probe.py"),
    Form("CONTRACT_BROKEN/name-in-class-body", "binding: the module has the name", NOT_FLAGGED, "oid = 3\n\n\ndef make(oid):\n    class Dumper:\n        oid = oid\n\n    return Dumper\n", "shop/probe.py"),
    Form("CONTRACT_BROKEN/name-in-class-body", "arguments: a parameter that is not assigned", NOT_FLAGGED, "def make(oid, size):\n    class Dumper:\n        oid = size\n\n    return Dumper\n", "shop/probe.py"),
    Form("CONTRACT_BROKEN/signal-receiver", "arguments: a sender that is no model", NOT_FLAGGED, signal("class Import:\n    pass\n\n\n@receiver(post_save, sender=Import)\ndef keep(rows, instance, **kwargs):"), "shop/signals.py"),
    Form("CONTRACT_BROKEN/signal-receiver", "arguments: every name is taken", NOT_FLAGGED, signal("@receiver(post_save)\ndef keep(signal, sender, instance, created, raw, using, update_fields):"), "shop/signals.py"),
    Form("CONTRACT_BROKEN/two-actions-one-path", "receiver: bound by hand", NOT_FLAGGED, view(TWO, BY_HAND)),
    Form("CONTRACT_BROKEN/two-actions-one-path", "receiver: a router of the project", NOT_FLAGGED, view(TWO, MERGING)),
    Form("CONTRACT_BROKEN/two-actions-one-path", "receiver: no router takes it", NOT_FLAGGED, view(TWO, "urlpatterns = []\n")),
    Form("CONTRACT_BROKEN/queryset-of-class", "receiver: a manager", NOT_FLAGGED, view(LISTED, head=VIEWS.replace("Order.objects.all()", "Order.objects"))),
    Form("CONTRACT_BROKEN/queryset-of-class", "receiver: a tuple", NOT_FLAGGED, view(LISTED, head=VIEWS.replace("Order.objects.all()", "('a', 'b')"))),
    Form("CONTRACT_BROKEN/queryset-of-class", "binding: a base sets it", NOT_FLAGGED, view(LISTED, head=VIEWS.replace("class OrderViewSet(", "class Own:\n    def initial(self, request, *args, **kwargs):\n        super().initial(request, *args, **kwargs)\n        self.queryset = self.queryset.filter(title=request.user)\n\n\nclass OrderViewSet(Own, "))),
    Form("CONTRACT_BROKEN/formset-without-management", "receiver: a plain list of forms", NOT_FLAGGED, page("<form method='post'>\n{% for form in line_formset %}\n  {{ form.as_p }}\n{% endfor %}\n</form>\n", "[LineForm(request.POST or None, prefix=name) for name in 'ab']")),
    Form("CONTRACT_BROKEN/formset-without-management", "wrapping: a form in each row", NOT_FLAGGED, page("{% for form in line_formset %}\n<form method='post'>{{ form.as_p }}</form>\n{% endfor %}\n<form></form>\n")),
]

AXES = {
    "CONTRACT_BROKEN/signal-receiver": {
        "iteration": "n/a: stands outside of loops",
        "strings": "n/a: no text decides",
        "async": "n/a: an async function is read like any other",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "CONTRACT_BROKEN/shadowed-route": {
        "naming": "n/a: the name decides nothing more",
        "arguments": "n/a: no argument decides",
        "iteration": "n/a: stands outside of loops",
        "wrapping": "n/a: nothing wraps it",
        "async": "n/a: an async function is read like any other",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "CONTRACT_BROKEN/two-actions-one-path": {
        "naming": "n/a: the name decides nothing more",
        "iteration": "n/a: stands outside of loops",
        "binding": "n/a: the project model finds the object",
        "async": "n/a: an async function is read like any other",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "CONTRACT_BROKEN/queryset-of-class": {
        "naming": "n/a: the name decides nothing more",
        "strings": "n/a: no text decides",
        "wrapping": "n/a: nothing wraps it",
        "async": "n/a: an async function is read like any other",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "CONTRACT_BROKEN/formset-without-management": {
        "arguments": "n/a: no argument decides",
        "binding": "n/a: the project model finds the object",
        "async": "n/a: an async function is read like any other",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "CONTRACT_BROKEN/name-in-class-body": {
        "receiver": "n/a: no other receiver is possible",
        "iteration": "n/a: stands outside of loops",
        "strings": "n/a: no text decides",
        "wrapping": "n/a: nothing wraps it",
        "async": "n/a: an async function is read like any other",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
}
