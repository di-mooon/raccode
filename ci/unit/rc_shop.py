"""A small shop for the forms of ALREADY_CHECKED, ALREADY_HANDLED, LEFT_BEHIND and their neighbours: the base of the repository and
helpers that build a branch over it."""

DECORATORS = '''import functools

from django.http import JsonResponse


class PaymentError(Exception):
    pass


def staff_only(view):
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_staff:
            return JsonResponse({}, status=403)
        return view(request, *args, **kwargs)
    return wrapper


def handle_errors(view):
    @functools.wraps(view)
    def wrapper(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except PaymentError as error:
            return JsonResponse({"error": str(error)}, status=400)
    return wrapper
'''
SERVICES = '''from shop.decorators import PaymentError


def old_total(order):
    return sum(line.price for line in order.lines.all())


def total(order):
    return order.total


def charge(order, amount):
    if amount <= 0:
        raise PaymentError("amount")
    order.charge(amount)
'''
VIEWS = '''from django.http import JsonResponse

from shop.decorators import handle_errors, staff_only
from shop.models import Order
from shop.services import charge, old_total


@staff_only
@handle_errors
def pay(request, pk):
    order = Order.objects.get(pk=pk)
    charge(order, old_total(order))
    return JsonResponse({"ok": True})
'''
MODELS = '''from django.db import models


class Order(models.Model):
    total = models.IntegerField()
'''
SHOP = {"manage.py": "import django\n", "shop/__init__.py": "", "shop/decorators.py": DECORATORS, "shop/services.py": SERVICES, "shop/models.py": MODELS,
        "shop/views.py": VIEWS}


def branch(files, base=None):
    """The code of a form: the shop (with the files of base) is committed, the files are the change."""
    return dict({"__base__": tuple(dict(SHOP, **(base or {})).items())}, **files)


def alone(before, after):
    """One module and its caller, without the shop: the texts are {path: text}."""
    return dict({"__base__": tuple(before.items())}, **after)


def new_view(body, imports="from shop.models import Order\n", decorators="@staff_only\n@handle_errors\n"):
    """shop/views.py with another body of pay()."""
    return "from django.http import JsonResponse\n\nfrom shop.decorators import PaymentError, handle_errors, staff_only\n" + imports \
        + "\n\n" + decorators + "def pay(request, pk):\n" + "".join("    " + line + "\n" if line else "\n" for line in body.strip("\n").split("\n"))
