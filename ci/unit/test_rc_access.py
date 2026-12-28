"""Unit tests of row_access.py (whose rows a query reads), guards.py (who gets in), addresses.py, endpoint_tests.py,
logged_objects.py (what a helper of the project gives back)."""
import ast
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from load_modules import load

PACKAGE = "src/raccode/"
rc_model = load(PACKAGE + "model/api.py")
shared = load(PACKAGE + "shared.py")
guards = load(PACKAGE + "guards.py")
row_access = load(PACKAGE + "row_access.py")
endpoint_tests = load(PACKAGE + "endpoint_tests.py")
logged_objects = load(PACKAGE + "logged_objects.py")
addresses = load(PACKAGE + "addresses.py")

BASE = {
    "conf/__init__.py": "", "conf/settings.py": "INSTALLED_APPS = ['shop']\nAUTH_USER_MODEL = 'auth.User'\nROOT_URLCONF = 'conf.urls'\n",
    "conf/urls.py": '''from django.urls import path
from shop import views

urlpatterns = [path("orders/<int:pk>/close/", views.show, name="order-close"), path("orders/<int:pk>/", views.OrderView.as_view(), name="order-page")]
''',
    "shop/__init__.py": "",
    "shop/models.py": '''from django.conf import settings
from django.db import models


class Order(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.TextField()


class Rate(models.Model):
    name = models.TextField()
''',
    "shop/mine.py": '''from django.http import HttpResponse
from shop.models import Order


def mine(request):
    return HttpResponse(len(Order.objects.filter(user=request.user)))


def one(request, pk):
    return HttpResponse(Order.objects.get(pk=pk, user=request.user).title)
'''}
HEAD = '''from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.views import View
from shop.models import Order, Rate


class OrderView(View):
    pass


'''
KNOWN = "a check"


class InFolder(unittest.TestCase):
    """Each case is a small git repository the test runs in, as the checks do."""

    def start(self, files):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, text in files.items():
            path = Path(folder.name, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        self.addCleanup(shared.forget_model)
        os.chdir(folder.name)
        subprocess.run(["git", "init", "-q", "."], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        shared.forget_model()
        shared._kept["model"] = rc_model.ProjectModel(".", cache_dir=False)
        return row_access.row_access()

    def read(self, code, **files):
        """(RowAccess, the last read of shop/views.py)."""
        access = self.start({**BASE, "shop/views.py": HEAD + code, **{name.replace("__", "/") + ".py": text for name, text in files.items()}})
        found = [access.read_at(node, "shop/views.py") for node in ast.walk(access.model.tree("shop/views.py")) if isinstance(node, ast.Call)]
        return access, [item for item in found if item is not None][-1]


# (what stands around the read, code of the views, the guard: "" is open)
GUARDS = [
    ("no check", "def show(request, pk):\n    return HttpResponse(Order.objects.get(pk=pk).title)\n", ""),
    ("the user is in the query", "def show(request, pk):\n    return HttpResponse(Order.objects.get(pk=pk, user=request.user).title)\n", KNOWN),
    ("the client names the user", "def show(request, pk):\n    user = User.objects.get(username=request.GET['name'])\n"
     "    return HttpResponse(Order.objects.get(pk=pk, user=user).title)\n", ""),
    ("a token names the user", "def show(request, pk):\n    user = User.objects.get(login_token=request.GET['t'])\n"
     "    return HttpResponse(Order.objects.get(pk=pk, user=user).title)\n", KNOWN),
    ("the user is only excluded", "def show(request, pk):\n    return HttpResponse(Order.objects.exclude(user=request.user).get(pk=pk).title)\n", ""),
    ("compared after the read", "def show(request, pk):\n    order = Order.objects.get(pk=pk)\n    if order.user != request.user:\n"
     "        raise PermissionDenied\n    return HttpResponse(order.title)\n", KNOWN),
    ("a check of the login only", "@login_required\ndef show(request, pk):\n    return HttpResponse(Order.objects.get(pk=pk).title)\n", ""),
    ("the part of the address that was checked is compared with the row", "def show(request, shop, pk):\n"
     "    if not may_open(request.user, shop):\n        raise PermissionDenied\n    order = Order.objects.get(pk=pk)\n"
     "    if order.title != shop:\n        raise PermissionDenied\n    return HttpResponse(order.title)\n", KNOWN),
    ("dispatch() checks the row", "class Show(View):\n    def dispatch(self, request, *args, **kwargs):\n"
     "        if not request.user.order_set.filter(pk=kwargs['pk']).exists():\n            raise PermissionDenied\n"
     "        return super().dispatch(request, *args, **kwargs)\n\n    def get(self, request, pk):\n"
     "        return HttpResponse(Order.objects.get(pk=pk).title)\n", KNOWN),
    ("dispatch() of a base class checks the row", "class Checked(View):\n    def dispatch(self, request, *args, **kwargs):\n"
     "        if not request.user.order_set.filter(pk=kwargs['pk']).exists():\n            raise PermissionDenied\n"
     "        return super().dispatch(request, *args, **kwargs)\n\n\nclass Show(Checked):\n    def get(self, request, pk):\n"
     "        return HttpResponse(Order.objects.get(pk=pk).title)\n", KNOWN),
    ("dispatch() that checks nothing", "class Show(View):\n    def dispatch(self, request, *args, **kwargs):\n        self.started = True\n"
     "        return super().dispatch(request, *args, **kwargs)\n\n    def get(self, request, pk):\n"
     "        return HttpResponse(Order.objects.get(pk=pk).title)\n", ""),
    ("a decorator of the project checks the row", "def own(view):\n    def inner(request, **kwargs):\n"
     "        if not request.user.order_set.filter(pk=kwargs['pk']).exists():\n            raise PermissionDenied\n"
     "        return view(request, **kwargs)\n    return inner\n\n\n@own\ndef show(request, pk):\n"
     "    return HttpResponse(Order.objects.get(pk=pk).title)\n", KNOWN),
    ("a decorator of the project asks for a login only", "def known(view):\n    def inner(request, pk):\n"
     "        if not request.user.is_active:\n            raise PermissionDenied\n        return view(request, pk)\n    return inner\n\n\n"
     "@known\ndef show(request, pk):\n    return HttpResponse(Order.objects.get(pk=pk).title)\n", ""),
    ("a condition joined by OR lets any row in", "def show(request, pk):\n    mine = Q(user=request.user)\n    mine.add(Q(pk=pk), Q.OR)\n"
     "    return HttpResponse(Order.objects.filter(mine).first().title)\n", ""),
    ("a method of the view asks for staff", "class Show(View):\n    def allow(self, request):\n        if not request.user.is_superuser:\n"
     "            raise PermissionDenied\n\n    def get(self, request, pk):\n        self.allow(request)\n"
     "        return HttpResponse(Order.objects.get(pk=pk).title)\n", KNOWN),
    ("staff goes another way, visitors go on", "def show(request, pk):\n    if not request.user.is_staff:\n        print('visitor')\n"
     "    return HttpResponse(Order.objects.get(pk=pk).title)\n", ""),
    ("the caller in the module checks", "def show(request, pk):\n    if not request.user.order_set.filter(pk=pk).exists():\n"
     "        raise PermissionDenied\n    return HttpResponse(title(pk))\n\n\ndef title(pk):\n    return Order.objects.get(pk=pk).title\n", KNOWN),
    ("the caller in the module does not check", "def show(request, pk):\n    return HttpResponse(title(pk))\n\n\n"
     "def title(pk):\n    return Order.objects.get(pk=pk).title\n", ""),
]


class Guards(InFolder):
    def test_guard(self):
        for title, code, expected in GUARDS:
            with self.subTest(title):
                access, read = self.read(code)
                found = access.guard(read)
                self.assertEqual(expected, KNOWN if found and found != row_access.NOT_KNOWN else found, found)

    def test_a_caller_in_another_module_is_not_known(self):
        access, read = self.read("def title(pk):\n    return Order.objects.get(pk=pk).title\n", shop__api=(
            "from django.http import HttpResponse\nfrom shop.views import title\n\n\ndef page(request, pk):\n    return HttpResponse(title(pk))\n"))
        self.assertEqual(row_access.NOT_KNOWN, access.guard(read))

    def test_a_table_of_permissions_by_route_name_is_not_known(self):
        table = "ROUTES = {'order-close': ['edit'], 'order-page': ['view'], 'order-list': ['view']}\n"
        urls = BASE["conf/urls.py"].replace("]\n", ', path("orders/", views.show, name="order-list")]\n')
        access, read = self.read("def show(request, pk):\n    return HttpResponse(Order.objects.get(pk=pk).title)\n",
                                 shop__permissions=table, conf__urls=urls)
        self.assertEqual(row_access.NOT_KNOWN, access.guard(read))

    def test_the_client_names_the_row(self):
        access, read = self.read("def show(request, pk):\n    return HttpResponse(Order.objects.get(pk=pk).title)\n")
        self.assertTrue(access.by_client_id(read))
        access, read = self.read("def show(request):\n    return HttpResponse(Order.objects.get(pk=1).title)\n")
        self.assertFalse(access.by_client_id(read))

    def test_private_table(self):
        access = self.start({**BASE, "shop/views.py": HEAD + "def show(request, pk):\n    return HttpResponse(Rate.objects.get(pk=pk).name)\n"})
        tables = access.model.django
        self.assertEqual("shop/mine.py:6", access.private(tables.model("shop.models.Order")))
        self.assertEqual("", access.private(tables.model("shop.models.Rate")))

    def test_checks_of_changes_say_nothing_about_reading(self):
        change = ("from django.core.exceptions import PermissionDenied\nfrom shop.models import Order\n\n\n" + "\n\n".join(
            "def close{}(request, pk):\n    order = Order.objects.get(pk=pk)\n    if order.user != request.user:\n        raise PermissionDenied\n"
            "    order.delete()\n".format(number) for number in range(3)))
        access = self.start({**BASE, "shop/mine.py": change, "shop/views.py": HEAD})
        table = access.model.django.model("shop.models.Order")
        self.assertEqual("", access.private(table))
        self.assertNotEqual("", access.private(table, changes=True))


# (code of the view with use(value), who chose the value: True the client, False a row or the code, None not known)
VALUES = [
    ("def show(request, pk):\n    use(pk)\n", True),
    ("def show(request, pk):\n    use(int(request.GET.get('a', 0)) + 1)\n", True),
    ("def show(request, pk):\n    data = json.loads(request.body)\n    for item in data['ids']:\n        use(item)\n", True),
    ("def show(request, pk):\n    found = []\n    found.append(pk)\n    use(found)\n", True),
    ("def show(request, pk):\n    use(request.user.pk)\n", False),
    ("def show(request, pk):\n    order = Order.objects.get(pk=pk)\n    use(order.user_id)\n", False),
    ("def show(request, pk):\n    use(Order.objects.filter(pk=pk).first())\n", False),
    ("LIMIT = 5\n\n\ndef show(request, pk):\n    use(LIMIT)\n", False),
    ("def show(request, pk):\n    use(clean(pk))\n\n\ndef clean(text):\n    return text.strip()\n", True),
    ("def show(request, pk):\n    use(find(pk))\n\n\ndef find(pk):\n    return Order.objects.get(pk=pk)\n", False),
    ("def show(request, pk):\n    inner(pk)\n\n\ndef inner(number):\n    use(number)\n", True),
    ("def show(request, pk):\n    inner(Order.objects.get(pk=pk).pk)\n\n\ndef inner(number):\n    use(number)\n", False),
    ("def inner(number):\n    use(number)\n", None),
    ("class Show(View):\n    def setup(self, request, *args, **kwargs):\n        self.number = kwargs['pk']\n\n    def get(self, request, **kwargs):\n"
     "        use(self.number)\n", True),
]


class ClientValues(InFolder):
    def test_from_client(self):
        for code, expected in VALUES:
            with self.subTest(code):
                access = self.start({**BASE, "shop/views.py": "import json\n" + HEAD + code + "\n\nurls = [Show]\n" * ("class Show" in code)})
                call = [node for node in ast.walk(access.model.tree("shop/views.py")) if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "use"][0]
                self.assertIs(expected, access.from_client(call.args[0], "shop/views.py"))


class Names(unittest.TestCase):
    def test_names_of_staff(self):
        for name in ("IsAdminUser", "IsSuperUser", "IsShopSystemAdmin", "SuperuserRequiredMixin", "staff_member_required", "is_admin", "RootRequired"):
            self.assertTrue(guards.names_staff(name), name)
        for name in ("IsAdminOrReadOnly", "IsOwnerOrAdmin", "NotAdmin", "IsAuthenticated", "administer", "LoginRequired"):
            self.assertFalse(guards.names_staff(name), name)


class Handlers(InFolder):
    def test_permissions_of_one_handler(self):
        access = self.start({**BASE, "shop/api.py": '''from rest_framework import permissions
from rest_framework.views import APIView


class OrderDetail(APIView):
    permission_classes = [permissions.IsAdminUser]

    def get_permissions(self):
        if self.request.method == "GET":
            return [permissions.IsAuthenticated()]
        return super().get_permissions()

    def get(self, request, pk):
        return None

    def put(self, request, pk):
        return None
''', "shop/views.py": HEAD})
        view = access.model.class_info("shop.api.OrderDetail")
        self.assertEqual(["rest_framework.permissions.IsAuthenticated"], list(guards.handler_permissions(access.model, view, "get")))
        self.assertEqual(["rest_framework.permissions.IsAdminUser"], list(guards.handler_permissions(access.model, view, "put")))
        self.assertFalse(guards.staff_only(access.model, view.methods["get"]))
        self.assertTrue(guards.staff_only(access.model, view.methods["put"]))


class Routes(InFolder):
    def test_marks_and_private_rows(self):
        access = self.start({**BASE, "shop/views.py": HEAD + "def show(request, pk):\n    return HttpResponse(Order.objects.get(pk=pk).title)\n\n\n"
                             "def rate(request, pk):\n    return HttpResponse(Rate.objects.get(pk=pk).name)\n",
                             "shop/tests/test_show.py": "def test_show(client):\n    client.get(reverse('order-close', args=[1]))\n"})
        nodes = {node.name: node for node in access.model.tree("shop/views.py").body if hasattr(node, "name")}
        self.assertEqual(("Order (shop/mine.py:6)", ""), endpoint_tests.hands_out_private_row(nodes["show"], "shop/views.py"))
        self.assertEqual(("", ""), endpoint_tests.hands_out_private_row(nodes["rate"], "shop/views.py"))
        marks = endpoint_tests.route_marks(nodes["show"], "shop/views.py")
        self.assertIn(("order-close",), marks)
        for text, named in (("reverse('order-close', args=[1])", True), ("'/orders/%d/close/' % order.pk", True), ("'/orders/%d/' % order.pk", False),
                            ("reverse('order-close-all')", False), ("'/invoices/1/close/'", False)):
            with self.subTest(text):
                self.assertEqual(named, endpoint_tests.names_endpoint((text, ""), marks))
        self.assertEqual(["shop/tests/test_show.py"], list(endpoint_tests.tests_naming(marks)))

    def test_helper_with_a_request_is_no_endpoint(self):
        access = self.start({**BASE, "shop/views.py": HEAD + "def order_page(request, pk):\n    return HttpResponse(Order.objects.get(pk=pk).title)\n",
                             "shop/other.py": "from shop.views import order_page\n\n\ndef page(request, pk):\n    return order_page(request, pk)\n"})
        helper = next(node for node in access.model.tree("shop/views.py").body if getattr(node, "name", "") == "order_page")
        self.assertEqual(("", ""), endpoint_tests.hands_out_private_row(helper, "shop/views.py"))

    def test_check_of_one_part_of_the_address(self):
        """A table of rights that names shop_id says nothing about the row found by pk."""
        access = self.start({**BASE, "shop/views.py": HEAD + "def show(request, shop_id, pk):\n    order = Order.objects.get(pk=pk)\n    return HttpResponse(order.title)\n"})
        function = access.model.function_at(access.model.tree("shop/views.py").body[-1], "shop/views.py")
        for text, covered in (("'shop_id'", False), ("'pk'", True), ("'edit'", True)):
            with self.subTest(text):
                check = ast.parse("allowed({})".format(text)).body[0].value
                self.assertEqual(covered, access.is_covered(check, function, {"order", "pk"}))

    def test_parameter_that_no_route_fills(self):
        """The routes tell only what a handler gets: the parameter of a helper comes from its callers."""
        code = "class OrderView(View):\n    def get(self, request, pk, copy=None):\n        return self.show(copy=1)\n\n    def show(self, copy=None):\n        return copy\n"
        access = self.start({**BASE, "shop/views.py": HEAD.split("class OrderView")[0] + code})
        methods = access.model.class_info("shop.views.OrderView").methods
        self.assertTrue(addresses.never_given(methods["get"], {"copy"}))
        self.assertFalse(addresses.never_given(methods["get"], {"pk"}))
        self.assertFalse(addresses.never_given(methods["show"], {"copy"}))

    def test_keys_of_the_body_a_check_reads(self):
        body = ast.parse('''class Rights:
    tables = {"shop": 1}

    def check(self, request, scope):
        """order"""
        if scope == "create":
            return request.data.get("order")
        return may(request, "bill") and request.data["owner"]
''').body[0]
        self.assertEqual([("bill", ""), ("order", "create"), ("owner", "")], sorted(addresses.keys_in(body, "")))


class Texts(InFolder):
    def test_what_a_helper_gives_back(self):
        source = '''def key(token, size):
    return "key_" + str(token)


def read(token):
    print(key(token, len(token)))
'''
        model = self.start({"app.py": source}).model
        call = next(node for node in ast.walk(model.tree("app.py")) if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "key")
        self.assertEqual({id(call.args[0])}, logged_objects.given_back(call, "app.py"))


if __name__ == "__main__":
    unittest.main()
