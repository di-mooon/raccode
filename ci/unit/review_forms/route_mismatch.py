"""Forms of ROUTE_MISMATCH sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
import runpy
from collections import namedtuple
from pathlib import Path

Form = namedtuple("Form", "rule_id axis_variant expected code path", defaults=("",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

VIEWS = '''from django.http import JsonResponse
from django.views import View
from django.views.decorators.http import require_GET


def home(request):
    return JsonResponse({})


def order_detail(request, pk):
    return JsonResponse({"pk": pk})


@require_GET
def order_list(request):
    return JsonResponse({})


class OrderExport(View):
    def post(self, request):
        return JsonResponse({})
'''
SUPPORT_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n",
    "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n",
    "proj/urls.py": "from django.urls import include, path\n\nfrom shop import views\n\nurlpatterns = [\n    path('', views.home, name='home'),\n"
                    "    path('shop/', include('shop.urls')),\n]\n",
    "shop/urls.py": "from django.urls import path, re_path\n\nfrom shop import views\n\napp_name = 'shop'\nurlpatterns = [\n"
                    "    path('orders/', views.order_list, name='list'),\n    path('orders/<int:pk>/', views.order_detail, name='detail'),\n"
                    "    path('export/', views.OrderExport.as_view(), name='export'),\n]\n",
    "shop/views.py": VIEWS,
    # the code of the forms has a user: names in code nobody runs break nothing and are not told
    "shop/uses.py": "from shop.api import Orders\nfrom shop.links import Go, Page, Start\n\nUSED = [\"shop/page.html\", Orders.note, link, links, go, Orders, Go, Page, Start]\n",
}
CODE = "from django.shortcuts import redirect\nfrom django.urls import reverse, reverse_lazy\n\n\n"
ADMIN_URLS = "from django.contrib import admin\nfrom django.urls import path\n\nurlpatterns = [path('admin/', admin.site.urls)]\n"
LINKS = "shop/links.py"
TEMPLATE = "shop/templates/shop/page.html"


FORMS = [
    Form("ROUTE_MISMATCH/route-name", "naming: reverse without the namespace", FLAGGED, CODE + "def link():\n    return reverse('list')  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "naming: a page of a view whose route stands in a comment", NOT_FLAGGED, {
        "shop/templates/shop/old.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/old.py": "from django.shortcuts import render\n\n\ndef old_orders(request):\n    folder = 'static/shop/old_orders'\n    return render(request, 'shop/old.html', {'folder': folder})\n",
        "shop/more.py": "# path('old/', old_orders, name='old')\nMORE = []\n"}),
    Form("ROUTE_MISMATCH/route-name", "naming: a page of a view that is taken over under another name", FLAGGED, {
        "shop/templates/shop/old.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/old.py": "from django.shortcuts import render\n\n\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n",
        "shop/more.py": "from shop.old import old_orders as orders_view\n\nMORE = [orders_view]\n"}),
    Form("ROUTE_MISMATCH/route-name", "naming: a page of a view that is asked for by a text", FLAGGED, {
        "shop/templates/shop/old.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/old.py": "from django.shortcuts import render\n\n\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n",
        "shop/more.py": "MORE = ['shop.old.old_orders']\n"}),
    Form("ROUTE_MISMATCH/route-name", "naming: the admin page of a model whose base nobody read", NOT_FLAGGED, {
        "proj/urls.py": ADMIN_URLS,
        "shop/links.py": CODE + "def link():\n    return reverse('admin:shop_member_change', args=(1,))  # <-\n",
        "shop/models.py": "from django.db import models\nfrom members.models import AbstractMember\n\n\nclass Order(models.Model):\n    title = models.TextField()\n\n\n"
                          "class Member(AbstractMember):\n    pass\n"}),
    Form("ROUTE_MISMATCH/route-name", "naming: the admin page of a model that is not there", FLAGGED, {
        "proj/urls.py": ADMIN_URLS,
        "shop/links.py": CODE + "def link():\n    return reverse('admin:shop_member_change', args=(1,))  # <-\n",
        "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.TextField()\n"}),
    Form("ROUTE_MISMATCH/route-name", "naming: an application for other projects registers its rows, only the tests mount the admin site", NOT_FLAGGED, {
        "proj/settings.py": "INSTALLED_APPS = ['shop']\n", "tests/__init__.py": "", "tests/urls.py": ADMIN_URLS, "tests/settings.py": "ROOT_URLCONF = 'tests.urls'\nINSTALLED_APPS = ['shop']\n",
        "shop/links.py": CODE + "def link():\n    return reverse('admin:index')  # <-\n",
        "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.TextField()\n",
        "shop/admin.py": "from django.contrib import admin\n\nfrom shop.models import Order\n\n\n@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n    pass\n"}),
    Form("ROUTE_MISMATCH/route-name", "naming: reverse_lazy with a misspelt name", FLAGGED, CODE + "TARGET = reverse_lazy('shop:lists')  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "naming: redirect", FLAGGED, CODE + "def go(request):\n    return redirect('shop:details', pk=1)  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "naming: a template tag", FLAGGED, "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-name", "naming: right names", NOT_FLAGGED, CODE + "def go(request):\n    reverse('home')\n    return redirect('shop:list')\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "naming: redirect to an address", NOT_FLAGGED, CODE + "def go(request):\n    return redirect('/shop/orders/')\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "naming: computed", NOT_FLAGGED, CODE + "def link(name):\n    return reverse('shop:' + name)\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "naming: template with a result kept by as", NOT_FLAGGED, "{% url 'shop:lists' as link %}{% if link %}{{ link }}{% endif %}\n", TEMPLATE),

    Form("ROUTE_MISMATCH/route-arguments", "arguments: missing", FLAGGED, CODE + "def link():\n    return reverse('shop:detail')  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: wrong keyword", FLAGGED, CODE + "def link(order):\n    return reverse('shop:detail', kwargs={'id': order.pk})  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: too many", FLAGGED, CODE + "def link(order):\n    return reverse('shop:list', args=[order.pk])  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: a template tag", FLAGGED, "<a href=\"{% url 'shop:detail' %}\">One</a> {# <- #}\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-arguments", "early return: the decorator has decided the condition", NOT_FLAGGED, CODE + "from django.contrib.auth.decorators import login_required\n\n\n@login_required\ndef go(request):\n    order = Order.objects.get(user=request.user)\n    if request.user.is_authenticated:\n        return None\n    else:\n        return reverse('shop:detail')\n"),
    Form("ROUTE_MISMATCH/route-arguments", "early return: an earlier return has decided the condition", NOT_FLAGGED, CODE + "def go(order):\n    if not order:\n        return ''\n    if order:\n        return order.name\n    else:\n        return reverse('shop:detail')\n"),
    Form("ROUTE_MISMATCH/route-arguments", "early return: the branch that does run", FLAGGED, CODE + "def go(order):\n    if not order:\n        return ''\n    if order:\n        return reverse('shop:detail')  # <-\n    return ''\n"),
    Form("ROUTE_MISMATCH/route-arguments", "early return: the name has a new value by then", FLAGGED, CODE + "def go(order):\n    if not order:\n        return ''\n    order = order.parent\n    if order:\n        return order.name\n    else:\n        return reverse('shop:detail')  # <-\n"),
    Form("ROUTE_MISMATCH/route-arguments", "early return: the line after the return", NOT_FLAGGED, CODE + "def go(order):\n    return order.name\n    return reverse('shop:detail')\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: right ones", NOT_FLAGGED, CODE +
          "def link(order):\n    reverse('shop:detail', args=[order.pk])\n    return reverse('shop:detail', kwargs={'pk': order.pk})\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: an unnamed group beside a named one takes a value too", NOT_FLAGGED, {
        "shop/urls.py": "from django.urls import re_path\n\nfrom shop import views\n\napp_name = 'shop'\nurlpatterns = [re_path(r'^(?P<pk>[0-9]+)/(.*)$', views.order_detail, name='detail')]\n",
        LINKS: CODE + "def link(order):\n    return reverse('shop:detail', args=[order.pk, ''])\n"}),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: an unnamed group beside a named one is left out", FLAGGED, {
        "shop/urls.py": "from django.urls import re_path\n\nfrom shop import views\n\napp_name = 'shop'\nurlpatterns = [re_path(r'^(?P<pk>[0-9]+)/(.*)$', views.order_detail, name='detail')]\n",
        LINKS: CODE + "def link(order):\n    return reverse('shop:detail', args=[order.pk])  # <-\n"}),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: an unnamed group beside a named one, values by name", FLAGGED, {
        "shop/urls.py": "from django.urls import re_path\n\nfrom shop import views\n\napp_name = 'shop'\nurlpatterns = [re_path(r'^(?P<pk>[0-9]+)/(.*)$', views.order_detail, name='detail')]\n",
        LINKS: CODE + "def link(order):\n    return reverse('shop:detail', kwargs={'pk': order.pk})  # <-\n"}),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: an optional unnamed group beside a named one", NOT_FLAGGED, {
        "shop/urls.py": "from django.urls import re_path\n\nfrom shop import views\n\napp_name = 'shop'\nurlpatterns = [re_path(r'^(?P<pk>[0-9]+)/((?P<page>[0-9]+)/)?$', views.order_detail, name='detail')]\n",
        LINKS: CODE + "def link(order):\n    return reverse('shop:detail', kwargs={'pk': order.pk})\n"}),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: a name inside an optional unnamed group", FLAGGED, {
        "shop/urls.py": "from django.urls import re_path\n\nfrom shop import views\n\napp_name = 'shop'\nurlpatterns = [re_path(r'^(?P<pk>[0-9]+)/((?P<page>[0-9]+)/)?$', views.order_detail, name='detail')]\n",
        LINKS: CODE + "def link(order):\n    return reverse('shop:detail', kwargs={'pk': order.pk, 'page': 2})  # <-\n"}),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: computed", NOT_FLAGGED, CODE + "def link(values):\n    return reverse('shop:detail', kwargs=values)\n", LINKS),

    Form("ROUTE_MISMATCH/route-text", "strings: a regular expression in path", FLAGGED, "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [\n    path(r'orders/\\d+/', views.home),  # <-\n]\n", "shop/more_urls.py"),
    Form("ROUTE_MISMATCH/route-text", "strings: converters and a plain dot", NOT_FLAGGED, "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [\n    path('orders/<int:pk>/report.pdf', views.order_detail),\n]\n", "shop/more_urls.py"),

    Form("ROUTE_MISMATCH/route-method", "arguments: a form posts to a view of GET", FLAGGED, "<form method=\"post\" action=\"{% url 'shop:list' %}\"> {# <- #}\n  {% csrf_token %}\n</form>\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-method", "arguments: a link to a view of POST", FLAGGED, "<a href=\"{% url 'shop:export' %}\">Export</a> {# <- #}\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-method", "arguments: a form posts to a view of POST", NOT_FLAGGED, "<form method=\"post\" action=\"{% url 'shop:export' %}\">\n  {% csrf_token %}\n</form>\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-method", "arguments: a view that reads the method itself", NOT_FLAGGED, "<form method=\"post\" action=\"{% url 'home' %}\">\n  {% csrf_token %}\n</form>\n", TEMPLATE),

    Form("ROUTE_MISMATCH/route-address", "strings: written by hand, no such route", FLAGGED, "<a href=\"/shop/order/\">All</a> {# <- #}\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-address", "strings: written by hand, a route has it", NOT_FLAGGED, "<a href=\"/shop/orders/\">All</a>\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-address", "strings: another host, an anchor, a file", NOT_FLAGGED, "<a href=\"https://example.com/x/\">x</a><a href=\"#top\">up</a><a href=\"/static/shop/a.pdf\">a</a>\n", TEMPLATE),

    Form("ROUTE_MISMATCH/viewset-action", "naming: compared with a name that is no action", FLAGGED, "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    def get_permissions(self):\n"
          "        if self.action == 'lst':  # <-\n            return []\n        return super().get_permissions()\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "naming: a list with a name that is no action", FLAGGED, "from rest_framework.viewsets import ReadOnlyModelViewSet\n\n\nclass Orders(ReadOnlyModelViewSet):\n    def get_permissions(self):\n"
          "        if self.action in ('list', 'create'):  # <-\n            return []\n        return super().get_permissions()\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "naming: as_view of a method that is not there", FLAGGED, "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    pass\n\n\n"
          "orders = Orders.as_view({'get': 'lst'})  # <-\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "naming: @action, the standard ones and metadata", NOT_FLAGGED, "from rest_framework.decorators import action\nfrom rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n"
          "    @action(detail=True)\n    def close(self, request, pk=None):\n        return None\n\n    def get_permissions(self):\n"
          "        if self.action in ('list', 'close', 'metadata'):\n            return []\n        return super().get_permissions()\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "naming: a mixin asks for the action of another viewset", NOT_FLAGGED, "from rest_framework.viewsets import ModelViewSet\n\n\nclass OpenMixin:\n    def get_permissions(self):\n"
          "        if self.action == 'close':\n            return []\n        return super().get_permissions()\n\n\n"
          "class Orders(OpenMixin, ModelViewSet):\n    pass\n", "shop/api.py"),

    Form("ROUTE_MISMATCH/route-name", "receiver: reverse of another library", NOT_FLAGGED, "from outside.urls import reverse\n\n\ndef link():\n    return reverse('list')\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "arguments: viewname as a keyword", FLAGGED, CODE + "def link():\n    return reverse(viewname='shop:lists')  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "iteration: in a comprehension", FLAGGED, CODE + "def links(orders):\n    return [reverse('shop:details', args=[item.pk]) for item in orders]  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "binding: success_url of a class", FLAGGED, CODE + "class Page:\n    success_url = reverse_lazy('shop:lists')  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "strings: put together by an f-string", NOT_FLAGGED, CODE + "def link(kind):\n    return reverse(f'shop:{kind}')\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "wrapping: inside of another call", FLAGGED, CODE + "def link(request):\n    return request.build_absolute_uri(reverse('shop:lists'))  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "async: in an async view", FLAGGED, CODE + "async def go(request):\n    return redirect('shop:lists')  # <-\n", LINKS),

    Form("ROUTE_MISMATCH/route-arguments", "naming: the name the route captures", NOT_FLAGGED, CODE + "def go(pk):\n    return redirect('shop:detail', pk=pk)\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "receiver: redirect", FLAGGED, CODE + "def go(request):\n    return redirect('shop:detail')  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "iteration: in a comprehension", FLAGGED, CODE + "def links(orders):\n    return [reverse('shop:list', args=[item.pk]) for item in orders]  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "binding: a starred list", NOT_FLAGGED, CODE + "def link(values):\n    return reverse('shop:detail', args=[*values])\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "strings: keywords by dict()", FLAGGED, CODE + "def link(order):\n    return reverse('shop:detail', kwargs=dict(number=order.pk))  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: given to reverse() itself", FLAGGED, CODE + "def link(order):\n    return reverse('shop:detail', pk=order.pk)  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "wrapping: a query string after it", FLAGGED, CODE + "def link(order):\n    return reverse('shop:detail') + '?all=1'  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-arguments", "async: in an async view", FLAGGED, CODE + "async def go(request):\n    return redirect('shop:detail')  # <-\n", LINKS),

    Form("ROUTE_MISMATCH/route-text", "receiver: a regular expression in re_path", NOT_FLAGGED, "from django.urls import path, re_path\n\nfrom shop import views\n\nurlpatterns = [\n    re_path(r'^orders/\\d+/$', views.home),\n]\n", "shop/more_urls.py"),
    Form("ROUTE_MISMATCH/route-text", "receiver: re_path without ^", FLAGGED, "from django.urls import path, re_path\n\nfrom shop import views\n\nurlpatterns = [\n    re_path(r'orders/', views.home),  # <-\n]\n", "shop/more_urls.py"),
    Form("ROUTE_MISMATCH/route-text", "receiver: re_path without ^ that ends with $ is compared as a whole", NOT_FLAGGED, "from django.urls import path, re_path\n\nfrom shop import views\n\nurlpatterns = [\n    re_path(r'orders/$', views.home),\n]\n", "shop/more_urls.py"),
    Form("ROUTE_MISMATCH/route-text", "arguments: route as a keyword", NOT_FLAGGED, "from django.urls import path, re_path\n\nfrom shop import views\n\nurlpatterns = [\n    path(route='orders/', view=views.home),\n]\n", "shop/more_urls.py"),
    Form("ROUTE_MISMATCH/route-text", "iteration: routes made in a loop", NOT_FLAGGED, "from django.urls import path, re_path\n\nfrom shop import views\n\nurlpatterns = [path(name + '/', views.home) for name in ('a', 'b')]\n", "shop/more_urls.py"),
    Form("ROUTE_MISMATCH/route-text", "binding: added to the list later", FLAGGED, "from django.urls import path, re_path\n\nfrom shop import views\n\nurlpatterns = []\nurlpatterns += [\n    path(r'orders/\\d+/', views.home),  # <-\n]\n", "shop/more_urls.py"),
    Form("ROUTE_MISMATCH/route-text", "wrapping: a decorated view", FLAGGED, "from django.urls import path, re_path\n\nfrom shop import views\n\nurlpatterns = [\n    path(r'orders/\\d+/', views.require_GET(views.home)),  # <-\n]\n", "shop/more_urls.py"),

    Form("ROUTE_MISMATCH/route-method", "wrapping: a comment and verbatim around the tag", NOT_FLAGGED,
         "{% comment %}<a href=\"{% url 'shop:export' %}\">Export</a>{% endcomment %}\n{% verbatim %}<a href=\"{% url 'shop:export' %}\">x</a>{% endverbatim %}\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-address", "arguments: with a query string", NOT_FLAGGED, "<a href=\"/shop/orders/?page=2\">Next</a>\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-address", "wrapping: a part of the address is computed", NOT_FLAGGED, "<a href=\"/shop/{{ kind }}/\">x</a>\n", TEMPLATE),

    Form("ROUTE_MISMATCH/viewset-action", "receiver: action of another object", NOT_FLAGGED, "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    def get_permissions(self):\n        if self.request.action == 'lst':\n            return []\n        return super().get_permissions()\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "arguments: the key of a table", FLAGGED, "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    def get_permissions(self):\n        return {'lst': []}.get(self.action, [])  # <-\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "iteration: in a comprehension", FLAGGED, "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    def get_permissions(self):\n        return [item for item in (1, 2) if self.action == 'lst']  # <-\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "binding: the project gives the viewset this action itself", NOT_FLAGGED, {
        "shop/api.py": "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    def get_permissions(self):\n        if self.action == 'preview':\n            return []\n        return super().get_permissions()\n",
        "shop/related.py": "from shop.api import Orders\n\n\ndef one(request, pk):\n    view = Orders(request=request, action='preview', kwargs={'pk': pk})\n    return view.get_object()\n"}),
    Form("ROUTE_MISMATCH/viewset-action", "strings: compared with a computed text", NOT_FLAGGED, "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    def get_permissions(self):\n        if self.action == 'l' + 'st':\n            return []\n        return super().get_permissions()\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "wrapping: not and a second condition", FLAGGED, "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    def get_permissions(self):\n        if not (self.action == 'lst' and self.request):  # <-\n            return []\n        return super().get_permissions()\n", "shop/api.py"),
    Form("ROUTE_MISMATCH/viewset-action", "async: in an async method", FLAGGED,
         "from rest_framework.viewsets import ModelViewSet\n\n\nclass Orders(ModelViewSet):\n    async def note(self):\n        return self.action == 'lst'  # <-\n", "shop/api.py"),

    Form("ROUTE_MISMATCH/route-name", "wrapping: asked whether the route is there", NOT_FLAGGED, "from django.urls import NoReverseMatch, reverse\n\n\n"
         "def link():\n    try:\n        return reverse('silk:summary')\n    except NoReverseMatch:\n        return ''\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "naming: pattern_name of a view that redirects", FLAGGED, "from django.views.generic import RedirectView\n\n\n"
         "class Start(RedirectView):\n    pattern_name = 'shop:lists'  # <-\n", LINKS),
    Form("ROUTE_MISMATCH/route-name", "naming: LOGIN_URL of the settings", FLAGGED, {
        "proj/settings.py": SUPPORT_FILES["proj/settings.py"] + "LOGIN_URL = 'shop:logn'  # <-\n",
        "shop/closed.py": "from django.contrib.auth.decorators import login_required\n\n\n@login_required\ndef closed(request):\n    return None\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a part of the page under a flag nobody sets", NOT_FLAGGED, {TEMPLATE: '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: rows of a list nobody gives", NOT_FLAGGED, {TEMPLATE: '{% for item in lost_rows %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endfor %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the other half of a flag nobody sets", FLAGGED, {TEMPLATE: '{% if show_sync %}\nx\n{% else %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: after the part under a flag nobody sets", FLAGGED, {TEMPLATE: '{% if show_sync %}\nx\n{% endif %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: not a flag nobody sets", FLAGGED, {TEMPLATE: '{% if not show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: one of two flags is enough", FLAGGED, {TEMPLATE: '{% if show_sync or user %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the flag is set by the code", FLAGGED, {TEMPLATE: '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', "shop/flags.py": "def flags(request):\n    return {'show_sync': True}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the flag is set by the page", FLAGGED, {TEMPLATE: '{% with show_sync=user.is_staff %}{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}{% endwith %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: success_url, and the view decides itself where to go", NOT_FLAGGED, {LINKS: "from django.urls import reverse, reverse_lazy\nfrom django.views.generic import FormView\n\n\nclass Go(FormView):\n    form_class = object\n    success_url = reverse_lazy('shop:lists')  # <-\n\n    def get_success_url(self):\n        success_url = reverse('shop:list')\n        return success_url\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: success_url is read by the method of the view", FLAGGED, {LINKS: "from django.urls import reverse, reverse_lazy\nfrom django.views.generic import FormView\n\n\nclass Go(FormView):\n    form_class = object\n    success_url = reverse_lazy('shop:lists')  # <-\n\n    def get_success_url(self):\n        return super().get_success_url() + '?saved'\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: success_url is replaced before the form is saved", NOT_FLAGGED, {LINKS: "from django.urls import reverse, reverse_lazy\nfrom django.views.generic import FormView\n\n\nclass Go(FormView):\n    form_class = object\n    success_url = reverse_lazy('shop:lists')  # <-\n\n    def form_valid(self, form):\n        self.success_url = self.request.path\n        return super().form_valid(form)\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: success_url is replaced on one of two ways", FLAGGED, {LINKS: "from django.urls import reverse, reverse_lazy\nfrom django.views.generic import FormView\n\n\nclass Go(FormView):\n    form_class = object\n    success_url = reverse_lazy('shop:lists')  # <-\n\n    def form_valid(self, form):\n        if form.changed_data:\n            self.success_url = self.request.path\n        return super().form_valid(form)\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the page of a model that only a form has", NOT_FLAGGED, {
        "shop/templates/shop/order_form.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/forms.py": "from outside import BaseForm\n\n\nclass Go(BaseForm):\n    class Meta:\n        model = Order\n",
        "shop/more.py": "from shop.forms import Go\nUSED = Go\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the page of a model that only a function reads", NOT_FLAGGED, {
        "shop/templates/shop/order_form.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/more.py": "from shop.models import Order\n\n\ndef count():\n    return Order.objects.count()\n\n\nUSED = count\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the page of a model given to as_view()", FLAGGED, {
        "shop/templates/shop/order_form.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/more.py": "from django.views.generic import UpdateView\n\nfrom shop.models import Order\n\nUSED = [UpdateView.as_view(model=Order)]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the page of the model of a view", FLAGGED, {
        "shop/templates/shop/order_form.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/forms.py": "from django.views.generic import UpdateView\n\n\nclass Go(UpdateView):\n    model = Order\n",
        "shop/more.py": "from shop.forms import Go\nUSED = Go\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: two flags nobody sets, one is enough", NOT_FLAGGED, {TEMPLATE: '{% if \'a\' in lost_rights or \'b\' in lost_rights %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "naming: the rest of the name comes from a filter", NOT_FLAGGED, {'shop/templates/shop/page.html': '<a href="{% url \'shop:edit_\'|add:kind %}">All</a> {# <- #}\n'}),
    Form("ROUTE_MISMATCH/route-name", "naming: the list of routes begins with one of a missing module", NOT_FLAGGED, {'proj/urls.py': "from django.urls import include, path\n\nfrom .made_later import urlpatterns\n\nurlpatterns = [path('shop/', include('shop.urls'))] + urlpatterns\n", 'shop/templates/shop/page.html': '<a href="{% url \'later\' %}">All</a> {# <- #}\n'}),
    Form("ROUTE_MISMATCH/route-name", "naming: the list of routes is made of its own parts", FLAGGED, {'proj/urls.py': "from django.urls import include, path\n\nurlpatterns = [path('shop/', include('shop.urls'))]\nurlpatterns = urlpatterns + []\n", 'shop/templates/shop/page.html': '<a href="{% url \'later\' %}">All</a> {# <- #}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the view is only handed on by an import", NOT_FLAGGED, {'shop/templates/shop/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/old.py': "from django.shortcuts import render\n\n\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n", 'shop/more.py': 'from shop.old import old_orders  # noqa: F401\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the view is handed on and used", FLAGGED, {'shop/templates/shop/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/old.py': "from django.shortcuts import render\n\n\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n", 'shop/more.py': 'from shop.old import old_orders  # noqa: F401\n', 'shop/most.py': 'from shop.more import old_orders\n\nMOST = [old_orders]\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: a context processor puts the name of the flag together", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'proj/settings.py': "INSTALLED_APPS = ['shop']\nMIDDLEWARE = []\nROOT_URLCONF = 'proj.urls'\nTEMPLATES = [{'OPTIONS': {'context_processors': ['shop.extra.flags']}}]\n", 'shop/extra.py': "def flags(request):\n    return {f'show_{name}': True for name in request.user.rights}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    return render(request, 'shop/old.html', {})\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a context processor gives other names", NOT_FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'proj/settings.py': "INSTALLED_APPS = ['shop']\nMIDDLEWARE = []\nROOT_URLCONF = 'proj.urls'\nTEMPLATES = [{'OPTIONS': {'context_processors': ['shop.extra.flags']}}]\n", 'shop/flags.py': "def one(request):\n    return {'show_sync': True}\n", 'shop/extra.py': "def flags(request):\n    return {'colour': 'red'}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    return render(request, 'shop/old.html', {})\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a page without a form never asks for the address after it", NOT_FLAGGED, {'shop/links.py': "from django.urls import reverse\nfrom django.views.generic import TemplateView\n\n\nclass Start(TemplateView):\n    template_name = 'shop/page.html'\n\n    def get_success_url(self):\n        return reverse('shop:lists')  # <-\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a view with a form asks for the address after it", FLAGGED, {'shop/links.py': "from django.urls import reverse\nfrom django.views.generic import FormView\n\n\nclass Start(FormView):\n    template_name = 'shop/page.html'\n    form_class = Orders\n\n    def get_success_url(self):\n        return reverse('shop:lists')  # <-\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a page without a form that asks for the address itself", FLAGGED, {'shop/links.py': "from django.urls import reverse\nfrom django.views.generic import TemplateView\n\n\nclass Start(TemplateView):\n    template_name = 'shop/page.html'\n\n    def post(self, request):\n        return redirect(self.get_success_url())\n\n    def get_success_url(self):\n        return reverse('shop:lists')  # <-\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: only a test has the name of the view", NOT_FLAGGED, {'shop/templates/shop/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/old.py': "from django.shortcuts import render\n\n\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n", 'shop/tests/test_old.py': "NAMES = ['old_orders']\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a view of the same name in another module has the route", NOT_FLAGGED, {'shop/templates/shop/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/old.py': "from django.shortcuts import render\n\n\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n", 'shop/newer.py': 'from django.http import JsonResponse\n\n\ndef old_orders(request):\n    return JsonResponse({})\n', 'shop/most.py': 'from shop.newer import old_orders\n\nMOST = [old_orders]\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the view without a route goes to its own name", NOT_FLAGGED, {'shop/templates/shop/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/old.py': "from django.shortcuts import redirect, render\n\n\ndef old_orders(request):\n    if request.POST:\n        return redirect('old_orders')\n    return render(request, 'shop/old.html')\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a class behind a login that nobody routes", NOT_FLAGGED, {'shop/templates/shop/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/old.py': "from django.contrib.auth.decorators import login_required\nfrom django.utils.decorators import method_decorator\nfrom django.views.generic import TemplateView\n\n\n@method_decorator(login_required, name='dispatch')\nclass Old(TemplateView):\n    template_name = 'shop/old.html'\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a class behind a login that has a route", FLAGGED, {'shop/templates/shop/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/old.py': "from django.contrib.auth.decorators import login_required\nfrom django.utils.decorators import method_decorator\nfrom django.views.generic import TemplateView\n\n\n@method_decorator(login_required, name='dispatch')\nclass Old(TemplateView):\n    template_name = 'shop/old.html'\n", 'shop/most.py': 'from shop.old import Old\n\nMOST = [Old.as_view()]\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: LOGIN_URL and the word registration in a text", NOT_FLAGGED, {'proj/settings.py': "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\nLOGIN_URL = 'shop:login'  # <-\n", 'shop/more.py': "NOTE = 'Open registration is closed'\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: LOGIN_URL and an application that logs in", FLAGGED, {'proj/settings.py': "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop', 'mozilla_django_oidc']\nMIDDLEWARE = []\nLOGIN_URL = 'shop:login'  # <-\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: after a return", NOT_FLAGGED, {'shop/off.py': "from django.shortcuts import redirect, render\n\n\ndef off(request):\n    return None\n    return redirect('shop:lists')  # <-\n\n\nUSED = [off]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: after a return of an inner block", FLAGGED, {'shop/off.py': "from django.shortcuts import redirect, render\n\n\ndef off(request):\n    if request.GET:\n        return None\n    return redirect('shop:lists')  # <-\n\n\nUSED = [off]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a helper called only after a return", NOT_FLAGGED, {'shop/off.py': "from django.shortcuts import redirect, render\n\n\ndef send_off():\n    return redirect('shop:lists')  # <-\n\n\ndef off(request):\n    return None\n    return send_off()\n\n\nUSED = [off]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the address of a row nobody asks for", NOT_FLAGGED, {'shop/flow.py': "from django.db import models\nfrom django.urls import reverse\n\n\nclass Flow(models.Model):\n    name = models.CharField(max_length=9)\n\n    def get_absolute_url(self):\n        return reverse('shop:lists')  # <-\n", 'shop/more.py': 'from shop.flow import Flow\n\nUSED = [Flow]\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the address of a row a page asks for", FLAGGED, {'shop/flow.py': "from django.db import models\nfrom django.urls import reverse\n\n\nclass Flow(models.Model):\n    name = models.CharField(max_length=9)\n\n    def get_absolute_url(self):\n        return reverse('shop:lists')  # <-\n", 'shop/more.py': 'from shop.flow import Flow\n\nUSED = [Flow]\n', 'shop/templates/shop/page.html': '<a href="{{ flow.get_absolute_url }}">x</a>\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the address of a row a redirect asks for", FLAGGED, {'shop/flow.py': "from django.db import models\nfrom django.urls import reverse\n\n\nclass Flow(models.Model):\n    name = models.CharField(max_length=9)\n\n    def get_absolute_url(self):\n        return reverse('shop:lists')  # <-\n", 'shop/more.py': "from django.shortcuts import redirect, render\n\n\ndef go(request):\n    from shop.flow import Flow\n    flow = Flow.objects.create(name='x')\n    return redirect(flow)\n\n\nUSED = [go]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the address of a row of the admin", FLAGGED, {'shop/flow.py': "from django.db import models\nfrom django.urls import reverse\n\n\nclass Flow(models.Model):\n    name = models.CharField(max_length=9)\n\n    def get_absolute_url(self):\n        return reverse('shop:lists')  # <-\n", 'shop/admin.py': 'from django.contrib import admin\n\nfrom shop.flow import Flow\n\nadmin.site.register(Flow)\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: an example in a hidden folder", NOT_FLAGGED, {'.tools/examples/off.py': "from django.shortcuts import redirect, render\n\n\ndef off(request):\n    return redirect('shop:lists')  # <-\n\n\nUSED = [off]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a flag of the user nobody defines", NOT_FLAGGED, {'shop/templates/shop/page.html': '{% if user.is_accountant %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: a flag of the user the project defines", FLAGGED, {'shop/templates/shop/page.html': '{% if user.is_accountant %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/person.py': 'def is_accountant(self):\n    return True\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: a flag of the user of Django", FLAGGED, {'shop/templates/shop/page.html': '{% if request.user.is_staff %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: a page nobody names beside a name put together without its folder", NOT_FLAGGED, {'shop/templates/shop/parts/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request, page):\n    return render(request, f'{page}.html')\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a name put together, the folder stands in a text", FLAGGED, {'shop/templates/shop/parts/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request, page):\n    return render(request, f'{page}.html')\n\n\nUSED = [old, 'shop/parts/old']\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a name put together in the folder of the page", FLAGGED, {'shop/templates/shop/parts/old.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request, page):\n    return render(request, f'shop/parts/{page}.html')\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a page of the project in registration/ nobody names", NOT_FLAGGED, {'shop/templates/registration/orders.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: a page of Django in registration/ whose view has a route", FLAGGED, {'shop/templates/registration/password_reset_done.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/more.py': 'from django.contrib.auth.views import PasswordResetDoneView\n\nUSED = [PasswordResetDoneView.as_view()]\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: a page of Django in registration/ without its view", NOT_FLAGGED, {'shop/templates/registration/password_reset_done.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the page after a logout", FLAGGED, {'shop/templates/registration/logged_out.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/more.py': 'from django.contrib.auth.views import LogoutView\n\nUSED = [LogoutView.as_view()]\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: the page after a logout that goes elsewhere", NOT_FLAGGED, {'shop/templates/registration/logged_out.html': '<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n', 'shop/more.py': 'from django.contrib.auth.views import LogoutView\n\nUSED = [LogoutView.as_view()]\n', 'shop/settings.py': "INSTALLED_APPS = ['shop']\nLOGOUT_REDIRECT_URL = '/'\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the view gives a dict made before, without the flag", NOT_FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    data = {'rows': []}\n    return render(request, 'shop/old.html', data)\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a dict made before gets the flag later", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    data = {'rows': []}\n    data['show_sync'] = True\n    return render(request, 'shop/old.html', data)\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a dict made before gets the flag by update()", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    data = {'rows': []}\n    data.update(show_sync=True)\n    return render(request, 'shop/old.html', data)\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a dict made before goes through a helper", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef fill(data):\n    data['show_sync'] = True\n\n\ndef old(request):\n    data = {'rows': []}\n    fill(data)\n    return render(request, 'shop/old.html', data)\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a dict that a function of the project returns has the flag", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\nfrom shop.flags import flags\n\n\ndef old(request):\n    return render(request, 'shop/old.html', {**flags(request), 'rows': []})\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a dict with a key made by the code", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request, key):\n    return render(request, 'shop/old.html', {key: True})\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: all local names go to the page", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    show_sync = True\n    return render(request, 'shop/old.html', locals())\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a second view gives the flag", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    return render(request, 'shop/old.html', {})\n\n\ndef new(request):\n    return render(request, 'shop/old.html', {'show_sync': True})\n\n\nUSED = [old, new]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: get_context_data() without the flag", NOT_FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.views.generic import TemplateView\n\n\nclass Old(TemplateView):\n    template_name = 'shop/old.html'\n\n    def get_context_data(self, **kwargs):\n        data = super().get_context_data(**kwargs)\n        data['rows'] = []\n        return data\n\n\nUSED = [Old.as_view()]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: get_context_data() gives the flag", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.views.generic import TemplateView\n\n\nclass Old(TemplateView):\n    template_name = 'shop/old.html'\n\n    def get_context_data(self, **kwargs):\n        data = super().get_context_data(**kwargs)\n        data['show_sync'] = True\n        return data\n\n\nUSED = [Old.as_view()]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a mixin of the view gives the flag", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.views.generic import TemplateView\n\n\nclass Flags:\n    def get_context_data(self, **kwargs):\n        return super().get_context_data(show_sync=True, **kwargs)\n\n\nclass Old(Flags, TemplateView):\n    template_name = 'shop/old.html'\n\n\nUSED = [Old.as_view()]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a view made of the view gives the flag", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.views.generic import TemplateView\n\n\nclass Old(TemplateView):\n    template_name = 'shop/old.html'\n\n\nclass New(Old):\n    extra_context = {'show_sync': True}\n\n\nUSED = [Old.as_view(), New.as_view()]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the route gives the flag", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.views.generic import TemplateView\n\n\nclass Old(TemplateView):\n    template_name = 'shop/old.html'\n\n\nUSED = [Old.as_view(extra_context={'show_sync': True})]\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the page around gives the flag", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    return render(request, 'shop/around.html', {})\n\n\nUSED = [old]\n", 'shop/templates/shop/around.html': "{% include 'shop/old.html' with show_sync=True %}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the page around has no flag", NOT_FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    return render(request, 'shop/around.html', {})\n\n\nUSED = [old]\n", 'shop/templates/shop/around.html': "{% include 'shop/old.html' %}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a page made of this one gets the flag", FLAGGED, {'shop/templates/shop/old.html': '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', 'shop/flags.py': "def flags(request):\n    return {'show_sync': True}\n", 'shop/more.py': "from django.shortcuts import render\n\n\ndef old(request):\n    return render(request, 'shop/old.html', {})\n\n\ndef new(request):\n    return render(request, 'shop/new.html', {'show_sync': True})\n\n\nUSED = [old, new]\n", 'shop/templates/shop/new.html': "{% extends 'shop/old.html' %}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the view gives the flag", FLAGGED, {"shop/templates/shop/old.html": '{% if show_sync %}\n<a href="{% url \'shop:lists\' %}">All</a> {# <- #}\n{% endif %}\n', "shop/flags.py": "def flags(request):\n    return {'show_sync': True}\n", "shop/more.py": "from django.shortcuts import render\n\n\ndef old(request):\n    return render(request, 'shop/old.html', {'show_sync': True})\n\n\nUSED = [old]\n"}),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: the host of the address is no argument", NOT_FLAGGED, {TEMPLATE: '<a href="{% url \'shop:list\' host \'www\' %}">All</a> {# <- #}\n'}),
    Form("ROUTE_MISMATCH/route-arguments", "arguments: a text too many", FLAGGED, {TEMPLATE: '<a href="{% url \'shop:list\' \'www\' %}">All</a> {# <- #}\n'}),
    Form("ROUTE_MISMATCH/route-name", "execution: success_url gets an end and is read for it", FLAGGED, {LINKS: "from django.urls import reverse, reverse_lazy\nfrom django.views.generic import FormView\n\n\nclass Go(FormView):\n    form_class = object\n    success_url = reverse_lazy('shop:lists')  # <-\n\n    def form_valid(self, form):\n        self.success_url = self.success_url + '?saved'\n        return super().form_valid(form)\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: success_url is replaced, and another method goes there too", FLAGGED, {LINKS: "from django.urls import reverse, reverse_lazy\nfrom django.views.generic import FormView\n\n\nclass Go(FormView):\n    form_class = object\n    success_url = reverse_lazy('shop:lists')  # <-\n\n    def form_valid(self, form):\n        self.success_url = self.request.path\n        return super().form_valid(form)\n\n    def post(self, request):\n        return self.get_success_url()\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a form view with no form", NOT_FLAGGED, {LINKS: "from django.urls import reverse, reverse_lazy\nfrom django.views.generic import FormView\n\n\nclass Go(FormView):\n    success_url = reverse_lazy('shop:lists')  # <-\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: LOGIN_URL, the middleware asks everybody to log in", FLAGGED, {
        "proj/settings.py": SUPPORT_FILES["proj/settings.py"] + "MIDDLEWARE = ['django.contrib.auth.middleware.LoginRequiredMiddleware']\nLOGIN_URL = 'shop:logn'  # <-\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the name of the flag is made by the code, a format text", FLAGGED, {
        TEMPLATE: "{% if show_sync %}\n<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n{% endif %}\n",
        "shop/flags.py": "def flags(names):\n    return {f'show_{name}': True for name in names}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the name of the flag is made by the code, a sum", FLAGGED, {
        TEMPLATE: "{% if show_sync %}\n<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n{% endif %}\n",
        "shop/flags.py": "def flags(names):\n    return {'show_' + name: True for name in names}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the name of the flag is made by the code, its end", FLAGGED, {
        TEMPLATE: "{% if show_sync %}\n<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n{% endif %}\n",
        "shop/flags.py": "def flags(names):\n    return {name + '_sync': True for name in names}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: a form view with no form, another view adds the form", FLAGGED, {
        LINKS: "from django.urls import reverse, reverse_lazy\nfrom django.views.generic import FormView\n\n\nclass Go(FormView):\n    success_url = reverse_lazy('shop:lists')  # <-\n\n\nclass Page(Go):\n    form_class = object\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: LOGIN_URL, and nothing in the project asks a visitor to log in", NOT_FLAGGED, {
        "proj/settings.py": SUPPORT_FILES["proj/settings.py"] + "LOGIN_URL = 'shop:logn'  # <-\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: the list of another module is taken with a star and made longer", NOT_FLAGGED, {
        "proj/base_urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('old/', views.home, name='old')]\n",
        "proj/urls.py": "from django.urls import include, path\n\nfrom .base_urls import *\n\nurlpatterns += [path('shop/', include('shop.urls'))]\n",
        LINKS: CODE + "def link():\n    return reverse('old')\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: a second list of routes chosen by a middleware", NOT_FLAGGED, {
        "proj/public_urls.py": "from django.urls import path\n\nfrom shop import views\n\nurlpatterns = [path('', views.home, name='landing')]\n",
        "proj/hosts.py": "def hosts(request):\n    request.urlconf = 'proj.public_urls'\n",
        LINKS: CODE + "def link():\n    return reverse('landing')\n"}),
    Form("ROUTE_MISMATCH/route-name", "wrapping: a call that gives a list of routes", NOT_FLAGGED, {
        "proj/urls.py": "from django.urls import include, path\n\nfrom sso import client\n\nurlpatterns = [path('sso/', client.get_urls()), path('shop/', include('shop.urls'))]\n",
        LINKS: CODE + "def link():\n    return reverse('sso:login')\n"}),
    Form("ROUTE_MISMATCH/route-name", "wrapping: urlpatterns moved below a prefix by itself", FLAGGED, {
        "proj/urls.py": SUPPORT_FILES["proj/urls.py"] + "patterns = [path('a/', include(urlpatterns))]\npatterns = [path('b/', include(patterns))]\nurlpatterns += patterns\n",
        LINKS: CODE + "def link():\n    return reverse('shop:lists')  # <-\n"}),
    Form("ROUTE_MISMATCH/route-arguments", "strings: a group inside of a group", NOT_FLAGGED, {
        "shop/urls.py": "from django.urls import re_path\n\nfrom shop import views\n\napp_name = 'shop'\n"
                        "urlpatterns = [re_path(r'^(?P<span>(?P<first>\\d+)-\\d+)/$', views.home, name='span')]\n",
        LINKS: CODE + "def link():\n    return reverse('shop:span', kwargs={'span': '1-2'})\n"}),
    Form("ROUTE_MISMATCH/route-method", "wrapping: a script sends the link as POST", NOT_FLAGGED,
         "<a class=\"js-post\" href=\"{% url 'shop:export' %}\">a</a>\n<a @click.prevent=\"send\" href=\"{% url 'shop:export' %}\">b</a>\n"
         "<a class=\"send\" href=\"{% url 'shop:export' %}\">c</a>\n<script>$('.send').on('click', post);</script>\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-method", "binding: post = get in the class", NOT_FLAGGED, {
        "shop/views.py": VIEWS.replace("class OrderExport(View):\n    def post(self, request):\n        return JsonResponse({})\n",
                                       "class OrderExport(View):\n    def post(self, request):\n        return JsonResponse({})\n\n    get = post\n"),
        TEMPLATE: "<a href=\"{% url 'shop:export' %}\">Export</a>\n"}),
    Form("ROUTE_MISMATCH/route-method", "strings: a quote too many before a long menu", FLAGGED,
         "<a href=\"{% url 'home' %}\"\" class=\"brand\">\n" + "<li><a class=\"x\" href=\"{% url 'shop:list' %}\">x</a></li>\n" * 40 +
         "<p>\"</p>\n<a href=\"{% url 'shop:export' %}\">Export</a> {# <- #}\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-address", "receiver: the front server or a middleware answers", NOT_FLAGGED,
         "<a href=\"/\">Start</a>\n<a href=\"/media/{{ photo }}\">Photo</a>\n<a href=\"/flower/\">Queue</a>\n<a href=\"/en/about/\">About</a>\n", TEMPLATE),
    Form("ROUTE_MISMATCH/route-name", "binding: a view nobody routes, under a decorator of the project", NOT_FLAGGED, {
        "shop/templates/shop/old.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/guards.py": "from functools import wraps\n\n\ndef login_in(view):\n    @wraps(view)\n    def inner(request):\n        return view(request)\n    return inner\n", "shop/old.py": "from django.shortcuts import render\n\nfrom shop.guards import login_in\n\n\n@login_in\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: the decorator of the project keeps the view", FLAGGED, {
        "shop/templates/shop/old.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/guards.py": "VIEWS = {}\n\n\ndef login_in(view):\n    VIEWS[view.__name__] = view\n    return view\n", "shop/old.py": "from django.shortcuts import render\n\nfrom shop.guards import login_in\n\n\n@login_in\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: the decorator of the project keeps the function around the view", FLAGGED, {
        "shop/templates/shop/old.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "shop/guards.py": "from functools import wraps\n\nVIEWS = []\n\n\ndef login_in(view):\n    @wraps(view)\n    def inner(request):\n        return view(request)\n    VIEWS.append(inner)\n    return inner\n", "shop/old.py": "from django.shortcuts import render\n\nfrom shop.guards import login_in\n\n\n@login_in\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: {% if False %}", NOT_FLAGGED, {TEMPLATE: "{% if False %}<a href=\"{% url 'shop:lists' %}\">All</a>{% endif %} {# <- #}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: {% if True %}", FLAGGED, {TEMPLATE: "{% if True %}<a href=\"{% url 'shop:lists' %}\">All</a>{% endif %} {# <- #}\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the error of the project is never raised", NOT_FLAGGED, {LINKS: "from django.urls import reverse\n\n\nclass Closed(Exception):\n    pass\n\n\ndef link():\n    try:\n        return open_page()\n    except Closed:\n        return reverse('shop:lists')  # <-\n\n\ndef open_page():\n    return 1\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the error of the project is raised", FLAGGED, {LINKS: "from django.urls import reverse\n\n\nclass Closed(Exception):\n    pass\n\n\ndef link():\n    try:\n        return open_page()\n    except Closed:\n        return reverse('shop:lists')  # <-\n\n\ndef open_page():\n    raise Closed()\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the error is raised on the line of another except", FLAGGED, {LINKS: "from django.urls import reverse\n\n\nclass Closed(Exception):\n    pass\n\n\ndef link():\n    try:\n        return open_page()\n    except Closed:\n        return reverse('shop:lists')  # <-\n\n\ndef open_page():\n    try:\n        return int('a')\n    except ValueError: raise Closed()\n"}),
    Form("ROUTE_MISMATCH/route-name", "execution: the error is taken from a table", FLAGGED, {LINKS: "from django.urls import reverse\n\n\nclass Closed(Exception):\n    pass\n\n\ndef link():\n    try:\n        return open_page()\n    except Closed:\n        return reverse('shop:lists')  # <-\n\n\nERRORS = {404: Closed, 500: OSError}\n\n\ndef open_page():\n    raise ERRORS[404]\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: the error is raised under another name", FLAGGED, {
        **{LINKS: "from django.urls import reverse\n\n\nclass Closed(Exception):\n    pass\n\n\ndef link():\n    try:\n        return open_page()\n    except Closed:\n        return reverse('shop:lists')  # <-\n\n\ndef open_page():\n    return 1\n"}, "shop/more.py": "from shop.links import Closed as Shut\n\n\ndef shut():\n    raise Shut()\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: an admin page of an application without an admin site of its own", NOT_FLAGGED, {"shop/templates/admin/shop/tools.html": "<a href=\"{% url 'admin:shop_member_change' 1 %}\">Admin</a> {# <- #}\n", "shop/tools.py": "PAGE = 'admin/shop/tools.html'\n",
        "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.TextField()\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: a page of the project extends the admin page", FLAGGED, {
        "shop/templates/admin/shop/tools.html": "<a href=\"{% url 'admin:shop_member_change' 1 %}\">Admin</a> {# <- #}\n",
        "shop/templates/shop/page.html": "{% extends 'admin/shop/tools.html' %}\n",
        "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.TextField()\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: the view is routed by a list that grows", FLAGGED, {
        "shop/templates/shop/old.html": "<a href=\"{% url 'shop:lists' %}\">All</a> {# <- #}\n",
        "proj/urls.py": "from django.urls import include, path\n\nfrom shop import views\n\nmore = [path('old/', include('shop.old.urls'))]\nmore += []\n"
                        "urlpatterns = [path('', views.home, name='home'), path('shop/', include('shop.urls')), path('v1/', include((more, 'v1'), namespace='v1'))]\n",
        "shop/old/__init__.py": "", "shop/old/urls.py": "from django.urls import path\n\nfrom shop.old import views\n\nurlpatterns = [path('orders/', views.old_orders)]\n",
        "shop/old/views.py": "from django.shortcuts import render\n\n\ndef old_orders(request):\n    return render(request, 'shop/old.html')\n"}),
    Form("ROUTE_MISMATCH/route-name", "binding: an admin page, and the project has the admin site", FLAGGED, {"proj/urls.py": ADMIN_URLS, "shop/templates/admin/shop/tools.html": "<a href=\"{% url 'admin:shop_member_change' 1 %}\">Admin</a> {# <- #}\n", "shop/tools.py": "PAGE = 'admin/shop/tools.html'\n",
        "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    title = models.TextField()\n"}),
    Form("ROUTE_MISMATCH/route-address", "strings: the text of a route is translated", NOT_FLAGGED, {
        "shop/urls.py": SUPPORT_FILES["shop/urls.py"].replace("import path, re_path\n", "import path, re_path\nfrom django.utils.translation import gettext_lazy as _\n")
                        .replace("urlpatterns = [\n", "urlpatterns = [\n    path(_('about/'), views.home),\n"),
        TEMPLATE: "<a href=\"/shop/about/\">About</a>\n"}),
    Form("ROUTE_MISMATCH/viewset-action", "binding: an action a function makes", NOT_FLAGGED,
         "from rest_framework.viewsets import ModelViewSet\n\nfrom shop.tools import export_action\n\n\nclass Orders(ModelViewSet):\n    export = export_action()\n\n"
         "    def note(self):\n        return self.action == 'export'\n", "shop/api.py"),
]
FORMS += [Form("ROUTE_MISMATCH/route-name", "execution: easy to miss: " + name, FLAGGED, files) for name, files in runpy.run_path(str(Path(__file__).with_name("_easy_to_miss.py")))["ways"](SUPPORT_FILES)]

AXES = {
    "ROUTE_MISMATCH/route-name": {
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python and templates only",
    },
    "ROUTE_MISMATCH/route-arguments": {
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python and templates only",
    },
    "ROUTE_MISMATCH/route-text": {
        "naming": "n/a: the rule reads the text of the route, no name",
        "async": "n/a: a list of routes has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python and templates only",
    },
    "ROUTE_MISMATCH/route-method": {
        "naming": "n/a: the name of the route is read by route-name",
        "receiver": "n/a: a tag of a template has no receiver",
        "iteration": "n/a: a tag in a loop is the same tag",
        "async": "n/a: a template has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python and templates only",
    },
    "ROUTE_MISMATCH/route-address": {
        "naming": "n/a: an address has no name",
        "iteration": "n/a: a tag in a loop is the same tag",
        "binding": "n/a: the address stands in the tag",
        "async": "n/a: a template has no async form",
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python and templates only",
    },
    "ROUTE_MISMATCH/viewset-action": {
        "py2": "n/a: the project model reads Python 3 code only",
        "js": "n/a: Python and templates only",
    },
}
