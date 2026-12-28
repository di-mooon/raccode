"""Forms of NO_CSRF_TOKEN sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

VIEWS = '''from django.shortcuts import render
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt


@csrf_exempt
def unsubscribe(request, signed_username):
    return render(request, "shop/unsubscribe.html", {})


def profile(request):
    return render(request, "shop/profile.html", {})


class SessionAuth(View):
    @method_decorator(csrf_exempt)
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)
'''
URLS = '''from django.urls import path

from shop import views

urlpatterns = [
    path("auth/", views.SessionAuth.as_view(), name="event.auth"),
    path("profile/", views.profile, name="profile"),
]
'''
SUPPORT_FILES = {"shop/__init__.py": "", "shop/views.py": VIEWS, "shop/urls.py": URLS,
                 "shop/templates/shop/fields.html": "{% csrf_token %}\n<input name=\"title\">\n",
                 "shop/templates/shop/plain.html": "<input name=\"title\">\n"}
TEMPLATE = "shop/templates/shop/page_{n}.html"

FORMS = [
    Form("NO_CSRF_TOKEN/post-form", "naming: method=post", FLAGGED,
         "<form method=\"post\" action=\"/delete/\"> {# <- #}\n  <button>Delete</button>\n</form>\n", TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "strings: method=POST without quotes", FLAGGED,
         "<form action=\"/delete/\" method=POST> {# <- #}\n  <input type=\"submit\">\n</form>\n", TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "arguments: action to a view that checks CSRF", FLAGGED,
         "<form method=\"post\" action=\"{% url 'profile' %}\"> {# <- #}\n  <input name=\"name\">\n</form>\n",
         TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "wrapping: include of a template without the token", FLAGGED,
         "<form method=\"post\" action=\"/save/\"> {# <- #}\n  {% include 'shop/plain.html' %}\n</form>\n", TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "naming: method=get", NOT_FLAGGED,
         "<form method=\"get\" action=\"/search/\">\n  <input name=\"q\">\n</form>\n", TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "wrapping: csrf_token in an included template", NOT_FLAGGED,
         "<form method=\"post\" action=\"/save/\">\n  {% include 'shop/fields.html' with form=form %}\n</form>\n",
         TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "wrapping: crispy form renders the token", NOT_FLAGGED,
         "{% load crispy_forms_tags %}\n<form method=\"post\" action=\"/import/\">\n  {% crispy form %}\n</form>\n",
         TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "arguments: form without fields or buttons", NOT_FLAGGED,
         "<form method=\"post\" action=\".\" class=\"registration\">\n  <p>{% trans \"Your request was received.\" %}"
         "</p>\n</form>\n", TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "receiver: rendered only by a csrf_exempt view", NOT_FLAGGED,
         "<form method=\"post\">\n  <button type=\"submit\">Unsubscribe</button>\n</form>\n",
         "shop/templates/shop/unsubscribe.html"),
    Form("NO_CSRF_TOKEN/post-form", "binding: action URL name of a csrf_exempt view", NOT_FLAGGED,
         "<form action=\"{% url 'event.auth' %}\" method=\"post\">\n  <input type=\"hidden\" name=\"session\">\n"
         "  <button type=\"submit\">Continue</button>\n</form>\n", TEMPLATE),
    Form("NO_CSRF_TOKEN/post-form", "naming: csrf_token in the file", NOT_FLAGGED,
         "<form method=\"post\" action=\"/save/\">\n  {% csrf_token %}\n  <input name=\"title\">\n</form>\n", TEMPLATE),
]

AXES = {
    "NO_CSRF_TOKEN/post-form": {
        "iteration": "n/a: a form inside {% for %} is the same form",
        "async": "n/a: templates have no async form",
        "py2": "n/a: templates are not Python",
        "js": "n/a: a form built by JavaScript is not a Django template",
    },
}
