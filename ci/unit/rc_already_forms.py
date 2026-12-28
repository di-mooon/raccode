"""Forms of rules/already_there.py: small projects, `# <-` marks a condition that is decided before the code asks it.
A form without a mark has to stay silent. `# <~` marks a condition the weaker mode (proof "near") may name."""

DECORATORS = '''=== shop/__init__.py
=== shop/decorators.py
import functools

from django.http import JsonResponse


def staff_only(view):
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            return JsonResponse({}, status=403)
        return view(request, *args, **kwargs)
    return wrapper


def staff_only_nested(view):
    def wrapper(*args, **kwargs):
        request = args[0]
        user = request.user
        if user.is_authenticated and user.is_staff:
            return view(*args, **kwargs)
        return JsonResponse({}, status=403)
    return wrapper


def role_required(role):
    def decorator(view):
        @functools.wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.user.role != role:
                return JsonResponse({}, status=403)
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


def staff_or_root(view):
    def wrapper(request, *args, **kwargs):
        if not (request.user.is_staff or request.user.is_superuser):
            return JsonResponse({}, status=403)
        return view(request, *args, **kwargs)
    return wrapper


def staff_when_open(view):
    def wrapper(request, *args, **kwargs):
        if request.method == "POST" and not request.user.is_staff:
            return JsonResponse({}, status=403)
        return view(request, *args, **kwargs)
    return wrapper


def two_ways(view):
    def wrapper(request, *args, **kwargs):
        if request.GET.get("preview"):
            return view(request, *args, **kwargs)
        if not request.user.is_staff:
            return JsonResponse({}, status=403)
        return view(request, *args, **kwargs)
    return wrapper


def maybe_wrapped(view):
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            return JsonResponse({}, status=403)
        return view(request, *args, **kwargs)
    if view.__name__.startswith("public"):
        return view
    return wrapper


def act_as(view):
    def wrapper(request, *args, **kwargs):
        request.user = find_user(request.GET["as"])
        return view(request, *args, **kwargs)
    return wrapper


def quiet(view):
    def wrapper(request, *args, **kwargs):
        return view(request, *args, **kwargs)
    return wrapper


def forgiving(view):
    def wrapper(request, *args, **kwargs):
        try:
            check_staff(request)
        except PermissionError:
            pass
        return view(request, *args, **kwargs)
    return wrapper


def checked(view):
    def wrapper(request, *args, **kwargs):
        check_staff(request)
        return view(request, *args, **kwargs)
    return wrapper


def check_staff(request):
    if not request.user.is_staff:
        raise PermissionError


class Guard:
    def check(self, request):
        if not request.user.is_staff:
            raise PermissionError
'''
VIEW = '''=== shop/views.py
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required, permission_required, user_passes_test
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.http import require_http_methods, require_POST

from shop.decorators import (
    Guard, act_as, check_staff, checked, forgiving, maybe_wrapped, quiet, role_required, staff_only, staff_only_nested, staff_or_root,
    staff_when_open, two_ways,
)
from shop.models import User


'''
REST = '''=== shop/__init__.py
=== manage.py
=== shop/settings.py
INSTALLED_APPS = ["shop"]
REST_FRAMEWORK = {"DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"]}
=== shop/permissions.py
from rest_framework.permissions import BasePermission


class IsManager(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user.is_authenticated and request.user.is_manager)


class IsManagerLong(BasePermission):
    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        if request.method == "OPTIONS":
            return False
        return request.user.is_manager


class IsManagerOrRead(BasePermission):
    def has_permission(self, request, view):
        if request.method == "GET":
            return True
        return request.user.is_manager
=== shop/views.py
from rest_framework import viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.permissions import IsManager, IsManagerLong, IsManagerOrRead


'''
DENY = "return JsonResponse({}, status=403)"
MIDDLEWARE = '''=== shop/settings.py
INSTALLED_APPS = ["shop"]
ROOT_URLCONF = "shop.urls"
MIDDLEWARE = [{}]
=== shop/guard.py
from django.http import JsonResponse


class StaffOnly:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.user.is_staff:
            return JsonResponse({{}}, status=403)
        return self.get_response(request)


class SomePaths:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/staff") and not request.user.is_staff:
            return JsonResponse({{}}, status=403)
        return self.get_response(request)
=== shop/urls.py
from django.urls import path

from shop import views

urlpatterns = [path("pay/<int:pk>", views.pay), path("enter", views.enter)]
=== shop/views.py
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, JsonResponse

'''

FORMS = [
    ("decorator of the project, the same check", DECORATORS + VIEW + '''
@staff_only
def pay(request, pk):
    if not request.user.is_staff:  # <-
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("another name of the parameter, a name for the user", DECORATORS + VIEW + '''
@staff_only
def pay(req, pk):
    user = req.user
    if user.is_staff:  # <-
        return HttpResponse(pk)
    return JsonResponse({}, status=403)
'''),
    ("wrapper(*args): the check is a nested if", DECORATORS + VIEW + '''
@staff_only_nested
def pay(request, pk):
    if not request.user.is_authenticated:  # <-
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("decorator with an argument", DECORATORS + VIEW + '''
@role_required("admin")
def pay(request, pk):
    if request.user.role != "admin":  # <-
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("decorator with an argument, another role", DECORATORS + VIEW + '''
@role_required("manager")
def pay(request, pk):
    if request.user.role == "owner" and pk:  # <-
        return HttpResponse(pk)
    return JsonResponse({}, status=403)
'''),
    ("decorator that calls a function which raises", DECORATORS + VIEW + '''
@checked
def pay(request, pk):
    if not request.user.is_staff:  # <-
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("the function itself calls the check first", DECORATORS + VIEW + '''
def pay(request, pk):
    check_staff(request)
    if not request.user.is_staff:  # <-
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("a quiet decorator in between", DECORATORS + VIEW + '''
@staff_only
@quiet
def pay(request, pk):
    if not request.user.is_staff:  # <-
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("login_required", DECORATORS + VIEW + '''
@login_required
def pay(request, pk):
    if request.user.is_anonymous:  # <-
        return JsonResponse({}, status=401)
    return HttpResponse(pk)
'''),
    ("login_required, a part of the condition", DECORATORS + VIEW + '''
@login_required
def pay(request, pk):
    if request.user.is_authenticated and request.user.pk == pk:  # <-
        return HttpResponse(pk)
    return JsonResponse({}, status=401)
'''),
    ("staff_member_required covers is_authenticated", DECORATORS + VIEW + '''
@staff_member_required
def pay(request, pk):
    if not request.user.is_authenticated:  # <-
        return JsonResponse({}, status=401)
    return HttpResponse(pk)
'''),
    ("permission_required", DECORATORS + VIEW + '''
@permission_required("shop.pay")
def pay(request, pk):
    if not request.user.has_perm("shop.pay"):  # <-
        return JsonResponse({}, status=401)
    return HttpResponse(pk)
'''),
    ("user_passes_test with a lambda", DECORATORS + VIEW + '''
@user_passes_test(lambda user: user.is_superuser)
def pay(request, pk):
    if not request.user.is_superuser:  # <-
        return JsonResponse({}, status=401)
    return HttpResponse(pk)
'''),
    ("require_POST", DECORATORS + VIEW + '''
@require_POST
def pay(request, pk):
    if request.method != "POST":  # <-
        return JsonResponse({}, status=405)
    return HttpResponse(pk)
'''),
    ("require_http_methods with one method", DECORATORS + VIEW + '''
@require_http_methods(["POST"])
def pay(request, pk):
    if request.method == "POST":  # <-
        return HttpResponse(pk)
    return JsonResponse({}, status=405)
'''),
    ("method_decorator on dispatch", DECORATORS + VIEW + '''
@method_decorator(login_required, name="dispatch")
class Pay(View):
    def get(self, request, pk):
        if not request.user.is_authenticated:  # <-
            return JsonResponse({}, status=401)
        return HttpResponse(pk)
'''),
    ("method_decorator on the method, a decorator of the project", DECORATORS + VIEW + '''
class Pay(View):
    @method_decorator(staff_only)
    def get(self, request, pk):
        if not self.request.user.is_staff:  # <-
            return JsonResponse({}, status=401)
        return HttpResponse(pk)
'''),
    ("LoginRequiredMixin", DECORATORS + VIEW + '''
class Pay(LoginRequiredMixin, View):
    def get(self, request, pk):
        if not request.user.is_authenticated:  # <-
            return JsonResponse({}, status=401)
        return HttpResponse(pk)
'''),
    ("UserPassesTestMixin", DECORATORS + VIEW + '''
class Pay(UserPassesTestMixin, View):
    def test_func(self):
        return self.request.user.is_staff

    def get(self, request, pk):
        if not request.user.is_staff:  # <-
            return JsonResponse({}, status=401)
        return HttpResponse(pk)
'''),
    ("dispatch() of a base class of the project", DECORATORS + VIEW + '''
class StaffView(View):
    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_staff:
            return JsonResponse({}, status=403)
        return super().dispatch(request, *args, **kwargs)


class Pay(StaffView):
    def get(self, request, pk):
        if not request.user.is_staff:  # <-
            return JsonResponse({}, status=401)
        return HttpResponse(pk)
'''),
    ("the only caller of a private function has asked", DECORATORS + VIEW + '''
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return _charge(request, pk)


def _charge(request, number):
    if not request.user.is_staff:  # <~
        return JsonResponse({}, status=403)
    return HttpResponse(number)
'''),
    ("every caller has asked about the value it gives", DECORATORS + VIEW + '''
def pay(request, order):
    if order.total <= 0:
        return HttpResponse()
    return _charge(order.total)


def renew(request, order):
    if order.total > 0:
        return _charge(order.total)
    return HttpResponse()


def _charge(total):
    if total <= 0:  # <-
        return JsonResponse({}, status=403)
    return HttpResponse(total)
'''),
    ("permission class of the project, one expression", REST + '''
class Pay(APIView):
    permission_classes = [IsManager]

    def post(self, request, pk):
        if not request.user.is_manager:  # <-
            return Response(status=403)
        return Response(pk)
'''),
    ("permission class of the project, early returns", REST + '''
class Pay(APIView):
    permission_classes = [IsManagerLong]

    def post(self, request, pk):
        if not request.user.is_authenticated or not pk:  # <-
            return Response(status=403)
        return Response(pk)
'''),
    ("IsAdminUser on a viewset action", REST + '''
class Orders(viewsets.ViewSet):
    @action(detail=True, methods=["post"], permission_classes=[IsAdminUser])
    def pay(self, request, pk):
        if not request.user.is_staff:  # <-
            return Response(status=403)
        return Response(pk)
'''),
    ("permission from the settings", REST + '''
class Pay(APIView):
    def post(self, request, pk):
        if not request.user.is_authenticated:  # <-
            return Response(status=401)
        return Response(pk)
'''),
    ("api_view and permission_classes", REST + '''
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def pay(request, pk):
    if not request.user.is_authenticated:  # <-
        return Response(status=401)
    return Response(pk)
'''),
    ("initial() of a base class", REST + '''
class Base(APIView):
    permission_classes = [AllowAny]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not request.user.is_manager:
            raise PermissionError


class Pay(Base):
    def post(self, request, pk):
        if not request.user.is_manager:  # <-
            return Response(status=401)
        return Response(pk)
'''),

    # ---- silent
    ("LoginRequiredMiddleware and a middleware of the project", MIDDLEWARE.format("'django.contrib.auth.middleware.LoginRequiredMiddleware', 'shop.guard.StaffOnly'") + '''
def pay(http, pk):
    if not http.user.is_authenticated:  # <-
        return JsonResponse({}, status=401)
    if http.user.is_staff:  # <-
        return HttpResponse(pk)
    return JsonResponse({}, status=403)


@login_not_required
def enter(request):
    if not request.user.is_authenticated:
        return HttpResponse(1)
    return HttpResponse(2)


def helper(request):
    if not request.user.is_authenticated:
        return 1
    return 2
'''),
    ("a middleware that asks only for some paths", MIDDLEWARE.format("'shop.guard.SomePaths'") + '''
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=401)
    return HttpResponse(pk)
'''),
    ("another attribute", DECORATORS + VIEW + '''
@staff_only
def pay(request, pk):
    if not request.user.is_superuser:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("staff or root in the decorator, staff in the function", DECORATORS + VIEW + '''
@staff_or_root
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("the decorator asks only for POST", DECORATORS + VIEW + '''
@staff_when_open
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("the wrapper has a way without the check", DECORATORS + VIEW + '''
@two_ways
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("the decorator can give the function back", DECORATORS + VIEW + '''
@maybe_wrapped
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("the wrapper swallows the refusal", DECORATORS + VIEW + '''
@forgiving
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("another decorator puts another user in between", DECORATORS + VIEW + '''
@staff_only
@act_as
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("a decorator nobody can read in between", DECORATORS + VIEW + '''
from other_package import something


@staff_only
@something
def pay(request, pk):
    if not request.user.is_staff:  # <~
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("the function changes the user", DECORATORS + VIEW + '''
@staff_only
def pay(request, pk):
    request.user = User.objects.get(pk=pk)
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("another user", DECORATORS + VIEW + '''
@staff_only
def pay(request, pk):
    user = User.objects.get(pk=pk)
    if not user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("read again from the database", DECORATORS + VIEW + '''
@staff_only
def pay(request, pk):
    request.user.refresh_from_db()
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("asked again inside of a transaction", DECORATORS + VIEW + '''
@staff_only
def pay(request, pk):
    with transaction.atomic():
        if not request.user.is_staff:
            return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("asked again after a wait", DECORATORS + VIEW + '''
async def pay(request, pk):
    check_staff(request)
    await sleep(1)
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("the request was given to a function that is not known", DECORATORS + VIEW + '''
@staff_only
def pay(request, pk):
    login_other(request)
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(pk)
'''),
    ("a class below opens the view", REST + '''
class Pay(APIView):
    permission_classes = [IsManager]

    def post(self, request, pk):
        if not request.user.is_manager:
            return Response(status=403)
        return Response(pk)


class OpenPay(Pay):
    permission_classes = [AllowAny]
'''),
    ("the permissions are computed", REST + '''
class Pay(APIView):
    permission_classes = [IsManager]

    def get_permissions(self):
        return [] if self.request.method == "POST" else super().get_permissions()

    def post(self, request, pk):
        if not request.user.is_manager:
            return Response(status=403)
        return Response(pk)
'''),
    ("one of two permissions", REST + '''
class Pay(APIView):
    permission_classes = [IsManager | IsAdminUser]

    def post(self, request, pk):
        if not request.user.is_manager:
            return Response(status=403)
        return Response(pk)
'''),
    ("the permission lets a reader through", REST + '''
class Pay(APIView):
    permission_classes = [IsManagerOrRead]

    def get(self, request, pk):
        if not request.user.is_manager:
            return Response(status=403)
        return Response(pk)
'''),
    ("the action has its own permissions", REST + '''
class Orders(viewsets.ViewSet):
    permission_classes = [IsManager]

    @action(detail=True, methods=["post"], permission_classes=[AllowAny])
    def pay(self, request, pk):
        if not request.user.is_manager:
            return Response(status=403)
        return Response(pk)
'''),
    ("get() is called by post(): the method can be another one", DECORATORS + VIEW + '''
class Pay(View):
    def get(self, request, pk):
        if request.method == "POST":
            return HttpResponse(pk)
        return HttpResponse()

    def post(self, request, pk):
        return self.get(request, pk)
'''),
    ("as_view() with other permissions", REST + '''
class Pay(APIView):
    permission_classes = [IsManager]

    def post(self, request, pk):
        if not request.user.is_manager:
            return Response(status=403)
        return Response(pk)


urlpatterns = [path("pay/", Pay.as_view(permission_classes=[AllowAny]))]
'''),
    ("a second caller did not ask", DECORATORS + VIEW + '''
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return _charge(request, pk)


def renew(request, pk):
    return _charge(request, pk)


def _charge(request, number):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(number)
'''),
    ("the function is also given away", DECORATORS + VIEW + '''
def pay(request, pk):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return _charge(request, pk)


def _charge(request, number):
    if not request.user.is_staff:
        return JsonResponse({}, status=403)
    return HttpResponse(number)


ACTIONS = {"charge": _charge}
'''),
    ("the caller gives another value than it asked about", DECORATORS + VIEW + '''
def pay(request, order):
    if order.total <= 0:
        return HttpResponse()
    return _charge(order.discount)


def _charge(total):
    if total <= 0:
        return JsonResponse({}, status=403)
    return HttpResponse(total)
'''),
    ("a loop can come back with another state", DECORATORS + VIEW + '''
def pay(request, orders):
    check_staff(request)
    for order in orders:
        if not request.user.is_staff:
            return JsonResponse({}, status=403)
        order.act(request)
    return HttpResponse()
'''),
    ("a function that calls itself with another value", DECORATORS + VIEW + '''
def names_of(kind, found):
    if kind is not None:  # <-
        _collect(kind, found)
    return found


def _collect(kind, found):
    if kind is None:
        return
    for part in kind.parts:
        _collect(part, found)
'''),
    ("an access check of the caller is a hint only", DECORATORS + VIEW + '''
def remove(user, plugin):
    if not user.is_superuser:
        raise PermissionError
    _uninstall(user, plugin)


def _uninstall(user, plugin):
    if not user.is_superuser:  # <~
        raise PermissionError
    plugin.delete()
'''),
    ("the only caller has returned for this case", DECORATORS + VIEW + '''
def renew(subscription, now):
    if subscription.failed >= 4:
        return None
    if not _is_due(subscription, now):
        return None
    return subscription


def _is_due(subscription, now):
    if subscription.failed >= 4:  # <-
        return False
    return subscription.last < now
'''),
    ("the only caller always gives the value", DECORATORS + VIEW + '''
def emails(groups):
    cache = {}
    return [_emails_of(group, cache) for group in groups] + _emails_of(groups[0], cache)


def _emails_of(group, cache=None):
    if cache is None:  # <-
        return group.read()
    return cache.setdefault(group, group.read())
'''),
    ("every caller gives the same constant", DECORATORS + VIEW + '''
def one(user):
    return _tell(user, field="password")


def two(user):
    return _tell(user, "password")


def _tell(user, field):
    if field == "password":  # <-
        return user.name
    return user.mail
'''),
    ("asked earlier in the function", DECORATORS + VIEW + '''
def host_of(ip, strict):
    if ip.is_link_local:
        raise ValueError(ip)
    if ip.is_private and strict:
        raise ValueError(ip)
    if ip.is_private or ip.is_link_local:  # <-
        return None
    return ip
'''),
    ("the called function asks first", DECORATORS + VIEW + '''
def complete(job):
    if job.queue_name:  # <-
        _push(job)
    return job


def again(job):
    return _push(job)


def _push(job):
    """Puts it into the queue."""
    if not job.queue_name:
        return False
    job.queue.put(job)
    return True
'''),
    ("a closed part of an if chain", DECORATORS + VIEW + '''
def told(char, first):
    if char in ("*", "_"):
        return 1
    elif char.isalnum() or char == "_":  # <-
        return first
    return 3
'''),
    ("two ifs in a row", DECORATORS + VIEW + '''
def paid(order, number, fields):
    if number:
        order.number = number
    if number:  # <-
        fields.append("number")
    return fields
'''),
    ("a chain of callers: the first one gives the value", DECORATORS + VIEW + '''
def outer(rows):
    return _middle(rows, {"a": 1})


def _middle(rows, stats):
    return _inner(rows, stats)


def _inner(rows, stats=None):
    if stats is not None:  # <-
        stats["b"] = len(rows)
    return rows
'''),

    # ---- silent
    ("the caller can give nothing", DECORATORS + VIEW + '''
def emails(groups, cache):
    return _emails_of(groups[0], cache)


def _emails_of(group, cache=None):
    if cache is None:
        return group.read()
    return cache.setdefault(group, group.read())
'''),
    ("one caller leaves the parameter out", DECORATORS + VIEW + '''
def emails(groups):
    return _emails_of(groups[0], {}) + _emails_of(groups[1])


def _emails_of(group, cache=None):
    if cache is None:
        return group.read()
    return cache.setdefault(group, group.read())
'''),
    ("no caller gives it: another rule names the parameter", DECORATORS + VIEW + '''
def emails(groups):
    return _emails_of(groups[0])


def _emails_of(group, cache=None):
    if cache is None:
        return group.read()
    return cache.setdefault(group, group.read())
'''),
    ("the parameter gets another value first", DECORATORS + VIEW + '''
def emails(groups):
    return _emails_of(groups[0], {})


def _emails_of(group, cache=None):
    cache = cache.get(group)
    if cache is None:
        return group.read()
    return cache
'''),
    ("the called function does more than return", DECORATORS + VIEW + '''
def complete(job):
    if job.queue_name:
        _push(job)
    return job


def again(job):
    return _push(job)


def _push(job):
    if not job.queue_name:
        return log(job)
    job.queue.put(job)
'''),
    ("the call fails without the condition", DECORATORS + VIEW + '''
def complete(job):
    if job.names:
        _push(job.names, job.names[0])
    return job


def again(names):
    return _push(names, "")


def _push(names, first):
    if not names:
        return
    first.put(names)
'''),
    ("a row of alike parts", DECORATORS + VIEW + '''
def told(images, videos):
    if images and videos:
        return (["images"] if images else []) + (["videos"] if videos else [])
    return ["images"] if images else []


def once(images):
    if images:
        return "images" if images else ""  # <-
    return ""
'''),
    ("two ifs with a line in between", DECORATORS + VIEW + '''
def keep(order, number):
    if number:
        order.number = number
    fields = ["status"]
    if number:  # <-
        fields.append("number")
    return fields


def locked(order, number):
    with transaction.atomic():
        fields = ["status"]
        if number:
            order.number = number
        if number:  # <-
            fields.append("number")
        order.save(update_fields=fields)


def other(order, number):
    if number:
        order.number = number
    told = order.number
    if number:
        told += 1
    return told
'''),
    ("two ifs in a row, the first changes the answer", DECORATORS + VIEW + '''
def paid(order, number, fields):
    if order.number:
        order.number = order.next(number)
    if order.number:
        fields.append("number")
    return fields
'''),
    ("a safety net that raises, a question for the type checker", DECORATORS + VIEW + '''
def outer(job, rows):
    if not rows or job.path is None:
        return None
    return _inner(job, rows)


def _inner(job, rows):
    if not rows:
        raise ValueError("rows")
    if job.path is None:
        return None
    return job.path.read(rows)
'''),
    ("every caller gives an object that is kept on self", "=== shop/api.py" + '''
class Cache:
    def __init__(self):
        self.rows = {}

    def emails(self, group):
        return _emails(group, cache=self)


class Page:
    def __init__(self):
        self.cache = Cache()
        self.other = None

    def show(self, group):
        self.other = Cache()
        return _emails(group, cache=self.cache), _names(group, cache=self.other)


def _emails(group, cache=None):
    if cache is None:  # <-
        return group.emails
    return cache.rows[group]


def _names(group, cache=None):
    if cache is None:
        return group.names
    return cache.rows[group]
'''),
    ("two ifs in a row, the first body gives the name a value", DECORATORS + VIEW + '''
def lines_of(offer, rows):
    if rows is None:
        rows = offer.rows
    if rows is None:
        raise ValueError("rows")
    return rows
'''),
    ("the rest of an if chain is written out", DECORATORS + VIEW + '''
def told(first, last):
    if first and last:
        return 1
    elif first and not last:
        return 2
    elif not first and last:
        return 3
    elif not first and not last:
        return 4
'''),
    ("a public function of a library", "=== setup.py\nimport setuptools\n" + DECORATORS + '''=== shop/api.py
def blocks():
    return block_class("shop")


def block_class(path=None):
    if path:
        return path
    return 0


def _other():
    return _hidden("shop")


def _hidden(path=None):
    if path is None:  # <-
        return 0
    return path
'''),
    ("the old value is kept in a name, then the object changes", DECORATORS + VIEW + '''

def pay(request, pk, update):
    order = get(pk)
    before = order.paid
    update(order)
    if order.paid:
        if not before:
            order.tell()
'''),
    ("the parts of a pair the caller got", DECORATORS + VIEW + '''

def limits():
    return None, 5


def _late(order, last, days):
    if last is None:
        return False
    return order.age > days


def pay(request, pk):
    last, days = limits()
    return _late(get(pk), last, days)
'''),
    ("another file imports it with the name of the folder in front", DECORATORS + "=== shop/run.py\nfrom site.shop.views import _tell\n\n\ndef run(order):\n    return _tell(order, False)\n" + VIEW + '''

def _tell(order, loud):
    if loud:
        order.tell()


def pay(request, pk):
    return _tell(get(pk), True)
'''),
    ("a loop asks again", DECORATORS + VIEW + '''
def wait(job):
    if job.done:
        return job
    while True:
        job.poll()
        if job.done:
            return job
'''),
]


SHOP = '''=== shop/__init__.py
=== manage.py
import django
=== shop/forms.py
from django import forms


class PayForm(forms.Form):
    name = forms.CharField()
    note = forms.CharField(required=False)
    amount = forms.IntegerField(min_value=1, max_value=10)

    def __str__(self):
        return "pay"


class PasswordForm(forms.Form):
    first = forms.CharField()
    second = forms.CharField()

    def clean_second(self):
        first = self.cleaned_data.get("first")
        second = self.cleaned_data.get("second")
        if first and first != second:
            raise forms.ValidationError("differ")
        if not second:  # <-
            raise forms.ValidationError("empty")
        return second


class OpenForm(forms.Form):
    name = forms.CharField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].required = False


class ChangedForm(forms.Form):
    name = forms.CharField()

    def clean_name(self):
        return self.cleaned_data["name"].strip("-")
=== shop/serializers.py
from rest_framework import serializers


class PaySerializer(serializers.Serializer):
    name = serializers.CharField()
    note = serializers.CharField(allow_blank=True, required=False)
    maybe = serializers.IntegerField(allow_null=True)
    amount = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(choices=["a", "b"])

    def validate(self, attrs):
        if attrs["amount"] <= 0:  # <-
            raise serializers.ValidationError("amount")
        if not attrs.get("name"):
            raise serializers.ValidationError("a partial update has no name")
        return attrs

    def create(self, validated_data):
        if validated_data["amount"] < 5:
            return None
        return validated_data


class NameSerializer(serializers.Serializer):
    name = serializers.CharField()
    note = serializers.CharField(allow_blank=True)

    def validate_name(self, value):
        if not value:  # <-
            raise serializers.ValidationError("empty")
        return value or None

    def validate_note(self, value):
        if not value:
            raise serializers.ValidationError("empty")
        return value
=== shop/views.py
from rest_framework.response import Response
from rest_framework.views import APIView

from shop.forms import ChangedForm, OpenForm, PayForm
from shop.serializers import NameSerializer, PaySerializer


'''

GUARD_FORMS = [
    ("an if around the loop", SHOP + '''
def pay(request):
    rows = [one for one in request.GET]
    if rows:  # <-
        for row in rows:
            row.pay()
    left = [one.name for one in rows] if rows else []  # <-
    return left
'''),
    ("defaults that are never used", "=== shop/settings.py\nINSTALLED_APPS = []\nROOT_URLCONF = 'shop.urls'\nMIDDLEWARE = []\nPAGE = 3\n" + SHOP + '''
from django.conf import settings


def pay(request):
    serializer = PaySerializer(data=request.POST)
    serializer.is_valid(raise_exception=True)
    page = getattr(settings, "PAGE", 5)  # <-
    size = getattr(settings, "SIZE", 5)
    known = {"a": 1, "b": page}
    note = serializer.validated_data.get("note", "")
    return serializer.validated_data.get("name", ""), known.get("a", 0), size, note  # <-
'''),
    ("an attribute the class always has", "=== shop/box.py" + '''
class Box:
    kind = "box"
    note: str

    def __init__(self, rows, left=None):
        self.rows = rows
        if left:
            self.left = left

    def full(self):
        return bool(self.rows)

    @property
    def first(self):
        return self.rows[0].name


def told():
    return 1
''' + "=== manage.py\nimport django\n=== shop/models.py" + '''
from django.db import models


class Owner(models.Model):
    name = models.CharField(max_length=5)


class Order(models.Model):
    total = models.IntegerField(null=True)
    owner = models.OneToOneField(Owner, on_delete=models.CASCADE)
''' + "=== shop/views.py" + '''
from typing import Protocol

from library import resolver
from shop.box import Box
from shop.models import Order, Owner


def sure(rows, pk):
    box = Box(rows)
    order = Order.objects.get(pk=pk)
    print(getattr(box, "kind", ""), hasattr(box, "full"))  # <-
    print(getattr(box, "rows", None))  # <-
    return getattr(order, "total", 0)  # <-


class Late:
    size = 1

    def __init__(self):
        self.ready = True

    def __setattr__(self, name, value):
        if hasattr(self, "ready"):
            print(name)
        super().__setattr__(name, value)

    @resolver
    def total(self):
        return getattr(self, "size", 0)

    def told(self):
        return getattr(self, "size", 0)  # <-


class Reader(Protocol):
    def read(self): ...


def may(reader: Reader):
    return reader.read() if hasattr(reader, "read") else None


def open_(rows, pk, any_box):
    box = Box(rows)
    print(getattr(box, "note", ""), getattr(box, "left", None), getattr(box, "first", None), getattr(box, "other", 1))
    owner, order = Owner.objects.get(pk=pk), Order.objects.filter(pk=pk).first()
    print(getattr(owner, "order", None), getattr(order, "total", 0))
    return getattr(any_box, "kind", "")
'''),
    ("the collection can be None, the body does more, the key can be gone", SHOP + '''
def pay(request, rows=None):
    if rows:
        for row in rows:
            row.pay()
    names = request.names()
    if names:
        for name in names:
            name.pay()
    left = [one for one in request.GET]
    if left:
        for one in left:
            one.pay()
        request.done()
    known = {"a": 1}
    known.pop("a")
    return known.get("a", 0)
'''),
    ("objects that come from a pickle", "=== shop/keep.py\nimport pickle\n\n\ndef load(path):\n    return pickle.load(open(path, 'rb'))\n=== shop/views.py" + '''
class Box:
    kind = "box"

    def __init__(self, rows):
        self.rows = rows

    def full(self):
        return getattr(self, "rows", None), getattr(self, "kind", "")  # <-
'''),
    ("the constructor calls the method first", "=== shop/views.py" + '''
class Bar:
    def __init__(self, request):
        self.request = request
        self.fill()
        self.rows = []

    def fill(self):
        if hasattr(self, "rows"):
            return hasattr(self, "request")  # <-
        return False
'''),
    ("a field that is cleaned later", SHOP + '''

class PayForm(forms.Form):
    name = forms.CharField()
    code = forms.CharField()

    def clean_name(self):
        code = self.cleaned_data.get("code", "")
        return self.cleaned_data.get("name", ""), code  # <-
'''.replace("class PayForm", "from django import forms\n\n\nclass PayForm", 1)),
    ("the annotation promises a list, a caller hands on None", "=== shop/views.py" + '''
def share(folder, members: list[str]):
    if members:
        for one in members:
            folder.add(one)


def create(folder, members: list[str] = None):
    share(folder, members)
'''),
]

VALIDATED_FORMS = [
    ("a serializer: limit, choices, required text, key", SHOP + '''
class Pay(APIView):
    def post(self, request):
        serializer = PaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        amount = serializer.validated_data["amount"]
        if amount < 1:  # <-
            return Response(status=400)
        if serializer.validated_data["kind"] not in ("a", "b"):  # <-
            return Response(status=400)
        if not serializer.validated_data.get("name"):  # <-
            return Response(status=400)
        if "name" not in serializer.validated_data:  # <-
            return Response(status=400)
        return Response({})
'''),
    ("a serializer: is_valid() asked by an if", SHOP + '''
class Pay(APIView):
    def post(self, request):
        serializer = PaySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        data = serializer.validated_data
        if data["amount"] is None:  # <-
            return Response(status=400)
        return Response({})
'''),
    ("a form", SHOP + '''
def pay(request):
    form = PayForm(request.POST)
    if form.is_valid():
        if not form.cleaned_data["name"]:  # <-
            return None
        if form.cleaned_data["amount"] > 10:  # <-
            return None
        if not form.cleaned_data["note"]:
            return None
    return form
'''),
    ("before the validation, without it, with an optional field", SHOP + '''
class Pay(APIView):
    def post(self, request):
        serializer = PaySerializer(data=request.data)
        serializer.is_valid()
        if serializer.validated_data["amount"] < 1:
            return Response(status=400)
        if request.data["amount"] < 1:
            return Response(status=400)
        serializer.is_valid(raise_exception=True)
        if not serializer.validated_data.get("note"):
            return Response(status=400)
        if serializer.validated_data["maybe"] is None:
            return Response(status=400)
        if serializer.validated_data["amount"] < 5:
            return Response(status=400)
        return Response({})
'''),
    ("a partial update can leave the key out", SHOP + '''
class Pay(APIView):
    def patch(self, request):
        serializer = PaySerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if not serializer.validated_data.get("name"):
            return Response(status=400)
        return Response({})
'''),
    ("a validator of the project gives another value", SHOP + '''
def pay(request):
    form = ChangedForm(request.POST)
    if form.is_valid() and not form.cleaned_data["name"]:
        return None
    serializer = NameSerializer(data=request.POST)
    serializer.is_valid(raise_exception=True)
    if not serializer.validated_data["name"]:
        return None
    return form
'''),
    ("the form changes its fields", SHOP + '''
def pay(request):
    form = OpenForm(request.POST)
    if form.is_valid() and not form.cleaned_data["name"]:
        return None
    return form
'''),
    ("the value was changed after the validation", SHOP + '''
def pay(request):
    serializer = PaySerializer(data=request.POST)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    data["amount"] = data["amount"] - 5
    if data["amount"] < 1:
        return None
    return data
'''),
]
