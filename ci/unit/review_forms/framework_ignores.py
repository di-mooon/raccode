"""Forms of FRAMEWORK_IGNORES sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

NEW, OLD = "Django==5.2.1\npydantic==2.9.0\n", "Django==3.2.1\npydantic==1.10.2\n"
MODELS = "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.CharField(max_length=50)\n    total = models.IntegerField()\n"
SETTINGS = "INSTALLED_APPS = ['django.contrib.auth', 'django.contrib.contenttypes', 'shop']\n"
STORAGE = "STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'"
WRITING_VIEW = "from rest_framework import viewsets\n\nfrom shop.api import OrderSerializer\nfrom shop.models import Order\n\n\nclass OrderViewSet(viewsets.ModelViewSet):\n    queryset = Order.objects.all()\n    serializer_class = OrderSerializer\n"


def shop(path, code, needs=NEW, **more):
    files = {"requirements.txt": needs, "shop/__init__.py": "", "shop/models.py": MODELS, "shop/settings.py": SETTINGS, path: code}
    files.update({name.replace("__", "/").replace("_dot_", "."): text for name, text in more.items()})
    return files


def serializer(fields, meta, views=WRITING_VIEW, base="serializers.ModelSerializer"):
    code = "from rest_framework import serializers\n\nfrom shop.models import Order\n\n\nclass OrderSerializer({}):\n{}\n    class Meta:\n        model = Order\n        fields = ['title', 'total']\n{}".format(base, fields, meta)
    return shop("shop/api.py", code, shop__views_dot_py=views)


def view(body, needs=NEW, base="DeleteView", **more):
    head = "from django.views.generic import DeleteView, UpdateView\n\nfrom shop.models import Order\n\n\nclass OrderDelete({}):\n    model = Order\n    success_url = '/'\n\n".format(base)
    return shop("shop/views.py", head + body, needs, **more)


def application(arguments, body, more=""):
    return {"requirements.txt": "fastapi==0.115.0\n", "app/__init__.py": "",
            "app/main.py": "from fastapi import APIRouter, FastAPI\n\n\nasync def lifespan(app):\n    yield\n\n\n{}\n\napp = FastAPI({})\nrouter = APIRouter()\n\n\n{}".format(more, arguments, body)}


def config(body, needs=NEW, head="from pydantic import BaseModel, ConfigDict\n"):
    return {"requirements.txt": needs, "app/__init__.py": "", "app/schemas.py": head + "\n\nclass Order(BaseModel):\n    title: str\n\n" + body}


WARM = "async def warm():\n    app.state.ready = True\n"
DELETE = "    def delete(self, request, *args, **kwargs):{}\n        print(self.get_object())\n        return super().delete(request, *args, **kwargs)\n"

CHOICES = """from django.db import models


class Order(models.Model):
    class Status(models.TextChoices):
        NEW = 'new'
        PAID = 'paid'

    title = models.CharField(max_length=50)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)
"""

LIMITS = """from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Order(models.Model):
    title = models.CharField(max_length=50)
    stars = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(5)])
    count = models.PositiveIntegerField(default=0, validators=[MinValueValidator(0)])
    photo = models.ImageField(null=True)
    email = models.EmailField(null=True)
"""


def sent(body, models=CHOICES, **more):
    """A view that reads the request itself."""
    head = "import json\n\nfrom django.shortcuts import get_object_or_404\nfrom rest_framework.decorators import api_view\nfrom rest_framework.response import Response\n\nfrom shop.models import Order\n"
    more.setdefault("shop__stats_dot_py", "from shop.models import Order\n\n\ndef paid():\n    return Order.objects.filter(status='paid').count()\n")
    return shop("shop/views.py", head + "\n\n@api_view(['POST'])\ndef move(request, pk):\n" + body + "    return Response({})\n" + more.pop("after", ""), shop__models_dot_py=models, **more)


def limited(body, models=LIMITS, **more):
    """The same with a model whose fields have validators and a picture."""
    return sent(body, models, **more)


def addresses(target, earlier=""):
    """The urls of the program and of the shop, with a view of another module."""
    return {"config__urls_dot_py": "from django.urls import include, path\n\nfrom shop.stats import other\n\nurlpatterns = [path('other/', other), path('shop/', %s)]\n" % target, "config____init___dot_py": "",
            "shop__settings_dot_py": SETTINGS + "ROOT_URLCONF = 'config.urls'\n", "shop__urls_dot_py": "from django.urls import path\n\nfrom shop import stats, views\n\nurlpatterns = [%spath('move/<int:pk>/', views.move)]\n" % earlier,
            "shop__stats_dot_py": "def other(request, pk=None):\n    print(pk)\n"}


def form_view(fields, mark=""):
    return shop("shop/views.py", "from django.views.generic import CreateView\n\nfrom shop.models import Order\n\n\nclass NewOrder(CreateView):\n    model = Order\n    fields = " + fields + "\n\n    def form_valid(self, form):\n        return self.made()\n\n"
                "    def made(self):\n        return Order.objects.create(title='a', photo=self.request.FILES.get('photo'))" + mark + "\n", shop__models_dot_py=LIMITS)


PROFILE = """

from django.conf import settings


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    photo = models.ImageField(null=True)
"""
ROW = "    order = get_object_or_404(Order, pk=pk)\n"
SAVE = "    order.save()\n"
SENT_STATUS = "    status = request.data.get('status')\n"
SAVED_STATUS = "    order.status = status{}\n" + SAVE


FORMS = [
    Form("FRAMEWORK_IGNORES/event-with-lifespan", "wrapping: a decorator", FLAGGED, application("lifespan=lifespan", "@app.on_event('startup')  # <-\n" + WARM)),
    Form("FRAMEWORK_IGNORES/event-with-lifespan", "arguments: add_event_handler()", FLAGGED, application("lifespan=lifespan", WARM + "\n\napp.add_event_handler('startup', warm)  # <-\n")),
    Form("FRAMEWORK_IGNORES/event-with-lifespan", "arguments: no lifespan", NOT_FLAGGED, application("title='shop'", "@app.on_event('startup')\n" + WARM)),
    Form("FRAMEWORK_IGNORES/event-with-lifespan", "arguments: lifespan=None", NOT_FLAGGED, application("lifespan=None", "@app.on_event('startup')\n" + WARM)),
    Form("FRAMEWORK_IGNORES/event-with-lifespan", "arguments: a constant that is None", NOT_FLAGGED, application("lifespan=LIFESPAN", "@app.on_event('startup')\n" + WARM, "LIFESPAN = None\n")),
    Form("FRAMEWORK_IGNORES/event-with-lifespan", "receiver: the lifespan calls it", NOT_FLAGGED, application("lifespan=begin", "@app.on_event('startup')\n" + WARM, "async def begin(app):\n    await warm()\n    yield\n")),
    Form("FRAMEWORK_IGNORES/event-with-lifespan", "receiver: the lifespan walks the lists", NOT_FLAGGED, application("lifespan=begin", "@app.on_event('startup')\n" + WARM, "async def begin(app):\n    for one in app.router.on_startup:\n        await one()\n    yield\n")),
    Form("FRAMEWORK_IGNORES/event-with-lifespan", "receiver: a router", NOT_FLAGGED, application("lifespan=lifespan", "@router.on_event('startup')\n" + WARM)),

    Form("FRAMEWORK_IGNORES/declared-read-only", "receiver: a view that writes", FLAGGED,
         serializer("    total = serializers.IntegerField()  # <-\n", "        read_only_fields = ['total']\n")),
    Form("FRAMEWORK_IGNORES/declared-read-only", "arguments: the declaration says it", NOT_FLAGGED,
         serializer("    total = serializers.IntegerField(read_only=True)\n", "        read_only_fields = ['total']\n")),
    Form("FRAMEWORK_IGNORES/declared-read-only", "arguments: the field is meant for input", NOT_FLAGGED, serializer("    title = serializers.CharField(write_only=True)\n", "        read_only_fields = ['title']\n")),
    Form("FRAMEWORK_IGNORES/declared-read-only", "naming: the class takes no input", NOT_FLAGGED,
         serializer("    total = serializers.SerializerMethodField()\n\n    def get_total(self, order):\n        return 1\n", "        read_only_fields = ['total']\n")),
    Form("FRAMEWORK_IGNORES/declared-read-only", "naming: a field the serializer makes itself", NOT_FLAGGED,
         serializer("    title = serializers.CharField()\n", "        read_only_fields = ['total']\n")),
    Form("FRAMEWORK_IGNORES/declared-read-only", "receiver: a view that only reads", NOT_FLAGGED,
         serializer("    total = serializers.IntegerField()\n", "        read_only_fields = ['total']\n", WRITING_VIEW.replace("ModelViewSet", "ReadOnlyModelViewSet"))),
    Form("FRAMEWORK_IGNORES/declared-read-only", "binding: the view chooses the serializer itself", NOT_FLAGGED,
         serializer("    total = serializers.IntegerField()\n", "        read_only_fields = ['total']\n", WRITING_VIEW + "\n    def get_serializer_class(self):\n        return self.kinds[self.action]\n")),

    Form("FRAMEWORK_IGNORES/declared-kwargs", "arguments: write_only", FLAGGED,
         serializer("    total = serializers.IntegerField()\n", "        extra_kwargs = {'total': {'write_only': True}}  # <-\n")),
    Form("FRAMEWORK_IGNORES/declared-kwargs", "arguments: the same in the declaration", NOT_FLAGGED,
         serializer("    total = serializers.IntegerField(write_only=True)\n", "        extra_kwargs = {'total': {'write_only': True}}\n")),
    Form("FRAMEWORK_IGNORES/declared-kwargs", "arguments: the default value", NOT_FLAGGED,
         serializer("    total = serializers.IntegerField()\n", "        extra_kwargs = {'total': {'required': True}}\n")),
    Form("FRAMEWORK_IGNORES/declared-kwargs", "naming: a field the serializer makes itself", NOT_FLAGGED,
         serializer("    title = serializers.CharField()\n", "        extra_kwargs = {'total': {'write_only': True}}\n")),

    Form("FRAMEWORK_IGNORES/serializer-option", "naming: write_only_fields", FLAGGED, serializer("", "        write_only_fields = ['title']  # <-\n")),
    Form("FRAMEWORK_IGNORES/serializer-option", "naming: options that are read", NOT_FLAGGED, serializer("", "        read_only_fields = ['title']\n        depth = 1\n")),
    Form("FRAMEWORK_IGNORES/serializer-option", "arguments: the fields say it themselves", NOT_FLAGGED, serializer("    title = serializers.CharField(write_only=True)\n", "        write_only_fields = ['title']\n")),
    Form("FRAMEWORK_IGNORES/serializer-option", "arguments: an empty list", NOT_FLAGGED, serializer("", "        hidden_fields = []\n")),
    Form("FRAMEWORK_IGNORES/serializer-option", "naming: an optional field that has to be sent", FLAGGED, serializer("", "        optional_fields = ['total']  # <-\n")),
    Form("FRAMEWORK_IGNORES/serializer-option", "arguments: one of the fields has to be sent", FLAGGED,
         {**serializer("", "        not_required_fields = ['title', 'total']  # <-\n"), "shop/models.py": MODELS.replace("IntegerField()", "IntegerField(null=True)")}),
    Form("FRAMEWORK_IGNORES/serializer-option", "arguments: the model makes the field optional", NOT_FLAGGED,
         {**serializer("", "        not_required_fields = ['total']\n"), "shop/models.py": MODELS.replace("IntegerField()", "IntegerField(null=True)")}),
    Form("FRAMEWORK_IGNORES/serializer-option", "arguments: a default makes the field optional", NOT_FLAGGED,
         {**serializer("", "        optional_fields = ('total',)\n"), "shop/models.py": MODELS.replace("IntegerField()", "IntegerField(default=0)")}),
    Form("FRAMEWORK_IGNORES/serializer-option", "arguments: the declaration makes the field optional", NOT_FLAGGED,
         serializer("    total = serializers.IntegerField(required=False)\n", "        optional_fields = ['total']\n")),
    Form("FRAMEWORK_IGNORES/serializer-option", "arguments: extra_kwargs makes the field read-only", NOT_FLAGGED,
         serializer("", "        readonly_fields = ['total']\n        extra_kwargs = {'total': {'read_only': True}}\n")),
    Form("FRAMEWORK_IGNORES/serializer-option", "receiver: a base that is not known", NOT_FLAGGED,
         serializer("", "        write_only_fields = ['title']\n", base="tools.OrderBase, serializers.ModelSerializer")),
    Form("FRAMEWORK_IGNORES/serializer-option", "binding: the project reads it", NOT_FLAGGED,
         serializer("", "        hidden_names = ['title']\n", WRITING_VIEW + "\n    def names(self):\n        return self.serializer_class.Meta.hidden_names\n")),

    Form("FRAMEWORK_IGNORES/old-model-config", "naming: orm_mode in class Config", FLAGGED, config("    class Config:\n        orm_mode = True  # <-\n\n\ndef shown(order):\n    return Order.model_validate(order)\n")),
    Form("FRAMEWORK_IGNORES/old-model-config", "naming: only answers of FastAPI need orm_mode", NOT_FLAGGED, config("    class Config:\n        orm_mode = True\n")),
    Form("FRAMEWORK_IGNORES/old-model-config", "naming: no field has an alias", NOT_FLAGGED, config("    class Config:\n        allow_population_by_field_name = True\n")),
    Form("FRAMEWORK_IGNORES/old-model-config", "iteration: one line for all models", FLAGGED, config("    class Config:\n        schema_extra = {'example': {}}  # <-\n\n\nclass Shop(BaseModel):\n    class Config:\n        schema_extra = {'example': {}}\n")),
    Form("FRAMEWORK_IGNORES/old-model-config", "arguments: a key of ConfigDict", FLAGGED, config("    model_config = ConfigDict(validate_all=True)  # <-\n")),
    Form("FRAMEWORK_IGNORES/old-model-config", "naming: the new key", NOT_FLAGGED, config("    model_config = ConfigDict(from_attributes=True)\n")),
    Form("FRAMEWORK_IGNORES/old-model-config", "receiver: Pydantic 1", NOT_FLAGGED, config("    class Config:\n        schema_extra = {}\n", OLD, "from pydantic import BaseModel\n")),
    Form("FRAMEWORK_IGNORES/old-model-config", "receiver: pydantic.v1", NOT_FLAGGED, config("    class Config:\n        schema_extra = {}\n", NEW, "from pydantic.v1 import BaseModel\n")),

    Form("FRAMEWORK_IGNORES/old-setting", "binding: one line for one setting", FLAGGED,
         shop("shop/settings.py", SETTINGS + STORAGE + "  # <-\n")),
    Form("FRAMEWORK_IGNORES/old-setting", "receiver: an older Django", NOT_FLAGGED, shop("shop/settings.py", SETTINGS + STORAGE + "\n", OLD)),
    Form("FRAMEWORK_IGNORES/old-setting", "receiver: no version", NOT_FLAGGED, shop("shop/settings.py", SETTINGS + STORAGE + "\n", "requests\n")),
    Form("FRAMEWORK_IGNORES/old-setting", "receiver: an older Django is allowed", NOT_FLAGGED, shop("shop/settings.py", SETTINGS + STORAGE + "\n", "Django>=4.2,<6.0\n")),
    Form("FRAMEWORK_IGNORES/old-setting", "binding: STORAGES is there", NOT_FLAGGED, shop("shop/settings.py", SETTINGS + STORAGE + "\nSTORAGES = {'staticfiles': {'BACKEND': STATICFILES_STORAGE}}\n")),
    Form("FRAMEWORK_IGNORES/old-setting", "arguments: the default class", NOT_FLAGGED,
         shop("shop/settings.py", SETTINGS + "STATICFILES_STORAGE = 'django.contrib.staticfiles.storage.StaticFilesStorage'\n")),

    Form("FRAMEWORK_IGNORES/delete-view", "naming: work in delete()", FLAGGED, view(DELETE.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/delete-view", "iteration: one line for all views", FLAGGED, view(DELETE.format("  # <-") + "\n\nclass OtherDelete(DeleteView):\n    model = Order\n\n" + DELETE.format(""))),
    Form("FRAMEWORK_IGNORES/delete-view", "receiver: an older Django", NOT_FLAGGED, view(DELETE.format(""), OLD)),
    Form("FRAMEWORK_IGNORES/delete-view", "receiver: another view", NOT_FLAGGED, view(DELETE.format(""), base="UpdateView")),
    Form("FRAMEWORK_IGNORES/delete-view", "wrapping: post() calls it", NOT_FLAGGED, view(DELETE.format("") + "\n    def post(self, request, *args, **kwargs):\n        return self.delete(request, *args, **kwargs)\n")),
    Form("FRAMEWORK_IGNORES/delete-view", "wrapping: it only calls the base", NOT_FLAGGED, view("    def delete(self, request, *args, **kwargs):\n        return super().delete(request, *args, **kwargs)\n")),
    Form("FRAMEWORK_IGNORES/delete-view", "arguments: a page sends DELETE", NOT_FLAGGED, view(DELETE.format(""), shop__page_dot_js="fetch('/orders/1', {method: 'DELETE'})\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "wrapping: the value goes into the attribute", FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "binding: a name holds the value", FLAGGED, sent(ROW + SENT_STATUS + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "binding: a name holds the body", FLAGGED, sent("    data = json.loads(request.body)\n    Order.objects.create(title='a', status=data['status'])  # <-\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: update_or_create with defaults", FLAGGED, sent("    Order.objects.update_or_create(pk=pk, defaults={'status': request.POST['status']})  # <-\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: update of a queryset", FLAGGED, sent("    Order.objects.filter(pk=pk).update(status=request.data['status'])  # <-\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: the class itself", FLAGGED, sent("    order = Order(title='a', status=request.data.get('status', 'new'))  # <-\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "strings: only the spaces and the case change", FLAGGED, sent(ROW + "    status = request.data.get('status', '').strip().lower()\n" + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "naming: only an empty value is refused", FLAGGED, sent(ROW + SENT_STATUS + "    if not status or status == '':\n        return Response({'error': 'status'}, status=400)\n" + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "iteration: rows of a loop", FLAGGED, sent("    for order in Order.objects.filter(pk=pk):\n        order.status = request.data.get('status')  # <-\n        order.save()\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "async: asave", FLAGGED, sent("", after="\n\nasync def move_later(request, pk):\n    order = await Order.objects.aget(pk=pk)\n    order.status = request.POST.get('status')  # <-\n    await order.asave()\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "naming: compared with the choices", NOT_FLAGGED, sent(ROW + SENT_STATUS + "    if status not in Order.Status.values:\n        return Response({}, status=400)\n" + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "naming: the expression is compared, not the name", NOT_FLAGGED, sent(ROW + "    if request.data.get('status') not in ('new', 'paid'):\n        return Response({}, status=400)\n    order.status = request.data['status']  # <-\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "strings: a table that knows the values", NOT_FLAGGED, sent(ROW + SENT_STATUS + "    if not {'new': 1, 'paid': 2}.get(status):\n        return Response({}, status=400)\n" + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "wrapping: the class of the choices refuses it", NOT_FLAGGED, sent(ROW + "    status = Order.Status(request.data.get('status'))\n" + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "wrapping: a function gets the value", NOT_FLAGGED, sent(ROW + SENT_STATUS + "    known(status)\n" + SAVED_STATUS.format("  # <-"), after="\n\ndef known(value):\n    Order.Status(value)\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "wrapping: a function gets the whole body", NOT_FLAGGED, sent(ROW + "    known(request.data)\n    order.status = request.data['status']  # <-\n" + SAVE, after="\n\ndef known(body):\n    Order.Status(body['status'])\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "wrapping: a function reads the request", NOT_FLAGGED, sent(ROW + "    known(request)\n    order.status = request.data['status']  # <-\n" + SAVE, after="\n\ndef known(request):\n    Order.Status(request.data['status'])\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: full_clean before save", NOT_FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n    order.full_clean()\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: the model checks in save", NOT_FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n" + SAVE, CHOICES + "\n    def save(self, *args, **kwargs):\n        self.full_clean()\n        super().save(*args, **kwargs)\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: a constraint of the table", NOT_FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n" + SAVE, CHOICES + "\n    class Meta:\n        constraints = [models.CheckConstraint(check=models.Q(status__in=['new', 'paid']), name='known')]\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: a signal checks every row", NOT_FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n" + SAVE, shop__signals_dot_py="from django.db.models.signals import pre_save\nfrom django.dispatch import receiver\n\n\n@receiver(pre_save)\ndef check(sender, instance, **kwargs):\n    instance.full_clean()\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "naming: a field without choices", NOT_FLAGGED, sent(ROW + "    order.title = request.data.get('title')  # <-\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "binding: a name with two values", NOT_FLAGGED, sent(ROW + SENT_STATUS + "    if pk:\n        status = 'paid'\n" + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "iteration: the row is not saved", NOT_FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "naming: nobody decides by the field", NOT_FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n" + SAVE, shop__stats_dot_py="")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: a comparison decides by the field", FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n" + SAVE, shop__stats_dot_py="from shop.models import Order\n\n\ndef is_paid(pk):\n    order = Order.objects.get(pk=pk)\n    return order.status == Order.Status.PAID\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "naming: a comparison only adds a step", FLAGGED, sent(ROW + SENT_STATUS + "    if status == 'paid':\n        order.title = 'paid order'\n" + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "naming: the last branch refuses", NOT_FLAGGED, sent(ROW + SENT_STATUS + "    if status == 'paid':\n        order.title = 'a'\n    elif status == 'new':\n        order.title = 'b'\n    else:\n        return Response({}, status=400)\n" + SAVED_STATUS.format("  # <-"))),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "receiver: a field that refuses other text", NOT_FLAGGED, sent(ROW + "    order.status = request.data.get('status')  # <-\n" + SAVE, CHOICES.replace("models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)", "models.BooleanField(choices=[(True, 'yes'), (False, 'no')])"), shop__stats_dot_py="from shop.models import Order\n\n\ndef paid():\n    return Order.objects.filter(status=True)\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "arguments: a default for a missing value", FLAGGED, sent(ROW + "    order.status = request.data.get('status', order.status)  # <-\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "wrapping: Django calls the method after the form", NOT_FLAGGED, sent(
        "", after="\n\nclass OrderCreate(CreateView):\n    model = Order\n    fields = ['status']\n\n    def form_valid(self, form):\n        "
                  "Order.objects.create(title='copy', status=self.request.POST.get('status'))  # <-\n        return super().form_valid(form)\n\n\nfrom django.views.generic import CreateView  # noqa: E402\n")),
    Form("FRAMEWORK_IGNORES/choices-not-checked", "wrapping: another method of the view", FLAGGED, sent(
        "", after="\n\nclass OrderCreate(APIView):\n    def post(self, request):\n        "
                  "Order.objects.create(title='copy', status=self.request.POST.get('status'))  # <-\n        return Response({})\n\n\nfrom rest_framework.views import APIView  # noqa: E402\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "wrapping: the value goes into create()", FLAGGED, limited("    Order.objects.create(title='a', stars=request.data.get('stars'))  # <-\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "wrapping: int() says nothing about the limit", FLAGGED, limited("    stars = int(request.data['stars'])\n    Order.objects.create(title='a', stars=stars)  # <-\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "binding: a name holds the value", FLAGGED, limited(ROW + "    stars = request.data.get('stars')\n    order.stars = stars  # <-\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "binding: a name with two values", NOT_FLAGGED, limited(ROW + "    stars = request.data.get('stars')\n    if pk:\n        stars = 1\n    order.stars = stars\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: a file goes into the picture", FLAGGED, limited(ROW + "    order.photo = request.FILES['photo']  # <-\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: the form never gets the files", FLAGGED, limited(ROW + "    form = OrderForm(request.POST)\n    if form.is_valid():\n        order.photo = request.FILES['photo']  # <-\n        order.save()\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: the form gets the files", NOT_FLAGGED, limited(ROW + "    form = OrderForm(request.POST, request.FILES)\n    if form.is_valid():\n        order.photo = request.FILES['photo']\n        order.save()\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: a serializer gets the request", NOT_FLAGGED, limited(ROW + "    known = OrderSerializer(data=request.data)\n    known.is_valid(raise_exception=True)\n    order.stars = request.data['stars']\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: full_clean before save", NOT_FLAGGED, limited(ROW + "    order.stars = request.data['stars']\n    order.full_clean()\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: a row of the user", FLAGGED, limited("    profile = request.user.profile\n    profile.photo = request.FILES['photo']  # <-\n    profile.save()\n", LIMITS + PROFILE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: two models have a row of the user with this name", NOT_FLAGGED, limited("    profile = request.user.profile\n    profile.photo = request.FILES['photo']\n    profile.save()\n", LIMITS + PROFILE + PROFILE.replace("class Profile", "class Other").replace("from django.conf import settings\n", ""))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: compared with the limit", NOT_FLAGGED, limited("    stars = int(request.data['stars'])\n    if not 1 <= stars <= 5:\n        return Response(status=400)\n    Order.objects.create(title='a', stars=stars)\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: only an empty value is refused", FLAGGED, limited("    stars = request.data.get('stars')\n    if not stars:\n        return Response(status=400)\n    Order.objects.create(title='a', stars=stars)  # <-\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: the type of the file is read", NOT_FLAGGED, limited(ROW + "    photo = request.FILES['photo']\n    if photo.content_type != 'image/png':\n        return Response(status=400)\n    order.photo = photo\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: a function gets the file", NOT_FLAGGED, limited(ROW + "    photo = request.FILES['photo']\n    known(photo)\n    order.photo = photo\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: a field without validators", NOT_FLAGGED, limited("    Order.objects.create(title=request.data.get('title'))\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: the column keeps the limit too", NOT_FLAGGED, limited("    Order.objects.create(title='a', count=request.data.get('count'))\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "strings: the format of an address", NOT_FLAGGED, limited("    Order.objects.create(title='a', email=request.data.get('email'))\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "arguments: an empty list of validators", NOT_FLAGGED, limited("    Order.objects.create(title='a', stars=request.data.get('stars'))\n", LIMITS.replace("MinValueValidator(1), MaxValueValidator(5)", ""))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "arguments: the validators have a name", FLAGGED, limited("    Order.objects.create(title='a', stars=request.data.get('stars'))  # <-\n", LIMITS.replace("[MinValueValidator(1), MaxValueValidator(5)]", "STARS").replace("\n\nclass Order(", "\nSTARS = [MinValueValidator(1), MaxValueValidator(5)]\n\n\nclass Order("))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "iteration: rows of a loop", FLAGGED, limited("    for order in Order.objects.filter(pk=pk):\n        order.stars = request.data.get('stars')  # <-\n        order.save()\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: a format of a text", NOT_FLAGGED, limited("    Order.objects.create(title=request.data.get('title'))\n", LIMITS.replace("CharField(max_length=50)", "CharField(max_length=50, validators=[RegexValidator('^[a-z]+$')])").replace("import MaxV", "import RegexValidator, MaxV"))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: a validator of the digits the column has", NOT_FLAGGED, limited("    Order.objects.create(title='a', stars=request.data.get('stars'))\n", LIMITS.replace("MinValueValidator(1), MaxValueValidator(5)", "DecimalValidator(3, 1)").replace("import MaxV", "import DecimalValidator, MaxV"))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "naming: a function of the project limits a number", FLAGGED, limited("    Order.objects.create(title='a', stars=request.data.get('stars'))  # <-\n", LIMITS.replace("MinValueValidator(1), MaxValueValidator(5)", "known_stars").replace("\n\nclass Order", "\n\ndef known_stars(value):\n    print(value)\n\n\nclass Order"))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "binding: both branches read the same value, one compares it", NOT_FLAGGED, limited(ROW + "    if pk:\n        stars = float(request.data.get('stars'))\n    else:\n        stars = float(request.data.get('stars'))\n    if not 1 <= stars <= 5:\n        return Response(status=400)\n    order.stars = request.data.get('stars')\n" + SAVE)),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: save() writes another value over it", NOT_FLAGGED, limited(ROW + "    order.stars = request.data.get('stars')\n" + SAVE, LIMITS + "\n    def save(self, *args, **kwargs):\n        self.stars = 5\n        super().save(*args, **kwargs)\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: save() works with the value", FLAGGED, limited(ROW + "    order.stars = request.data.get('stars')  # <-\n" + SAVE, LIMITS + "\n    def save(self, *args, **kwargs):\n        self.count = self.stars\n        super().save(*args, **kwargs)\n")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: an address leads to the view", FLAGGED, limited(ROW + "    order.stars = request.data.get('stars')  # <-\n" + SAVE, **addresses("include('shop.urls')"))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: nobody includes the addresses of the view", NOT_FLAGGED, limited(ROW + "    order.stars = request.data.get('stars')\n" + SAVE, **addresses("other"))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: an earlier address is the same", NOT_FLAGGED, limited(ROW + "    order.stars = request.data.get('stars')\n" + SAVE, **addresses("include('shop.urls')", "path('move/<int:pk>/', stats.other), "))),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: the form of the view has the picture", NOT_FLAGGED, form_view("['title', 'photo']")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "receiver: the form of the view does not have the picture", FLAGGED, form_view("['title']", "  # <-")),
    Form("FRAMEWORK_IGNORES/validators-not-run", "async: asave", FLAGGED, limited(
        "", after="\n\nasync def rate_later(request, pk):\n    order = await Order.objects.aget(pk=pk)\n    order.stars = request.POST.get('stars')  # <-\n    await order.asave()\n")),
]

AXES = {
    "FRAMEWORK_IGNORES/event-with-lifespan": {
        "naming": "n/a: a name of the framework decides",
        "iteration": "n/a: stands outside of loops",
        "binding": "n/a: the project model finds the object",
        "strings": "n/a: no text decides",
        "async": "n/a: no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "FRAMEWORK_IGNORES/declared-read-only": {
        "iteration": "n/a: stands outside of loops",
        "strings": "n/a: no text decides",
        "wrapping": "n/a: a decorator changes nothing",
        "async": "n/a: no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "FRAMEWORK_IGNORES/declared-kwargs": {
        "receiver": "n/a: the framework calls it, no receiver",
        "iteration": "n/a: stands outside of loops",
        "binding": "n/a: the project model finds the object",
        "strings": "n/a: no text decides",
        "wrapping": "n/a: a decorator changes nothing",
        "async": "n/a: no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "FRAMEWORK_IGNORES/serializer-option": {
        "arguments": "n/a: no argument decides",
        "iteration": "n/a: stands outside of loops",
        "strings": "n/a: no text decides",
        "wrapping": "n/a: a decorator changes nothing",
        "async": "n/a: no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "FRAMEWORK_IGNORES/old-model-config": {
        "binding": "n/a: the project model finds the object",
        "strings": "n/a: no text decides",
        "wrapping": "n/a: a decorator changes nothing",
        "async": "n/a: no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "FRAMEWORK_IGNORES/old-setting": {
        "naming": "n/a: a name of the framework decides",
        "iteration": "n/a: stands outside of loops",
        "strings": "n/a: no text decides",
        "wrapping": "n/a: a decorator changes nothing",
        "async": "n/a: no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "FRAMEWORK_IGNORES/delete-view": {
        "binding": "n/a: the project model finds the object",
        "strings": "n/a: no text decides",
        "async": "n/a: no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "FRAMEWORK_IGNORES/choices-not-checked": {
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
    "FRAMEWORK_IGNORES/validators-not-run": {
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python only",
    },
}
