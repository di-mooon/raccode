"""Forms of MASS_ASSIGNMENT sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.conf import settings
from django.db import models


class Note(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    text = models.TextField()
'''
SCHEMAS = '''from pydantic import BaseModel, ConfigDict


class Request(BaseModel):
    page: int = 1


class NoteRequest(Request):
    text: str


class OpenRequest(Request):
    model_config = ConfigDict(extra="allow")
'''
SUPPORT_FILES = {"notes/__init__.py": "", "notes/models.py": MODELS, "notes/schemas.py": SCHEMAS}
HEAD = "from notes.models import Note\n\n\n"

FORMS = [
    Form("MASS_ASSIGNMENT/request-data-kwargs", "naming: create(**request.data)", FLAGGED, HEAD +
         "def add(request):\n    return Note.objects.create(**request.data)  # <-\n", "notes/views.py"),
    Form("MASS_ASSIGNMENT/request-data-kwargs", "receiver: model class", FLAGGED, HEAD +
         "def add(request):\n    return Note(**request.POST)  # <-\n", "notes/views.py"),
    Form("MASS_ASSIGNMENT/request-data-kwargs", "receiver: a pydantic model checks what it is given", NOT_FLAGGED,
         "from notes.schemas import NoteRequest\n\n\ndef add(request):\n    return NoteRequest(**request.data).text\n", "notes/views.py"),
    Form("MASS_ASSIGNMENT/request-data-kwargs", "receiver: a pydantic model through its module", NOT_FLAGGED,
         "from notes import schemas\n\n\ndef add(request):\n    return schemas.NoteRequest(**request.data).text\n", "notes/views.py"),
    Form("MASS_ASSIGNMENT/request-data-kwargs", "receiver: a pydantic model declared in the view", NOT_FLAGGED,
         "from pydantic import BaseModel\n\n\nclass NoteView:\n    class Request(BaseModel):\n        text: str\n\n    def add(self, request):\n        return self.Request(**request.data).text\n",
         "notes/views.py"),
    Form("MASS_ASSIGNMENT/request-data-kwargs", "receiver: a pydantic model that keeps every name", FLAGGED,
         "from notes.schemas import OpenRequest\n\n\ndef add(request):\n    return OpenRequest(**request.data)  # <-\n", "notes/views.py"),
    Form("MASS_ASSIGNMENT/request-data-kwargs", "receiver: a class of a library nobody knows", FLAGGED,
         "from payments import Order\n\n\ndef add(request):\n    return Order(**request.data)  # <-\n", "notes/views.py"),
    Form("MASS_ASSIGNMENT/request-data-kwargs", "arguments: validated_data", NOT_FLAGGED, HEAD +
         "def add(serializer):\n    return Note.objects.create(**serializer.validated_data)\n", "notes/views.py"),
    Form("MASS_ASSIGNMENT/setattr-every-field", "iteration: items() of request.data", FLAGGED, HEAD +
         "def edit(request, note):\n    for key, value in request.data.items():\n"
         "        setattr(note, key, value)  # <-\n    note.save()\n", "notes/views.py"),
    Form("MASS_ASSIGNMENT/setattr-every-field", "wrapping: literal allow-list", NOT_FLAGGED, HEAD +
         "EDITABLE = ('text',)\n\n\ndef edit(request, note):\n    for key, value in request.data.items():\n"
         "        if key in EDITABLE:\n            setattr(note, key, value)\n    note.save()\n", "notes/views.py"),
]

AXES = {
    "MASS_ASSIGNMENT/request-data-kwargs": {
        "iteration": "n/a: one call, no loop",
        "binding": "n/a: data = request.data; create(**data) is not followed (an alias of the request is rare)",
        "strings": "n/a: no text is built",
        "wrapping": "n/a: the call is the form; a wrapper does not change it",
        "async": "n/a: the same call form in async views",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django is Python only",
    },
    "MASS_ASSIGNMENT/setattr-every-field": {
        "naming": "n/a: setattr is the only name",
        "receiver": "n/a: any object is the receiver",
        "arguments": "n/a: setattr takes three positional arguments",
        "binding": "n/a: the loop target names are the binding",
        "strings": "n/a: no text is built",
        "async": "n/a: the same loop in async code",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django is Python only",
    },
}
