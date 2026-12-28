"""Forms of the BLOCKING_IN_ASYNC sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker. A code dict
with "__base__" is committed first: the branch changes it to the other files."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)

SUPPORT_FILES = {"accounts/__init__.py": "", "accounts/plain.py": "import secrets\n\n\ndef check_password(text):\n    return secrets.compare_digest(text, PASSWORD)\n"}

FORMS = [
    Form("BLOCKING_IN_ASYNC/sync-orm-call", "receiver: Model.objects.get in async def", FLAGGED, '''
from app.models import User


async def profile(request):
    return User.objects.get(pk=request.user_id)  # <-
'''),
    Form("BLOCKING_IN_ASYNC/sync-orm-call", "binding: row.save() of a row the function loaded", FLAGGED, '''
from app.models import User


async def rename(user_id, name):
    user = await User.objects.aget(pk=user_id)
    user.name = name
    user.save()  # <-
'''),
    Form("BLOCKING_IN_ASYNC/sync-orm-call", "naming: the async API (aget)", NOT_FLAGGED, '''
from app.models import User


async def profile(request):
    return await User.objects.aget(pk=request.user_id)  # <-
'''),
    Form("BLOCKING_IN_ASYNC/sync-orm-call", "wrapping: handed to sync_to_async", NOT_FLAGGED, '''
from asgiref.sync import sync_to_async
from app.models import User


async def profile(request):
    return await sync_to_async(User.objects.get)(pk=request.user_id)  # <-
'''),
    Form("BLOCKING_IN_ASYNC/cpu-heavy-hash", "naming: make_password in async def", FLAGGED, '''
from django.contrib.auth.hashers import make_password


async def register(data):
    return make_password(data["password"])  # <-
'''),
    Form("BLOCKING_IN_ASYNC/cpu-heavy-hash", "wrapping: asyncio.to_thread(make_password, ...)", NOT_FLAGGED, '''
import asyncio
from django.contrib.auth.hashers import make_password


async def register(data):
    return await asyncio.to_thread(make_password, data["password"])  # <-
'''),
    Form("BLOCKING_IN_ASYNC/cpu-heavy-hash", "naming: a function of the project that only compares two texts", NOT_FLAGGED, '''
from accounts.plain import check_password


async def login(form):
    return check_password(form.password)
''', "accounts/login.py"),
    Form("BLOCKING_IN_ASYNC/cpu-heavy-hash", "naming: gensalt only draws random bytes", NOT_FLAGGED, '''
import asyncio

import bcrypt


async def hashed(text):
    salt = bcrypt.gensalt()
    return await asyncio.to_thread(bcrypt.hashpw, text, salt)
''', "accounts/salted.py"),
]

AXES = {
    "BLOCKING_IN_ASYNC/sync-orm-call": {
        "arguments": "n/a: lookup arguments do not change the form",
        "iteration": "n/a: a loop is the same form",
        "strings": "n/a: no strings",
        "async": "n/a: the form is the async def itself",
        "py2": "n/a: async def is Python 3 only",
        "js": "n/a: Python check",
    },
    "BLOCKING_IN_ASYNC/cpu-heavy-hash": {
        "receiver": "n/a: matched by the function name",
        "arguments": "n/a: arguments do not change the form",
        "iteration": "n/a: no loop",
        "binding": "n/a: no binding",
        "strings": "n/a: no strings",
        "async": "n/a: the form is the async def itself",
        "py2": "n/a: async def is Python 3 only",
        "js": "n/a: Python check",
    },
}
