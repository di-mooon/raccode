"""Forms of the VALIDATOR_CHECKS_NOTHING sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked
# <- is reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/serializers.py",)

FORMS = [
    Form("VALIDATOR_CHECKS_NOTHING/returns-input-only", "naming: validate_<field> of a serializer returns the value", FLAGGED, '''
from rest_framework import serializers


class UserSerializer(serializers.Serializer):
    def validate_app_password(self, value):  # <-
        return value
'''),
    Form("VALIDATOR_CHECKS_NOTHING/returns-input-only", "wrapping: pydantic root_validator(pre=False) returns values", FLAGGED, '''
from pydantic import BaseModel, root_validator


class Alert(BaseModel):
    @root_validator(pre=False)
    def validate_status(cls, values):  # <-
        return values
'''),
    Form("VALIDATOR_CHECKS_NOTHING/returns-input-only", "arguments: module check_ function returns its converted input", FLAGGED, '''
def check_port(port):  # <-
    return int(port)
''', "app/checks.py"),
    Form("VALIDATOR_CHECKS_NOTHING/returns-input-only", "wrapping: pydantic field_validator(mode='before') shapes the input", NOT_FLAGGED, '''
from pydantic import BaseModel, field_validator


class Recipe(BaseModel):
    @field_validator("yield_text", mode="before")
    def validate_yield(cls, value):  # <-
        return str(value)
'''),
    Form("VALIDATOR_CHECKS_NOTHING/returns-input-only", "receiver: method of a fake driver", NOT_FLAGGED, '''
class FakeDriver:
    def check_can_send_parcel_source(self, context, data):  # <-
        return data
''', "app/drivers.py"),
    Form("VALIDATOR_CHECKS_NOTHING/returns-input-only", "strings: a comment says the check is disabled on purpose", NOT_FLAGGED, '''
class Merger:
    def _check_distance(self, item, clusters):  # <-
        return  # disabled, need to clarify how to compare merged instances
''', "app/merge.py"),
    Form("VALIDATOR_CHECKS_NOTHING/returns-input-only", "binding: documented hook of a mixin plugins override", NOT_FLAGGED, '''
class ValidationMixin:
    def validate_order_deletion(self, instance):  # <-
        """Run before a model is deleted; a plugin overrides it and raises to refuse."""
        return
''', "app/mixins.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "binding: function passed in validators=[...] never raises", FLAGGED, '''
from django.db import models


def validate_slug(value):  # <-
    value = value
    return None


class Page(models.Model):
    slug = models.CharField(max_length=20, validators=[validate_slug])
''', "app/models.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "iteration: module validator returns None for a value it refuses (startswith)", NOT_FLAGGED, '''
BASE_URL = "https://x"


def validate_shop_domain(url):  # <-
    if url is None:
        return None
    if not url.startswith(BASE_URL):
        return None
    return url
''', "app/validate.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "arguments: module validator collects errors in a parameter list", NOT_FLAGGED, '''
def _validate_price_default(field, errors):  # <-
    default = field.get("default")
    errors.append("default of {} must be text".format(default))
''', "app/credentials.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "receiver: module validator returns isinstance(...)", NOT_FLAGGED, '''
def _validate_output(output):  # <-
    return isinstance(output, dict)
''', "app/post.py"),
    Form("VALIDATOR_CHECKS_NOTHING/hook-never-raises", "naming: Form.clean fills a value and never raises", FLAGGED, '''
from django import forms


class RangeForm(forms.Form):
    start = forms.IntegerField()
    end = forms.IntegerField()

    def clean(self):  # <-
        self.cleaned_data["end"] = self.cleaned_data.get("end") or self.cleaned_data.get("start")
        return self.cleaned_data
''', "app/forms.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "wrapping: a decorator whose wrapper raises", NOT_FLAGGED, '''
import functools


def validate_shelf_status(func):  # <-
    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except OSError as error:
            raise ValueError(str(error))
    return wrapper
''', "app/storage_a.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "binding: return functools.wraps(func)(wrapper)",
         NOT_FLAGGED, '''
import functools


def validate_access(func):  # <-
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            raise PermissionError("staff only")
        return func(request, *args, **kwargs)
    return functools.wraps(func)(wrapper)
''', "app/storage_b.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "strings: a comment says it is kept for old migrations",
         NOT_FLAGGED, '''
def validate_color(value):  # <-
    pass  # kept for old migrations that import it
''', "app/validators_c.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "strings: a docstring says it is a placeholder for migrations",
         NOT_FLAGGED, '''
def validate_shelf_name(value):  # <-
    """Placeholder for legacy function used in migrations."""
''', "app/validators_a.py"),
    Form("VALIDATOR_CHECKS_NOTHING/validator-never-raises", "strings: a docstring that only names the check", FLAGGED, '''
def validate_shelf_name(value):  # <-
    """Check the name of a tree node."""
''', "app/validators_b.py"),
    Form("VALIDATOR_CHECKS_NOTHING/hook-never-raises", "receiver: clean_<field> looks the chosen key up in a mapping",
         NOT_FLAGGED, '''
from django import forms


class UserForm(forms.Form):
    group = forms.ChoiceField()

    def clean_group(self):  # <-
        data = self.cleaned_data["group"]
        return self.groups_dict[data]
''', "app/forms_a.py"),
    Form("VALIDATOR_CHECKS_NOTHING/hook-never-raises", "receiver: clean_<field> returns cleaned_data of the field", FLAGGED,
         '''
from django import forms


class EmailForm(forms.Form):
    email = forms.EmailField()

    def clean_email(self):  # <-
        return self.cleaned_data["email"]
''', "app/forms_b.py"),
    Form("VALIDATOR_CHECKS_NOTHING/hook-never-raises", "strings: clean_<field> normalises the text (strip, upper)", NOT_FLAGGED, '''
from django import forms


class VoucherForm(forms.Form):
    code = forms.CharField()

    def clean_code(self):  # <-
        return self.cleaned_data["code"].strip().upper()
''', "app/forms.py"),
    Form("VALIDATOR_CHECKS_NOTHING/hook-never-raises", "wrapping: @property named clean_repo", NOT_FLAGGED, '''
class Project:
    @property
    def clean_repo(self):  # <-
        return self.repo.replace("http://", "https://")
''', "app/models.py"),
]

ROW_AXES = {
    "naming": "n/a: the types of the rows decide, not names",
    "receiver": "n/a: the row is known by its model",
    "iteration": "n/a: a loop is the same form",
    "binding": "n/a: the flow of the function follows the variables",
    "strings": "n/a: no text decides the form",
    "wrapping": "n/a: a call around it does not change the write",
    "async": "n/a: the async ORM has the same calls with an a in front",
    "py2": "n/a: the project model reads Python 3 only",
    "js": "n/a: Python only",
}
AXES = {
    "VALIDATOR_CHECKS_NOTHING/unique-check-off": ROW_AXES,
    "VALIDATOR_CHECKS_NOTHING/returns-input-only": {
        "iteration": "n/a: the body has no loop by definition (only returns)",
        "strings": "n/a: the strings axis is the disabled comment (negative form)",
        "async": "n/a: validators are sync hooks",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "VALIDATOR_CHECKS_NOTHING/validator-never-raises": {
        "naming": "n/a: the function is found by validators=[...] or a validate_ name, both in the forms",
        "strings": "n/a: no strings decide the form",
        "wrapping": "n/a: decorators are the hook sub-rule",
        "async": "n/a: validators are sync",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "VALIDATOR_CHECKS_NOTHING/hook-never-raises": {
        "receiver": "n/a: the class is the receiver; Form, Serializer and Model hooks are one helper",
        "arguments": "n/a: clean_<field>(self) has no arguments; with arguments it is a helper (skipped)",
        "iteration": "n/a: a loop of the body is the same form",
        "binding": "n/a: hooks are bound by their name",
        "async": "n/a: validators are sync",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}


# ---------- a form that switches the unique checks off ----------
UNIQUE_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n", "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n",
    "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    number = models.CharField(max_length=9, unique=True)\n    title = models.CharField(max_length=9)\n",
}


UNIQUE_SAVES = "def add(request):\n    form = OrderForm(request.POST)\n    if form.is_valid():\n        form.save()\n    return HttpResponse()\n"
UNIQUE_READS = "def add(request):\n    form = OrderForm(request.POST)\n    form.is_valid()\n    return HttpResponse(form.cleaned_data['title'])\n"
UNIQUE_CLASS = "class Add(CreateView):\n    model = Order\n    form_class = OrderForm\n"
UNIQUE_CATCHES = "def add(request):\n    form = OrderForm(request.POST)\n    try:\n        form.save()\n    except Exception as error:\n        print(error)\n    return HttpResponse()\n"


def order_form(*lines, fields="['number', 'title']", view=UNIQUE_SAVES):
    head = "from django.http import HttpResponse\nfrom django.views.generic import CreateView\n\nfrom shop.forms import OrderForm\nfrom shop.models import Order\n\n\n"
    return {**UNIQUE_FILES, "shop/views.py": head + view, "shop/forms.py": "from django import forms\n\nfrom shop.models import Order\n\n\nclass OrderForm(forms.ModelForm):\n    class Meta:\n        model = Order\n        fields = "
            + fields + "\n\n    def clean(self):  # <-\n" + "".join("        " + line + "\n" for line in lines)}


FORMS += [
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: clean() without the parent", FLAGGED, order_form(
        "if not self.cleaned_data.get('title'):", "    raise forms.ValidationError('x')", "return self.cleaned_data")),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: all fields", FLAGGED, order_form("return self.cleaned_data", fields="'__all__'")),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: a class view saves the form", FLAGGED, order_form("return self.cleaned_data", view=UNIQUE_CLASS)),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "naming: the form has another name in the view", FLAGGED, order_form("return self.cleaned_data", view=UNIQUE_SAVES.replace("    form", "    entry").replace("if form", "if entry"))),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: the view only reads the answers", NOT_FLAGGED, order_form("return self.cleaned_data", view=UNIQUE_READS)),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: the view catches the error of the database", NOT_FLAGGED, order_form("return self.cleaned_data", view=UNIQUE_CATCHES)),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: the parent is called", NOT_FLAGGED, order_form("data = super().clean()", "return data")),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: the parent is called by its name", NOT_FLAGGED, order_form("return forms.ModelForm.clean(self)")),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: the unique field is not in the form", NOT_FLAGGED, order_form("return self.cleaned_data", fields="['title']")),
    Form("VALIDATOR_CHECKS_NOTHING/unique-check-off", "arguments: the form asks the database itself", NOT_FLAGGED, order_form(
        "if Order.objects.filter(number=self.cleaned_data['number']).exists():", "    raise forms.ValidationError('x')", "return self.cleaned_data")),
]
