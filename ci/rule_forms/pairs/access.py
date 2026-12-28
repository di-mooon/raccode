"""Rules about rights and about data that comes from outside."""
from rule_forms.pairs import harmless, harmless_places, repaired, rule

MODELS = '''from django.conf import settings
from django.db import models


class Note(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notes")
    title = models.CharField(max_length=100)
    text = models.TextField()
    api_token = models.CharField(max_length=40)


class Country(models.Model):
    code = models.CharField(max_length=2, primary_key=True)
    name = models.CharField(max_length=50)
'''
OTHER_VIEWS = '''from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from notes.models import Note
from notes.serializers import NoteSerializer


class MyNotes(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Note.objects.all()
    serializer_class = NoteSerializer

    def get_queryset(self):
        return Note.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


def my_titles(request):
    return [note.title for note in Note.objects.filter(user=request.user)]


def my_last(request):
    return Note.objects.filter(user=request.user).last()
'''
SERIALIZERS = '''from rest_framework import serializers

from notes.models import Note


class NoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Note
        fields = ["id", "title", "text"]
'''
NOTES = {"notes/__init__.py": "", "notes/models.py": MODELS, "notes/serializers.py": SERIALIZERS, "notes/my_views.py": OTHER_VIEWS}

rule("OBJECT_NOT_FILTERED", "notes/views.py", '''from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from notes.models import Note


class NoteView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        note = Note.objects.get(pk=pk)  # <-
        return Response({"title": note.title})
''', NOTES)
repaired("the owner in the lookup", ("get(pk=pk)", "get(pk=pk, user=request.user)"))
repaired("the owner by its id", ("get(pk=pk)", "filter(user_id=request.user.pk).get(pk=pk)"))
repaired("from the user's own rows", ("Note.objects.get(pk=pk)", "request.user.notes.get(pk=pk)"))
repaired("the owner compared, 403", ("        return Response(", "        if note.user != request.user:\n            raise PermissionDenied\n        return Response("), ("from rest_framework.permissions", "from django.core.exceptions import PermissionDenied\nfrom rest_framework.permissions"))
repaired("check_object_permissions with a permission of the project", ("        return Response(", "        self.check_object_permissions(request, note)\n        return Response("), ("[IsAuthenticated]", "[IsOwner]"), ("from rest_framework.permissions import IsAuthenticated", "from notes.permissions import IsOwner"),
         {"notes/permissions.py": "from rest_framework.permissions import BasePermission\n\n\nclass IsOwner(BasePermission):\n    def has_object_permission(self, request, view, note):\n        return note.user_id == request.user.pk\n"})
repaired("a method of the manager keeps the rows", ("Note.objects.get(pk=pk)", "Note.objects.of(request.user).get(pk=pk)"), {"notes/models.py": MODELS.replace("class Note(", "class NoteManager(models.Manager):\n    def of(self, user):\n        return self.filter(user=user)\n\n\nclass Note(").replace("    api_token", "    objects = NoteManager()\n    api_token")})
repaired("a base view keeps the rows", ("(APIView)", "(OwnRows)"), ("Note.objects.get(pk=pk)", "self.rows(Note).get(pk=pk)"), ("from rest_framework.views import APIView\n", ""), ("from notes.models import Note\n", "from notes.base import OwnRows\nfrom notes.models import Note\n"),
         {"notes/base.py": "from rest_framework.views import APIView\n\n\nclass OwnRows(APIView):\n    def rows(self, model):\n        return model.objects.filter(user=self.request.user)\n"})
repaired("a check in dispatch", ("    def get(", "    def dispatch(self, request, *args, **kwargs):\n        if not Note.objects.filter(pk=kwargs[\"pk\"], user=request.user).exists():\n            raise Http404\n        return super().dispatch(request, *args, **kwargs)\n\n    def get("), ("from rest_framework.permissions", "from django.http import Http404\nfrom rest_framework.permissions"))
repaired("only staff may call it", ("IsAuthenticated", "IsAdminUser"))
repaired("a decorator of the project checks the owner", ("    def get(", "    @own_note\n    def get("), ("from notes.models", "from notes.guards import own_note\nfrom notes.models"),
         {"notes/guards.py": "from functools import wraps\n\nfrom django.core.exceptions import PermissionDenied\n\nfrom notes.models import Note\n\n\ndef own_note(view):\n    @wraps(view)\n    def checked(self, request, pk):\n        if not Note.objects.filter(pk=pk, user=request.user).exists():\n            raise PermissionDenied\n        return view(self, request, pk)\n    return checked\n"})
harmless("a table without an owner", ("Note.objects", "Country.objects"), ("import Note", "import Country"), ("note.title", "note.name"))
harmless_places("test", "command", "script", "generated")

rule("QUERYSET_NOT_FILTERED", "notes/views.py", '''from rest_framework import generics
from rest_framework.permissions import IsAuthenticated

from notes.models import Note
from notes.serializers import NoteSerializer


class NoteList(generics.ListAPIView):
    permission_classes = [IsAuthenticated]
    queryset = Note.objects.all()  # <-
    serializer_class = NoteSerializer
''', NOTES)
repaired("get_queryset by the user", ("    serializer_class = NoteSerializer\n", "    serializer_class = NoteSerializer\n\n    def get_queryset(self):\n        return super().get_queryset().filter(user=self.request.user)\n"))
repaired("get_queryset from the user", ("    serializer_class = NoteSerializer\n", "    serializer_class = NoteSerializer\n\n    def get_queryset(self):\n        return self.request.user.notes.all()\n"))
repaired("a mixin keeps the rows", ("(generics.ListAPIView)", "(OwnRows, generics.ListAPIView)"), ("from notes.models", "from notes.mixins import OwnRows\nfrom notes.models"), {"notes/mixins.py": "class OwnRows:\n    def get_queryset(self):\n        return super().get_queryset().filter(user=self.request.user)\n"})
repaired("a filter backend of the project", ("    serializer_class", "    filter_backends = [OwnRowsFilter]\n    serializer_class"), ("from notes.models", "from notes.filters import OwnRowsFilter\nfrom notes.models"), {"notes/filters.py": "from rest_framework.filters import BaseFilterBackend\n\n\nclass OwnRowsFilter(BaseFilterBackend):\n    def filter_queryset(self, request, queryset, view):\n        return queryset.filter(user=request.user)\n"})
repaired("filter_queryset of the view", ("    serializer_class = NoteSerializer\n", "    serializer_class = NoteSerializer\n\n    def filter_queryset(self, queryset):\n        return super().filter_queryset(queryset).filter(user=self.request.user)\n"))
repaired("only staff may call it", ("IsAuthenticated", "IsAdminUser"))
harmless("a table without an owner", ("Note.objects", "Country.objects"), ("import Note\n", "import Country\n"))
harmless_places("test", "generated")

rule("WRITABLE_OWNER", "notes/forms.py", '''from django import forms

from notes.models import Note


class NoteForm(forms.ModelForm):
    class Meta:
        model = Note
        fields = ["text", "user"]  # <-
''', dict(NOTES, **{"notes/views.py": '''from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from notes.forms import NoteForm


@login_required
def add(request):
    form = NoteForm(request.POST or None)
    if form.is_valid():
        form.save()
        return redirect("/")
    return render(request, "add.html", {"form": form})
'''}))
VIEW = '''from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from notes.forms import NoteForm


{decorator}
def add(request):
    form = NoteForm({given})
    if form.is_valid():
{save}
        return redirect("/")
    return render(request, "add.html", {{"form": form}})
'''
repaired("the owner is no field, the view sets it", ("[\"text\", \"user\"]", "[\"text\"]"), {"notes/views.py": VIEW.format(decorator="@login_required", given="request.POST or None", save="        note = form.save(commit=False)\n        note.user = request.user\n        note.save()")})
repaired("a check of the field in the form", ("        fields = [\"text\", \"user\"]\n", "        fields = [\"text\", \"user\"]\n\n    def __init__(self, *args, asker, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.asker = asker\n\n    def clean_user(self):\n        if self.cleaned_data[\"user\"] != self.asker:\n            raise forms.ValidationError(\"not you\")\n        return self.asker\n"), {"notes/views.py": VIEW.format(decorator="@login_required", given="request.POST or None, asker=request.user", save="        form.save()")})
repaired("the view replaces the owner before it saves", {"notes/views.py": VIEW.format(decorator="@login_required", given="request.POST or None", save="        note = form.save(commit=False)\n        note.user = request.user\n        note.save()")})
repaired("the choices are the user alone", ("        fields = [\"text\", \"user\"]\n", "        fields = [\"text\", \"user\"]\n\n    def __init__(self, *args, asker, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.fields[\"user\"].queryset = type(asker).objects.filter(pk=asker.pk)\n"), {"notes/views.py": VIEW.format(decorator="@login_required", given="request.POST or None, asker=request.user", save="        form.save()")})
repaired("the field is disabled", ("        fields = [\"text\", \"user\"]\n", "        fields = [\"text\", \"user\"]\n\n    def __init__(self, *args, **kwargs):\n        super().__init__(*args, **kwargs)\n        self.fields[\"user\"].disabled = True\n"))
repaired("only staff may use the form", {"notes/views.py": VIEW.format(decorator="@staff_member_required", given="request.POST or None", save="        form.save()").replace("from django.contrib.auth.decorators import login_required", "from django.contrib.admin.views.decorators import staff_member_required")})
harmless("the form of the admin", {"notes/views.py": "", "notes/admin.py": "from django.contrib import admin\n\nfrom notes.forms import NoteForm\nfrom notes.models import Note\n\n\n@admin.register(Note)\nclass NoteAdmin(admin.ModelAdmin):\n    form = NoteForm\n"})
harmless_places("test", "generated")

rule("ALL_FIELDS", "notes/serializers.py", '''from rest_framework import serializers

from notes.models import Note


class NoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Note
        fields = "__all__"  # <-
''', dict(NOTES, **{"notes/views.py": '''from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from notes.models import Note
from notes.serializers import NoteSerializer


class NoteViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    queryset = Note.objects.all()
    serializer_class = NoteSerializer
'''}))
repaired("a list of fields", ("\"__all__\"", "[\"id\", \"title\", \"text\"]"))
repaired("the names in a constant", ("\"__all__\"", "PUBLIC"), ("class NoteSerializer", "PUBLIC = (\"id\", \"title\", \"text\")\n\n\nclass NoteSerializer"))
repaired("exclude names the dangerous ones", ("fields = \"__all__\"", "exclude = [\"user\", \"api_token\"]"))
repaired("the list comes from a base Meta", ("    class Meta:", "    class Meta(ListedMeta):"), ("        fields = \"__all__\"\n", ""), ("class NoteSerializer", "class ListedMeta:\n    fields = [\"id\", \"title\"]\n\n\nclass NoteSerializer"))
repaired("the dangerous ones are read only and not shown", ("    class Meta:", "    api_token = serializers.CharField(write_only=True)\n\n    class Meta:"), ("        fields = \"__all__\"\n", "        fields = \"__all__\"\n        read_only_fields = [\"user\"]\n"))
harmless("a table without an owner and without secrets", ("model = Note", "model = Country"), ("import Note", "import Country"))
harmless_places("test", "generated")

rule("ALLOW_ANY", "notes/views.py", '''from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from notes.models import Note


class NoteView(APIView):
    permission_classes = [AllowAny]  # <-

    def get(self, request, pk):
        return Response({"text": Note.objects.get(pk=pk).text})
''', NOTES)
repaired("a user is asked for", ("AllowAny", "IsAuthenticated"))
repaired("no word of its own: the default of the settings", ("    permission_classes = [AllowAny]\n\n", ""), ("from rest_framework.permissions import AllowAny\n", ""), {"config/settings.py": "REST_FRAMEWORK = {\"DEFAULT_PERMISSION_CLASSES\": [\"rest_framework.permissions.IsAuthenticated\"]}\n"})
repaired("open only for reading the public rows", ("get(pk=pk).text", "get(pk=pk, is_public=True).text"), {"notes/models.py": MODELS.replace("    text = models.TextField()\n", "    text = models.TextField()\n    is_public = models.BooleanField(default=False)\n")})
repaired("a permission of the project", ("[AllowAny]", "[IsOwner]"), ("from rest_framework.permissions import AllowAny\n", ""), ("from notes.models", "from notes.permissions import IsOwner\nfrom notes.models"), {"notes/permissions.py": "from rest_framework.permissions import BasePermission\n\n\nclass IsOwner(BasePermission):\n    def has_permission(self, request, view):\n        return request.user.is_authenticated\n"})
repaired("a signature of the caller is checked", ("        return Response(", "        if not hmac.compare_digest(request.headers[\"X-Signature\"], sign(pk)):\n            raise PermissionDenied\n        return Response("), ("from rest_framework.permissions", "import hmac\n\nfrom django.core.exceptions import PermissionDenied\nfrom rest_framework.permissions"), ("from notes.models", "from notes.signing import sign\nfrom notes.models"),
         {"notes/signing.py": "import hashlib\nimport hmac\n\nfrom django.conf import settings\n\n\ndef sign(pk):\n    return hmac.new(settings.SECRET_KEY.encode(), str(pk).encode(), hashlib.sha256).hexdigest()\n"})
harmless("a list of countries", ("Note.objects.get(pk=pk).text", "Country.objects.get(pk=pk).name"), ("import Note", "import Country"))
harmless_places("test", "generated")

rule("CSRF_EXEMPT", "notes/views.py", '''from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt


@csrf_exempt  # <-
def delete_account(request):
    request.user.delete()
    return HttpResponse("ok")
''', NOTES)
repaired("the exemption is gone", ("@csrf_exempt\n", ""), ("from django.views.decorators.csrf import csrf_exempt\n", ""))
repaired("csrf_protect", ("csrf_exempt", "csrf_protect"))
repaired("a signature instead of the cookie", ("    request.user.delete()\n", "    if not hmac.compare_digest(request.headers[\"X-Signature\"], hmac.new(KEY, request.body, \"sha256\").hexdigest()):\n        return HttpResponse(status=403)\n    Note.objects.filter(pk=request.GET[\"note\"]).delete()\n"), ("from django.http", "import hmac\nimport os\n\nfrom django.http"), ("@csrf_exempt", "KEY = os.environb[b\"HOOK_KEY\"]\n\n\n@csrf_exempt"), ("import csrf_exempt\n", "import csrf_exempt\n\nfrom notes.models import Note\n"))
repaired("a token in the header names the user", ("    request.user.delete()\n", "    user = user_of_token(request.headers.get(\"Authorization\", \"\"))\n    if user is None:\n        return HttpResponse(status=401)\n    user.delete()\n"), ("import csrf_exempt\n", "import csrf_exempt\n\nfrom notes.tokens import user_of_token\n"), {"notes/tokens.py": "from rest_framework.authtoken.models import Token\n\n\ndef user_of_token(header):\n    token = Token.objects.filter(key=header.removeprefix(\"Token \")).first()\n    return token.user if token else None\n"})
repaired("only a read", ("    request.user.delete()\n    return HttpResponse(\"ok\")", "    return HttpResponse(\"alive\")"))
harmless_places("test", "generated")

rule("MASS_ASSIGNMENT", "notes/views.py", '''from notes.models import Note


def add(request):
    note = Note.objects.create(**request.POST.dict())  # <-
    return note.pk
''', NOTES)
repaired("the fields by name", ("**request.POST.dict()", "title=request.POST[\"title\"], user=request.user"))
repaired("a form cleans them", ("    note = Note.objects.create(**request.POST.dict())", "    form = NoteForm(request.POST)\n    form.is_valid()\n    note = Note.objects.create(user=request.user, **form.cleaned_data)"), ("from notes.models", "from notes.forms import NoteForm\nfrom notes.models"), {"notes/forms.py": "from django import forms\n\n\nclass NoteForm(forms.Form):\n    title = forms.CharField()\n"})
repaired("a dict with keys of its own", ("**request.POST.dict()", "**{name: request.POST[name] for name in (\"title\", \"text\")}, user=request.user"))
repaired("a serializer checks them", ("    note = Note.objects.create(**request.POST.dict())", "    checked = NoteSerializer(data=request.POST)\n    checked.is_valid(raise_exception=True)\n    note = checked.save(user=request.user)"), ("from notes.models import Note\n", "from notes.serializers import NoteSerializer\n"))
repaired("a list of allowed names in a helper", ("**request.POST.dict()", "user=request.user, **allowed(request.POST)"), ("def add", "ALLOWED = {\"title\", \"text\"}\n\n\ndef allowed(data):\n    return {name: value for name, value in data.items() if name in ALLOWED}\n\n\ndef add"))
harmless_places("test", "generated")

rule("LOG_REQUEST_DATA", "notes/views.py", '''import logging

logger = logging.getLogger(__name__)


def sign_in(request):
    logger.info("sign in %s", request.POST)  # <-
    return request.POST["name"]
''', NOTES)
repaired("only the name of the user", (", request.POST)", ", request.user.pk)"))
repaired("only the keys", (", request.POST)", ", sorted(request.POST))"))
repaired("the secrets are masked", (", request.POST)", ", masked(request.POST))"), ("def sign_in", "SECRETS = {\"password\", \"token\"}\n\n\ndef masked(data):\n    return {name: \"***\" if name in SECRETS else \"set\" for name in data}\n\n\ndef sign_in"))
repaired("the number of fields", (", request.POST)", ", len(request.POST))"))
repaired("no log at all", ("    logger.info(\"sign in %s\", request.POST)\n", ""))
harmless("the path of the request", (", request.POST)", ", request.path)"))
harmless_places("test", "generated")

rule("DEBUG_ON", "config/settings.py", '''import os

SECRET_KEY = os.environ["SECRET_KEY"]
DEBUG = True  # <-
ROOT_URLCONF = "config.urls"
''', dict(NOTES, **{"manage.py": "import os\n\nos.environ.setdefault(\"DJANGO_SETTINGS_MODULE\", \"config.settings\")\n"}))
repaired("off", ("DEBUG = True", "DEBUG = False"))
repaired("from the environment", ("DEBUG = True", "DEBUG = os.environ.get(\"DEBUG\") == \"1\""))
repaired("env of django-environ, off by default", ("DEBUG = True", "DEBUG = env.bool(\"DEBUG\", default=False)"), ("import os\n", "import os\n\nimport environ\n\nenv = environ.Env()\n"))
repaired("on only on a developer's machine", ("DEBUG = True", "DEBUG = False\nif os.environ.get(\"STAGE\") == \"dev\":\n    DEBUG = True"))
repaired("a local file that is not in git may switch it on", ("DEBUG = True", "DEBUG = False\ntry:\n    from config.local import *\nexcept ImportError:\n    pass"))
harmless("the settings of a developer", lambda path, text: ("config/settings/dev.py", text))
harmless("the settings of the tests", lambda path, text: ("config/settings/test.py", text))
