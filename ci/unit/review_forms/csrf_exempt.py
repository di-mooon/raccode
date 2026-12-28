"""Forms of CSRF_EXEMPT sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

SUPPORT_FILES = {"shop/__init__.py": ""}
VIEWS = "shop/views_{n}.py"
HEAD = ("from django.http import HttpResponse\nfrom django.views.decorators.csrf import csrf_exempt\n"
        "from django.views.decorators.http import require_POST\n\n\n")

FORMS = [
    Form("CSRF_EXEMPT/exempt-view", "naming: @csrf_exempt on a view that writes for the user", FLAGGED, HEAD +
         "@csrf_exempt  # <-\ndef update_profile(request):\n    request.user.first_name = request.POST['name']\n"
         "    request.user.save()\n    return HttpResponse('ok')\n", VIEWS),
    Form("CSRF_EXEMPT/exempt-view", "receiver: module attribute csrf.csrf_exempt", FLAGGED,
         "from django.http import HttpResponse\nfrom django.views.decorators import csrf\n\n\n"
         "@csrf.csrf_exempt  # <-\ndef delete_account(request):\n    request.user.delete()\n"
         "    return HttpResponse('ok')\n", VIEWS),
    Form("CSRF_EXEMPT/exempt-view", "wrapping: with require_POST", FLAGGED, HEAD +
         "@csrf_exempt  # <-\n@require_POST\ndef change_email(request):\n    request.user.email = request.POST['email']\n"
         "    request.user.save()\n    return HttpResponse('ok')\n", VIEWS),
    Form("CSRF_EXEMPT/exempt-view", "naming: webhook that reads the raw body", NOT_FLAGGED,
         "import json\n" + HEAD + "@csrf_exempt\n@require_POST\ndef webhook(request):\n"
         "    event = json.loads(request.body)\n    request.session['last'] = event['id']\n    return HttpResponse('ok')\n",
         VIEWS),
    Form("CSRF_EXEMPT/exempt-view", "binding: OAuth callback of social auth", NOT_FLAGGED,
         "from social_django.utils import psa\nfrom social_core.actions import do_complete\n" + HEAD +
         "@csrf_exempt\n@psa('social:complete')\ndef complete(request, backend):\n"
         "    return do_complete(request.backend, None, user=request.user)\n", VIEWS),
    Form("CSRF_EXEMPT/exempt-view", "arguments: view answering GET only", NOT_FLAGGED,
         "from django.views.decorators.http import require_GET\n" + HEAD +
         "@csrf_exempt\n@require_GET\ndef status(request):\n    return HttpResponse(request.user.username)\n", VIEWS),
    Form("CSRF_EXEMPT/exempt-view", "receiver: no cookie session (API key header)", NOT_FLAGGED, HEAD +
         "@csrf_exempt\ndef ping(request, uuid):\n    key = request.headers.get('X-Api-Key')\n"
         "    return HttpResponse(key is not None)\n", VIEWS),
    Form("CSRF_EXEMPT/exempt-view", "strings: signed link", NOT_FLAGGED,
         "from django.core import signing\n" + HEAD + "@csrf_exempt\ndef unsubscribe(request, token):\n"
         "    username = signing.loads(token)\n    return HttpResponse(username)\n",
         VIEWS),
]

AXES = {
    "CSRF_EXEMPT/exempt-view": {
        "iteration": "n/a: a decorator has no loop form",
        "async": "n/a: an async view takes the same decorator; the decorator is checked by name",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django views only",
    },
}
