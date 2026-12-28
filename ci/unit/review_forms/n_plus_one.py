"""Forms of N_PLUS_ONE sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path other_files", defaults=("", ()))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

MODELS = '''from django.db import models


class Customer(models.Model):
    name = models.CharField(max_length=100)


class Order(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")
    total = models.IntegerField(default=0)
    created = models.DateTimeField(auto_now_add=True)
    note = models.TextField(default="")


class Shop(models.Model):
    owner = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="shops")


class Ticket(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="tickets")
    agent = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="tickets_of_agent")
'''
PAGES = '''from shop.models import Order


def page():
    return Order.objects.prefetch_related("tickets__agent")
'''
SUPPORT_FILES = {"shop/lists.py": 'from django.http import JsonResponse\nfrom django.shortcuts import render\nfrom django.urls import path\nfrom django.views.generic import ListView\n\nfrom shop.models import Order\n\n\nclass OrderList(ListView):\n    model = Order\n\n\nclass LoadedOrders(ListView):\n    queryset = Order.objects.select_related("customer")\n    template_name = "shop/loaded.html"\n\n\ndef paid(request):\n    orders = Order.objects.filter(total__gt=0)\n    return render(request, "shop/paid.html", {"orders": orders})\n\n\ndef checkout(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\nurlpatterns = [path("orders/", OrderList.as_view()), path("loaded/", LoadedOrders.as_view()), path("paid/", paid), path("checkout/", checkout)]\n',
                 "shop/__init__.py": "", "shop/models.py": MODELS, "shop/pages.py": PAGES}
HEAD = "from shop.models import Customer, Order\n\n\n"

FORMS = [
    # deferred-field
    Form("N_PLUS_ONE/deferred-field", "naming: only", FLAGGED, HEAD +
         "def notes():\n    for order in Order.objects.only('id'):\n        print(order.note)  # <-\n"),
    Form("N_PLUS_ONE/deferred-field", "receiver: the loop goes over self and saves", NOT_FLAGGED,
         "from django.db import models\nfrom shop.models import Customer\n\n\nclass Basket(models.Model):\n"
         "    customer = models.ForeignKey(Customer, on_delete=models.CASCADE)\n\n"
         "    def __iter__(self):\n        return iter(())\n\n"
         "    def names(self):\n        return [line.product.name for line in self]\n\n"
         "    def renew(self):\n        for line in self:\n            line.fresh = True\n            line.save()\n"),
    Form("N_PLUS_ONE/deferred-field", "naming: defer", FLAGGED, HEAD +
         "def notes():\n    for order in Order.objects.defer('note'):\n        print(order.note)  # <-\n"),
    Form("N_PLUS_ONE/deferred-field", "arguments: field named in only()", NOT_FLAGGED, HEAD +
         "def notes():\n    for order in Order.objects.only('id', 'note'):\n        print(order.note)\n"),
    Form("N_PLUS_ONE/deferred-field", "binding: value set in the loop", NOT_FLAGGED, HEAD +
         "def notes():\n    for order in Order.objects.only('id'):\n        order.note = ''\n"),
    # relation-not-selected
    Form("N_PLUS_ONE/relation-of-every-row", "naming: foreign key", FLAGGED, HEAD +
         "def names():\n    for order in Order.objects.all():\n        print(order.customer.name)  # <-\n"),
    Form("N_PLUS_ONE/relation-of-every-row", "iteration: list comprehension", FLAGGED, HEAD +
         "def names():\n    return [order.customer.name for order in Order.objects.filter(total__gt=0)]  # <-\n"),
    Form("N_PLUS_ONE/relation-of-every-row", "receiver: queryset in a variable", FLAGGED, HEAD +
         "def names():\n    orders = Order.objects.filter(total__gt=0)\n    for order in orders:\n"
         "        print(order.customer.name)  # <-\n"),
    Form("N_PLUS_ONE/relation-not-selected", "naming: a relation name of another model, the loop model has no such field", NOT_FLAGGED, HEAD +
         "def owners():\n    for order in Order.objects.all():\n        print(order.owner)\n"),
    Form("N_PLUS_ONE/relation-not-selected", "naming: key column _id", NOT_FLAGGED, HEAD +
         "def ids():\n    for order in Order.objects.all():\n        print(order.customer_id)\n"),
    Form("N_PLUS_ONE/relation-not-selected", "wrapping: select_related", NOT_FLAGGED, HEAD +
         "def names():\n    for order in Order.objects.select_related('customer'):\n        print(order.customer.name)\n"),
    Form("N_PLUS_ONE/relation-not-selected", "wrapping: data migration", NOT_FLAGGED, HEAD +
         "def forwards(apps, schema_editor):\n    for order in Order.objects.all():\n        print(order.customer.name)\n",
         "shop/migrations/0002_fill_{n}.py"),
    # relation-not-prefetched
    Form("N_PLUS_ONE/relation-not-prefetched", "naming: reverse relation", FLAGGED, HEAD +
         "def totals():\n    for customer in Customer.objects.all():\n        print(list(customer.orders.all()))  # <-\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "arguments: handed to list()", FLAGGED, HEAD +
         "def totals():\n    for customer in Customer.objects.all():\n        rows = list(customer.orders.all())  # <-\n"
         "        print(rows)\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "arguments: handed to a project function that iterates it", FLAGGED,
         HEAD + "def copy_orders(orders):\n    return [order.total for order in orders]\n\n\n"
         "def totals():\n    for customer in Customer.objects.all():\n"
         "        copy_orders(customer.orders.all())  # <-\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "receiver: counted, annotate(Count) is the fix", FLAGGED, HEAD +
         "def report():\n    for customer in Customer.objects.all():\n        print(customer.orders.count())  # <-\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "receiver: ordered after all(), Prefetch(queryset=...) is the fix", FLAGGED, HEAD +
         "def report():\n    for customer in Customer.objects.all():\n        print(list(customer.orders.all().order_by('total')))  # <-\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "receiver: the first of the ordered rows, one query before the loop", FLAGGED, HEAD +
         "def report():\n    for customer in Customer.objects.all():\n        print(customer.orders.all().order_by('total').first())  # <-\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "receiver: all() alone, plain prefetch_related is the fix", FLAGGED, HEAD +
         "def report():\n    for customer in Customer.objects.all():\n        print(list(customer.orders.all()))  # <-\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "binding: OR of lazy querysets", NOT_FLAGGED, HEAD +
         "def orders():\n    rows = Order.objects.none()\n    for customer in Customer.objects.all():\n"
         "        rows |= customer.orders.all()\n    return rows\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "arguments: lazy queryset handed to a job", NOT_FLAGGED, HEAD +
         "def recount(start_job):\n    for customer in Customer.objects.all():\n        start_job(customer.orders.all())\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "naming: write of the relation", NOT_FLAGGED, HEAD +
         "def wipe():\n    for customer in Customer.objects.all():\n        customer.orders.all().delete()\n"),
    Form("N_PLUS_ONE/relation-not-prefetched", "wrapping: prefetch_related", NOT_FLAGGED, HEAD +
         "def totals():\n    for customer in Customer.objects.prefetch_related('orders'):\n"
         "        print(list(customer.orders.all()))\n"),
    Form("N_PLUS_ONE/relation-not-selected", "wrapping: read only in the except branch that ends the loop", NOT_FLAGGED, HEAD +
         "def check(orders):\n    for order in Order.objects.all():\n        try:\n            order.check()\n"
         "        except ValueError as error:\n"
         "            raise ValueError(f\"{order.customer.name}: {error}\") from error\n"),
    Form("N_PLUS_ONE/relation-not-selected", "wrapping: read in the except branch that goes on with the loop", FLAGGED, HEAD +
         "def check(orders):\n    for order in Order.objects.all():\n        try:\n            order.check()\n"
         "        except ValueError as error:\n"
         "            log(f\"{order.customer.name}: {error}\")  # <-\n"),
    Form('N_PLUS_ONE/relation-not-selected', 'iteration: a small slice of the rows', NOT_FLAGGED, "from shop.models import Customer, Order\n\n\ndef recent():\n    for order in Order.objects.order_by('-id')[:3]:\n        print(order.customer.name)\n"),
    Form('N_PLUS_ONE/relation-not-selected', 'iteration: a slice of the rows (no source that grows with a table)', NOT_FLAGGED, "from shop.models import Customer, Order\n\n\ndef recent():\n    for order in Order.objects.order_by('-id')[:500]:\n        print(order.customer.name)\n"),
    Form('N_PLUS_ONE/relation-not-selected', "iteration: rows of a parameter (the caller's rows, no proof)", NOT_FLAGGED, 'from shop.models import Customer, Order\n\n\ndef names(orders):\n    for order in orders:\n        print(order.customer.name)\n'),
    Form('N_PLUS_ONE/relation-not-selected', 'iteration: rows of one parent (a foreign key filter)', NOT_FLAGGED, 'from shop.models import Customer, Order, Shop\n\n\ndef shops(customer):\n    for shop in Shop.objects.filter(owner=customer):\n        print(shop.owner.name)\n'),
    Form('N_PLUS_ONE/source-not-proven', 'iteration: rows not proven to grow with a table (a slice)', FLAGGED, "from shop.models import Customer, Order\n\n\ndef recent():\n    for order in Order.objects.order_by('-id')[:500]:\n        print(order.customer.name)  # <-\n"),
    Form('N_PLUS_ONE/rows-of-one-object', 'iteration: a filter by one parent', FLAGGED, 'from shop.models import Customer, Order, Shop\n\n\ndef shops(customer):\n    for shop in Shop.objects.filter(owner=customer):\n        print(shop.owner.name)  # <-\n'),
    Form('N_PLUS_ONE/rows-of-one-object', 'receiver: the related manager sets the parent on each row, no query', NOT_FLAGGED, 'from shop.models import Customer, Order\n\n\ndef names(customer: Customer):\n    for order in customer.order_set.all():\n        print(order.customer.name)\n'),
    Form('N_PLUS_ONE/source-not-proven', 'wrapping: a test file (a fact: a few rows), no finding', NOT_FLAGGED, 'from shop.models import Customer, Order, Shop\n\n\ndef test_shops(customer):\n    for shop in Shop.objects.filter(owner=customer):\n        print(shop.owner.name)\n', 'shop/tests/test_{n}.py'),
    Form('N_PLUS_ONE/relation-of-every-row', 'wrapping: a helper elsewhere copies the loaded relations of one row to another', FLAGGED, 'from shop.models import Asset, Customer, Line, Order, Payment\n\n\ndef copy_loaded(source, target):\n    for name, row in source._state.fields_cache.items():\n        target._state.fields_cache.setdefault(name, row)\n\n\ndef names():\n    result = []\n    for order in Order.objects.all():\n        result.append(order.customer.name)  # <-\n    return result\n'),
    Form('N_PLUS_ONE/one-condition-open', 'wrapping: another function loads the relation behind the same rows', FLAGGED, 'from shop.models import Customer, Order, Ticket\n\n\ndef show(order: Order):\n    for ticket in order.tickets.all():\n        print(ticket.agent.name)  # <-\n'),
    Form('N_PLUS_ONE/one-condition-open', 'wrapping: the function itself loads the relation behind the rows', NOT_FLAGGED, 'from shop.models import Customer, Order, Ticket\n\n\ndef show(pk):\n    order = Order.objects.prefetch_related("tickets__agent").get(pk=pk)\n    for ticket in order.tickets.all():\n        print(ticket.agent.name)\n'),
    Form('N_PLUS_ONE/relation-not-selected', 'binding: prefetch_related_objects() of the rows of the loop', NOT_FLAGGED, "from django.db.models import prefetch_related_objects\nfrom shop.models import Customer, Order\n\n\ndef names():\n    orders = list(Order.objects.all())\n    prefetch_related_objects(orders, 'customer')\n    return [order.customer.name for order in orders]\n"),
    Form('N_PLUS_ONE/relation-of-every-row', 'binding: prefetch_related_objects() of other rows', FLAGGED, "from django.db.models import prefetch_related_objects\nfrom shop.models import Customer, Order\n\n\ndef names():\n    recent = Order.objects.filter(total=1)\n    prefetch_related_objects(recent, 'customer')\n    for order in Order.objects.all():\n        print(order.customer.name)  # <-\n"),
    Form('N_PLUS_ONE/one-condition-open', 'binding: prefetch_related_objects() under a switch', FLAGGED, "from django.db.models import prefetch_related_objects\nfrom shop.models import Customer, Order\n\n\ndef names(few):\n    orders = list(Order.objects.all())\n    if few:\n        prefetch_related_objects(orders, 'customer')\n    for order in orders:\n        print(order.customer.name)  # <-\n"),
    Form('N_PLUS_ONE/relation-not-prefetched', 'binding: the name of the rows gets a filtered value of itself', FLAGGED, 'from shop.models import Customer, Order\n\n\ndef totals(paid):\n    for customer in Customer.objects.all():\n        orders = customer.orders.all()  # <-\n        if paid:\n            orders = orders.filter(total=1)\n        print(list(orders))\n'),
    Form('N_PLUS_ONE/one-condition-open', 'binding: the rows of one parent joined with others by union()', FLAGGED, 'from shop.models import Customer, Order\n\n\ndef names(customer_id):\n    customer = Customer.objects.get(pk=customer_id)\n    for order in customer.orders.all().union(Order.objects.filter(total=1)):\n        print(order.customer.name)  # <-\n'),
    Form('N_PLUS_ONE/one-condition-open', 'binding: prefetch_related_objects() and then a filtered queryset of the same name', FLAGGED, "from django.db.models import prefetch_related_objects\nfrom shop.models import Customer, Order\n\n\ndef names():\n    rows = Customer.objects.all()\n    prefetch_related_objects(rows, 'orders')\n    for customer in rows.filter(name='x'):\n        print(list(customer.orders.all()))  # <-\n"),
    Form('N_PLUS_ONE/relation-not-prefetched', 'binding: prefetch_related_objects() of one row in the loop', FLAGGED, "from django.db.models import prefetch_related_objects\nfrom shop.models import Customer, Order\n\n\ndef names():\n    for customer in Customer.objects.all():\n        prefetch_related_objects([customer], 'orders')\n        print(list(customer.orders.all()))  # <-\n"),
    Form('N_PLUS_ONE/relation-over-long-list', 'iteration: every open order of a table that requests fill', FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef totals(request, customer):\n    for order in Order.objects.filter(total=1):\n        print(order.customer.name)  # <-\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'iteration: the read stands under a condition', FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef totals(request, customer):\n    for order in Order.objects.all():\n        if order.total:\n            print(order.customer.name)  # <-\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('N_PLUS_ONE/relation-not-selected', 'iteration: a Q object may narrow the rows to one parent', FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\nfrom django.db import models\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef totals(request, customer):\n    for order in Order.objects.filter(models.Q(customer=customer)):\n        print(order.customer.name)  # <-\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('N_PLUS_ONE/relation-of-every-row', 'iteration: rows of one parent (a foreign key filter)', NOT_FLAGGED, 'from shop.models import Customer, Order, Shop\n\n\ndef shops(customer):\n    for shop in Shop.objects.filter(owner=customer):\n        print(shop.owner.name)\n'),
    Form('N_PLUS_ONE/relation-in-template', 'receiver: the rows of a ListView', FLAGGED, '<ul>\n{% for order in object_list %}\n<li>{{ order.customer.name }}</li>  <!-- <- -->\n{% endfor %}\n</ul>\n', 'shop/templates/shop/order_list.html'),
    Form('N_PLUS_ONE/relation-in-template', 'receiver: the rows a function gives to render()', FLAGGED, '<ul>\n{% for order in orders %}\n<li>{{ order.tickets.count }}</li>  <!-- <- -->\n{% endfor %}\n</ul>\n', 'shop/templates/shop/paid.html'),
    Form('N_PLUS_ONE/relation-in-template', 'wrapping: select_related in the view', NOT_FLAGGED, '<ul>\n{% for order in object_list %}\n<li>{{ order.customer.name }}</li>\n{% endfor %}\n</ul>\n', 'shop/templates/shop/loaded.html'),
    Form('N_PLUS_ONE/relation-in-template', 'wrapping: in a comment and in a condition behind another block', NOT_FLAGGED, '{% for order in object_list %}\n{# {{ order.customer.name }} #}\n{% if order.paid %}{% blocktrans %}Paid{% endblocktrans %}{{ order.customer.name }}{% endif %}\n{% endfor %}\n', 'shop/templates/shop/order_list.html'),
    Form('N_PLUS_ONE/relation-in-template', 'iteration: a loop over a slice, then a plain one', FLAGGED, '{% for order in object_list|slice:":5" %}\n{{ order.customer.name }}\n{% endfor %}\n{% for order in object_list %}\n{{ order.customer.name }}  <!-- <- -->\n{% endfor %}\n', 'shop/templates/shop/order_list.html'),
    Form('N_PLUS_ONE/relation-in-template', 'naming: a template no view names', NOT_FLAGGED, '<ul>\n{% for order in orders %}\n<li>{{ order.customer.name }}</li>\n{% endfor %}\n</ul>\n', 'shop/templates/shop/unknown.html'),
    Form('N_PLUS_ONE/relation-over-long-list', 'binding: the orders of one customer', NOT_FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef totals(request, customer):\n    for order in Order.objects.filter(customer=customer):\n        print(order.customer.name)\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'wrapping: a mail in each pass costs more than the query', NOT_FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef totals(request, customer):\n    for order in Order.objects.all():\n        send_mail(\'paid\', order.customer.name)\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'iteration: the votes of a poll', FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    Vote.objects.create(poll_id=poll, user=request.user)\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]  # <-\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'binding: the variable whose rows a loop before has loaded', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    Vote.objects.create(poll_id=poll, user=request.user)\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    votes = poll.votes.select_related(\'user\')\n    names = {vote.user.username for vote in votes}\n    for vote in votes:\n        print(vote.user.username, names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'arguments: the one person who votes', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    Vote.objects.create(poll_id=poll, user=request.user)\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    for vote in poll.votes.filter(user=request.user):\n        print(vote.user.username)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'receiver: the parent is the private thing of one person', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="polls")\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    Vote.objects.create(poll_id=poll, user=request.user)\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    for vote in poll.votes.all():\n        print(vote.user.username)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'receiver: somebody picks the people of the poll', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    Vote.objects.create(poll_id=poll, user_id=request.POST[\'chosen\'])\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'arguments: what is open at this moment', NOT_FLAGGED, 'from django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer, Line, Order\n\n\ndef add_order(request):\n    Order.objects.create(customer_id=request.POST["customer"], total=1)\n    return JsonResponse({})\n\n\ndef totals(request, customer):\n    for order in Order.objects.filter(created__gte=customer):\n        print(order.customer.name)\n    return JsonResponse({})\n\n\nurlpatterns = [path("add/", add_order), path("totals/", totals)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'inheritance: perform_create() saves the vote of the visitor', FLAGGED, 'from rest_framework import generics, serializers\nfrom django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass VoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Vote\n        fields = ["poll"]\n\n\nclass VoteCreate(generics.CreateAPIView):\n    queryset = Vote.objects.all()\n    serializer_class = VoteSerializer\n\n    def perform_create(self, serializer):\n        serializer.save(user=self.request.user)\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]  # <-\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", VoteCreate.as_view()), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'inheritance: perform_create() saves the vote of a chosen user', NOT_FLAGGED, 'from rest_framework import generics, serializers\nfrom django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\nclass VoteSerializer(serializers.ModelSerializer):\n    class Meta:\n        model = Vote\n        fields = ["poll"]\n\n\nclass VoteCreate(generics.CreateAPIView):\n    queryset = Vote.objects.all()\n    serializer_class = VoteSerializer\n\n    def perform_create(self, serializer):\n        serializer.save(user_id=self.request.data[\'user\'])\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", VoteCreate.as_view()), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'arguments: user_id', FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    Vote.objects.create(poll_id=poll, user_id=request.user.id)\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]  # <-\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'binding: the visitor is only asked for his rights', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    if Vote.objects.filter(poll_id=poll, user=request.user).exists():\n        Vote.objects.create(poll_id=poll, user=User.objects.get(pk=request.POST[\'user\']))\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'binding: a friend the visitor picks', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    friend = User.objects.exclude(pk=request.user.pk).get(pk=request.POST[\'friend\'])\n    Vote.objects.create(poll_id=poll, user=friend)\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'binding: only the note of the change names the visitor', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    Vote.objects.create(poll_id=poll, user=User.objects.get(pk=request.POST[\'user\']))\n    Log.objects.create(user=request.user, text=\'added\')\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-crowd', 'binding: the name of the visitor is given to a chosen user', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\nfrom shop.models import Customer\n\n\nclass Poll(models.Model):\n    title = models.CharField(max_length=100)\n\n\nclass Vote(models.Model):\n    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")\n    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="votes")\n    created = models.DateTimeField(auto_now_add=True)\n\n\ndef vote(request, poll):\n    user = request.user\n    print(user)\n    user = User.objects.get(pk=request.POST[\'user\'])\n    Vote.objects.create(poll_id=poll, user=user)\n    return JsonResponse({})\n\n\ndef results(request, pk):\n    poll = Poll.objects.get(pk=pk)\n    names = [vote.user.username for vote in poll.votes.all()]\n    print(names)\n    return JsonResponse({})\n\n\nurlpatterns = [path("vote/<int:poll>/", vote), path("results/<int:pk>/", results)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'wrapping: a step of the project returns the filtered rows by name', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\n\nclass NoteManager(models.Manager):\n    def listed(self, page):\n        notes = self.filter(object_id=page)\n        return notes\n\n\nclass Note(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE)\n    object_id = models.IntegerField()\n    created = models.DateTimeField(auto_now_add=True)\n    objects = NoteManager()\n\n\ndef write(request, page):\n    Note.objects.create(author=request.user, object_id=page)\n    return JsonResponse({})\n\n\ndef show(request, page):\n    return JsonResponse({"names": [note.author.username for note in Note.objects.listed(page)]})\n\n\nurlpatterns = [path("<int:page>/write/", write), path("<int:page>/", show)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'wrapping: a step of the project returns all rows by name', FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\n\nclass NoteManager(models.Manager):\n    def listed(self, page):\n        notes = self.order_by("created")\n        return notes\n\n\nclass Note(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE)\n    object_id = models.IntegerField()\n    created = models.DateTimeField(auto_now_add=True)\n    objects = NoteManager()\n\n\ndef write(request, page):\n    Note.objects.create(author=request.user, object_id=page)\n    return JsonResponse({})\n\n\ndef show(request, page):\n    return JsonResponse({"names": [note.author.username for note in Note.objects.listed(page)]})  # <-\n\n\nurlpatterns = [path("<int:page>/write/", write), path("<int:page>/", show)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'wrapping: only the staff adds the rows, behind a decorator', NOT_FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\n\nclass NoteManager(models.Manager):\n    def listed(self, page):\n        notes = self.order_by("created")\n        return notes\n\n\nclass Note(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE)\n    object_id = models.IntegerField()\n    created = models.DateTimeField(auto_now_add=True)\n    objects = NoteManager()\n\n\ndef manager_required(view):\n    return view\n\n\n@manager_required\ndef write(request, page):\n    Note.objects.create(author=request.user, object_id=page)\n    return JsonResponse({})\n\n\ndef show(request, page):\n    return JsonResponse({"names": [note.author.username for note in Note.objects.listed(page)]})\n\n\nurlpatterns = [path("<int:page>/write/", write), path("<int:page>/", show)]\n'),
    Form('N_PLUS_ONE/relation-over-long-list', 'wrapping: a step of the project filters only when it is asked to', FLAGGED, 'from django.contrib.auth.models import User\nfrom django.db import models\nfrom django.http import JsonResponse\nfrom django.urls import path\n\n\nclass NoteManager(models.Manager):\n    def listed(self, page, who=None):\n        notes = self.all()\n        if who:\n            notes = notes.filter(author=who)\n        return notes\n\n\nclass Note(models.Model):\n    author = models.ForeignKey(User, on_delete=models.CASCADE)\n    object_id = models.IntegerField()\n    created = models.DateTimeField(auto_now_add=True)\n    objects = NoteManager()\n\n\ndef write(request, page):\n    Note.objects.create(author=request.user, object_id=page)\n    return JsonResponse({})\n\n\ndef show(request, page):\n    return JsonResponse({"names": [note.author.username for note in Note.objects.listed(page)]})  # <-\n\n\nurlpatterns = [path("<int:page>/write/", write), path("<int:page>/", show)]\n'),
]

# ---------- several queries of one loop: one finding, and a comment turns off only the query it stands at ----------
FORMS += [
    Form("N_PLUS_ONE/relation-not-selected", "wrapping: " + name, FLAGGED if "<-" in code else NOT_FLAGGED,
         "from shop.models import Ticket\n\n\ndef names():\n    found = []\n    for ticket in Ticket.objects.all():\n" + code + "    return found\n")
    for name, code in (
        ("two queries of one loop, the first is told", "        found.append(ticket.order.note)  # <-\n        found.append(ticket.agent.name)\n"),
        ("the first of two queries has a noqa", "        found.append(ticket.order.note)  # noqa: RVC061\n        found.append(ticket.agent.name)  # <-\n"),
        ("the second of two queries has a noqa", "        found.append(ticket.order.note)  # <-\n        found.append(ticket.agent.name)  # noqa: RVC061\n"),
        ("both queries have a noqa", "        found.append(ticket.order.note)  # noqa: RVC061\n        found.append(ticket.agent.name)  # noqa: RVC061\n"),
    )
]

AXES = {'N_PLUS_ONE/relation-over-crowd': {'naming': 'n/a: the same check as relation-over-long-list, whose forms have it', 'arguments': 'n/a: the same check as relation-over-long-list, whose forms have it', 'binding': 'n/a: the same check as relation-over-long-list, whose forms have it', 'strings': 'n/a: the same check as relation-over-long-list, whose forms have it', 'wrapping': 'n/a: the same check as relation-over-long-list, whose forms have it', 'async': 'n/a: the same check as relation-over-long-list, whose forms have it', 'py2': 'n/a: the same check as relation-over-long-list, whose forms have it', 'js': 'n/a: the same check as relation-over-long-list, whose forms have it'},
    'N_PLUS_ONE/relation-over-long-list': {'naming': 'n/a: the same check as relation-of-every-row and relation-not-selected, whose forms have it', 'receiver': 'n/a: the same check as relation-of-every-row and relation-not-selected, whose forms have it', 'strings': 'n/a: the same check as relation-of-every-row and relation-not-selected, whose forms have it', 'async': 'n/a: the same check as relation-of-every-row and relation-not-selected, whose forms have it', 'py2': 'n/a: the same check as relation-of-every-row and relation-not-selected, whose forms have it', 'js': 'n/a: the same check as relation-of-every-row and relation-not-selected, whose forms have it'},
    "N_PLUS_ONE/admin-list": {
        "async": "n/a: a column of the admin is not async",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django ORM is Python only",
    },
    "N_PLUS_ONE/api-list": {
        "async": "n/a: a property is not async",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django ORM is Python only",
        "arguments": "n/a: a field has no arguments that change what is read",
        "iteration": "n/a: the reader of the rows is the one of admin-list",
        "binding": "n/a: the reader of the rows is the one of admin-list",
        "strings": "n/a: the reader of the rows is the one of admin-list",
    },
'N_PLUS_ONE/relation-in-template': {'arguments': 'n/a: no arguments in a template',
            'binding': 'n/a: {% with %} names are not followed',
            'strings': 'n/a: no text is built',
            'async': 'n/a: a template is not async',
            'py2': 'n/a: a template has no Python',
            'js': 'n/a: Django templates only'},
        'N_PLUS_ONE/relation-of-every-row': {'naming': 'n/a: the same check as relation-not-selected, whose forms have it',
            'receiver': 'n/a: the same check as relation-not-selected, whose forms have it',
            'arguments': 'n/a: the same check as relation-not-selected, whose forms have it',
            'binding': 'n/a: the same check as relation-not-selected, whose forms have it',
            'strings': 'n/a: the same check as relation-not-selected, whose forms have it',
            'wrapping': 'n/a: the same check as relation-not-selected, whose forms have it',
            'async': 'n/a: the same check as relation-not-selected, whose forms have it',
            'py2': 'n/a: the same check as relation-not-selected, whose forms have it',
            'js': 'n/a: the same check as relation-not-selected, whose forms have it'},
        'N_PLUS_ONE/one-condition-open': {
        'arguments': 'n/a: the arguments do not change what is proven',
        'async': 'n/a: async ORM methods (aget, acount) are not in the ORM method sets yet',
        'binding': 'n/a: one binding helper for all sub-rules',
        'js': 'n/a: Django ORM is Python only',
        'naming': 'n/a: the names are those of the other sub-rules',
        'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
        'strings': 'n/a: no text is built',
        'receiver': 'n/a: one receiver test for all sub-rules',
        'iteration': 'n/a: one iteration helper for all sub-rules',
    },
    "N_PLUS_ONE/deferred-field": {
        "strings": "n/a: no text is built; the attribute name decides the form",
        "async": "n/a: async for over a queryset is not tracked as a loop of rows yet",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django ORM is Python only",
        "receiver": "n/a: the loop helper is shared with relation-not-selected (queryset in a variable)",
        "iteration": "n/a: the loop helper is shared with relation-not-selected (comprehension)",
        "wrapping": "n/a: the wrapping exemptions are shared with relation-not-selected",
    },
    "N_PLUS_ONE/relation-not-selected": {'receiver': 'n/a: the forms of relation-of-every-row',
        "strings": "n/a: no text is built; the attribute name decides the form",
        "async": "n/a: async for over a queryset is not tracked as a loop of rows yet",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django ORM is Python only",
        "arguments": "n/a: an attribute read has no arguments",
        "binding": "n/a: binding forms are those of relation-not-prefetched (the same relation_not_read_here helper)",
    },
    "N_PLUS_ONE/relation-not-prefetched": {
        "strings": "n/a: no text is built; the attribute name decides the form",
        "async": "n/a: async for over a queryset is not tracked as a loop of rows yet",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: Django ORM is Python only",
        "receiver": "n/a: the loop helper is shared with relation-not-selected (queryset in a variable)",
        "iteration": "n/a: the loop helper is shared with relation-not-selected (comprehension)",
    },
 'N_PLUS_ONE/rows-of-one-object': {'arguments': 'n/a: the arguments do not change whose rows they are',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'binding': 'n/a: the binding is the one of the other sub-rules',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the query or read is the one of the other sub-rules; only the source of the '
            'rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built',
  'wrapping': 'n/a: the wrapping exemptions are shared with the other sub-rules'},
 'N_PLUS_ONE/source-not-proven': {'arguments': 'n/a: the arguments do not change whether the source is proven',
  'async': 'n/a: async ORM methods are not in the ORM method sets yet',
  'binding': 'n/a: the binding is the one of the other sub-rules',
  'js': 'n/a: Django ORM is Python only',
  'naming': 'n/a: the form of the query or read is the one of the other sub-rules; only the source of the '
            'rows decides',
  'py2': 'n/a: a file that does not parse under Python 3 is not checked by the AST checks',
  'receiver': 'n/a: the receiver is the one of the other sub-rules',
  'strings': 'n/a: no text is built'}}


# admin-list and api-list: a shop with an admin, a page that makes rows and the settings
LIST_MODELS = '''from django.contrib.auth.models import User
from django.db import models


class City(models.Model):
    name = models.CharField(max_length=100)


class Customer(models.Model):
    name = models.CharField(max_length=100)
    city = models.ForeignKey(City, on_delete=models.CASCADE)

    def __str__(self):
        return f"{self.name}, {self.city.name}"


class Order(models.Model):
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="orders")
    closed_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    total = models.IntegerField(default=0)

    def __str__(self):
        return "Order {}".format(self.pk)

    @property
    def city_name(self):
        return self.customer.city.name

    @property
    def is_paid(self):
        return self.payments.exists()

    @property
    def double(self):
        return self.total * 2

    def buyer_name(self):
        return self.customer.name


class Payment(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")
    amount = models.IntegerField(default=0)

    def __str__(self):
        return "{} of {}".format(self.amount, self.order.customer.name)


class Kind(models.Model):
    parent = models.ForeignKey("self", null=True, on_delete=models.CASCADE)
    title = models.CharField(max_length=50)
'''
LIST_VIEWS = '''from django.http import JsonResponse

from shop.models import Customer, Order, Payment


def place(request):
    customer = Customer.objects.create(name=request.POST["name"], city_id=1)
    order = Order.objects.create(customer=customer, total=1)
    Payment.objects.create(order=order, amount=1)
    return JsonResponse({"id": order.pk})
'''
LIST_URLS = '''from django.urls import path

from shop import views

urlpatterns = [path("place/", views.place)]
'''
LIST_SETTINGS = '''INSTALLED_APPS = ["django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes", "rest_framework", "shop"]
ROOT_URLCONF = "shop.urls"
DATABASES = {}
'''
LIST_FILES = {"shop/__init__.py": "", "shop/models.py": LIST_MODELS, "shop/views.py": LIST_VIEWS, "shop/urls.py": LIST_URLS, "config/settings.py": LIST_SETTINGS}
ADMIN_HEAD = "from django.contrib import admin\nfrom django.db import models\nfrom shop.models import Customer, Kind, Order, Payment\n\n\n"
ADMIN = ADMIN_HEAD + "@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n"
BUYER = "    def buyer(self, order):\n        return order.customer.name\n"
OLD, NEW = {"requirements.txt": "Django==5.2.3\n"}, {"requirements.txt": "Django==6.1.0\n"}


def columns(names, mark=True):
    return "    list_display = {}{}\n".format(names, "  # <-" if mark else "")


LIST_API = '''from rest_framework import serializers, viewsets

from shop.models import Order


class OrderSerializer(serializers.ModelSerializer):
{fields}
    class Meta:
        model = Order
        fields = {names}


class OrderViewSet(viewsets.ModelViewSet):{mark}
    queryset = Order.objects.{rows}
    serializer_class = OrderSerializer
'''


def api(names, rows="all()", fields="", mark=""):
    return LIST_API.format(names=names, rows=rows, fields=fields, mark=mark)


MARK = "  # <-"
QUERYSET = "class OrderQuerySet(models.QuerySet):\n    def paid(self):\n        return self.filter(total__gt=0)\n\n"
BY_TEXT = "from django.apps import apps\nfrom django.contrib import admin\n\nOrder = apps.get_model({})\n\n\n@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n"
MIXED = ADMIN_HEAD + "from shop.columns import Buyer\n\n\n@admin.register(Order)\nclass OrderAdmin(Buyer, admin.ModelAdmin):\n"


def with_manager(classes, value):
    """The models of the shop with these classes before Order and objects = value in it."""
    return {"shop/models.py": LIST_MODELS.replace("class Order(models.Model):\n", classes + "\n\nclass Order(models.Model):\n    objects = " + value + "\n")}


LIST_FORMS = [
    # what a column reads
    Form("N_PLUS_ONE/admin-list", "receiver: method of the admin", FLAGGED, ADMIN + columns("('id', 'buyer')") + "\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "binding: a local name", FLAGGED, ADMIN + columns("('id', 'buyer')") + "\n    def buyer(self, order):\n        customer = order.customer\n        return customer.name\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: function of the module", FLAGGED, ADMIN_HEAD + "def buyer(order):\n    return order.customer.name\n\n\n@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n" + columns("('id', buyer)")),
    Form("N_PLUS_ONE/admin-list", "receiver: property of the model", FLAGGED, ADMIN + columns("['id', 'city_name']")),
    Form("N_PLUS_ONE/admin-list", "receiver: method of the model", FLAGGED, ADMIN + columns("['id', 'buyer_name']")),
    Form("N_PLUS_ONE/admin-list", "strings: text of the object, no list_display", FLAGGED, ADMIN_HEAD + "@admin.register(Payment)\nclass PaymentAdmin(admin.ModelAdmin):  # <-\n    search_fields = ('amount',)\n"),
    Form("N_PLUS_ONE/admin-list", "strings: text of the object, no admin class", FLAGGED, ADMIN_HEAD + "admin.site.register(Payment)  # <-\n"),
    Form("N_PLUS_ONE/admin-list", "strings: object shown in a text", FLAGGED, ADMIN + columns("('id', 'who')") + "    list_select_related = ('customer',)\n\n    def who(self, order):\n        return f\"for {order.customer}\"\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: a helper gets the row", FLAGGED, ADMIN_HEAD + "def name_of(order):\n    return order.customer.name\n\n\n@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n" + columns("('id', 'buyer')")
            + "\n    def buyer(self, order):\n        return name_of(order)\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: count of the rows of a row", FLAGGED, ADMIN + columns("('id', 'paid')") + "\n    def paid(self, order):\n        return order.payments.count()\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: filter of prefetched rows", FLAGGED, ADMIN + columns("('id', 'paid')") + "\n    def paid(self, order):\n        return order.payments.filter(amount__gt=0).exists()\n\n"
            "    def get_queryset(self, request):\n        return super().get_queryset(request).prefetch_related('payments')\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: a query of its own in a function", FLAGGED, ADMIN_HEAD + "def paid_of(order):\n    return Payment.objects.filter(order=order).count()\n\n\n"
         "@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n" + columns("('id', 'paid')") + "\n    def paid(self, order):\n        return paid_of(order)\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, a query in the method is SERIALIZER_QUERY", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False)
         + "\n    def paid(self, order):\n        return Payment.objects.filter(order=order).count()\n"),
    Form("N_PLUS_ONE/admin-list", "iteration: a loop over the rows of a row", FLAGGED, ADMIN + columns("('id', 'paid')") + "\n    def paid(self, order):\n        return sum(item.amount for item in order.payments.all())\n"),
    # where the columns are written
    Form("N_PLUS_ONE/admin-list", "naming: columns, a sum of tuples", FLAGGED, ADMIN + columns("('id',) + ('buyer',)") + "\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "naming: columns, of a mixin", FLAGGED, ADMIN_HEAD + "class Columns:\n" + columns("('id', 'buyer')") + "\n" + BUYER + "\n\n@admin.register(Order)\nclass OrderAdmin(Columns, admin.ModelAdmin):\n    pass\n"),
    Form("N_PLUS_ONE/admin-list", "naming: columns, get_list_display()", FLAGGED, ADMIN + "    def get_list_display(self, request):\n        return ['id', 'buyer']  # <-\n\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "naming: columns, registered by a call", FLAGGED, ADMIN_HEAD + "class OrderAdmin(admin.ModelAdmin):\n" + columns("('id', 'buyer')") + "\n" + BUYER + "\n\nadmin.site.register(Order, OrderAdmin)\n"),
    # what the list joins itself
    Form("N_PLUS_ONE/admin-list", "arguments: joined, a key that may be empty, Django 5.2", FLAGGED, ADMIN + columns("('id', 'closed_by')"), other_files=OLD),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, a key that may be empty, Django 6.1", NOT_FLAGGED, ADMIN + columns("('id', 'closed_by')", False), other_files=NEW),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, a key that may be empty, version not known", NOT_FLAGGED, ADMIN + columns("('id', 'closed_by')", False)),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, text of the key one step further, Django 5.2", NOT_FLAGGED, ADMIN + columns("('id', 'customer')", False), other_files=OLD),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, text of the key one step further, Django 6.1", FLAGGED, ADMIN + columns("('id', 'customer')"), other_files=NEW),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, list_select_related takes the place of the columns", FLAGGED, ADMIN + columns("('customer', 'closed_by')") + "    list_select_related = ('customer__city',)\n", other_files=NEW),
    # loaded
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, list_select_related", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "    list_select_related = ('customer',)\n\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, list_select_related = True", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "    list_select_related = True\n\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, select_related in get_queryset", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER
           + "\n    def get_queryset(self, request):\n        return super().get_queryset(request).select_related('customer')\n"),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, get_queryset of a mixin", NOT_FLAGGED, ADMIN_HEAD + "class Fast:\n    def get_queryset(self, request):\n        return super().get_queryset(request).select_related('customer__city')\n\n\n"
           "@admin.register(Order)\nclass OrderAdmin(Fast, admin.ModelAdmin):\n" + columns("('id', 'buyer', 'city_name')", False) + "\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, prefetch_related and all()", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False) + "\n    def paid(self, order):\n        return sum(item.amount for item in order.payments.all())\n\n"
           "    def get_queryset(self, request):\n        return super().get_queryset(request).prefetch_related('payments')\n"),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, slice of prefetched rows", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False) + "\n    def paid(self, order):\n        return [item.amount for item in order.payments.all()[:3]]\n\n"
           "    def get_queryset(self, request):\n        return super().get_queryset(request).prefetch_related('payments')\n"),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, annotate", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False) + "\n    def paid(self, order):\n        return order.payments_count\n\n"
           "    def get_queryset(self, request):\n        return super().get_queryset(request).annotate(payments_count=models.Count('payments'))\n"),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, get_list_select_related", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n    def get_list_select_related(self, request):\n        return ['customer']\n\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, select_related() without names", NOT_FLAGGED, ADMIN + columns("('id', 'city_name')", False)
         + "\n    def get_queryset(self, request):\n        return Order.objects.select_related()\n"),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, a ChangeList of its own", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER
         + "\n    def get_changelist(self, request, **more):\n        return JoinedChangeList\n"),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, a prefetched row knows its owner", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False)
         + "\n    def paid(self, order):\n        return sum(item.order.total for item in order.payments.all())\n\n"
         "    def get_queryset(self, request):\n        return super().get_queryset(request).prefetch_related('payments')\n"),
    Form("N_PLUS_ONE/admin-list", "wrapping: loaded, the code looks into the cache", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False)
         + "\n    def buyer(self, order):\n        return order.customer.name if 'customer' in order._state.fields_cache else '-'\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: under a condition", FLAGGED, ADMIN + columns("('id', 'closer')")
         + "\n    def closer(self, order):\n        return order.closed_by.username if order.closed_by_id else '-'\n"),
    # the manager of the model, the model named by a text, a proxy, code of another file
    Form("N_PLUS_ONE/admin-list", "receiver: rows of as_manager()", FLAGGED, ADMIN + columns("('id', 'buyer')") + "\n" + BUYER, other_files=with_manager(QUERYSET, "OrderQuerySet.as_manager()")),
    Form("N_PLUS_ONE/admin-list", "receiver: rows of Manager.from_queryset()", FLAGGED, ADMIN + columns("('id', 'buyer')") + "\n" + BUYER,
         other_files=with_manager(QUERYSET + "class OrderManager(models.Manager.from_queryset(OrderQuerySet)):\n    pass\n", "OrderManager()")),
    Form("N_PLUS_ONE/admin-list", "receiver: rows of a manager that makes its queryset", FLAGGED, ADMIN + columns("('id', 'buyer')") + "\n" + BUYER,
         other_files=with_manager(QUERYSET + "class OrderManager(models.Manager):\n    def get_queryset(self):\n        return OrderQuerySet(self.model, using=self._db)\n", "OrderManager()")),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the manager loads the key", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER,
         other_files=with_manager(QUERYSET + "class OrderManager(models.Manager):\n    def get_queryset(self):\n        return OrderQuerySet(self.model, using=self._db).select_related('customer')\n",
                                  "OrderManager()")),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the queryset class changes how rows are read", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER,
         other_files=with_manager(QUERYSET + "    def _fetch_all(self):\n        super()._fetch_all()\n        fill(self._result_cache)\n", "OrderQuerySet.as_manager()")),
    Form("N_PLUS_ONE/admin-list", "receiver: rows of a named manager of self.model", FLAGGED, ADMIN + columns("('id', 'buyer')") + "\n" + BUYER
         + "\n    def get_queryset(self, request):\n        return self.model.every.get_queryset().order_by('total')\n",
         other_files=with_manager("class EveryOrder(models.Manager):\n    pass\n", "models.Manager()\n    every = EveryOrder()")),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the named manager loads the key", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER
         + "\n    def get_queryset(self, request):\n        return self.model.every.get_queryset()\n",
         other_files=with_manager("class EveryOrder(models.Manager):\n    def get_queryset(self):\n        return super().get_queryset().select_related('customer')\n",
                                  "models.Manager()\n    every = EveryOrder()")),
    Form("N_PLUS_ONE/admin-list", "strings: the model by get_model()", FLAGGED, BY_TEXT.format("'shop', 'Order'") + columns("('id', 'buyer')") + "\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "strings: quiet, the name of the model is computed", NOT_FLAGGED, BY_TEXT.format("'shop', NAME") + columns("('id', 'buyer')", False) + "\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "receiver: a proxy model", FLAGGED, ADMIN_HEAD + "from shop.models import LateOrder\n\n\n@admin.register(LateOrder)\nclass LateAdmin(admin.ModelAdmin):\n"
         + columns("('id', 'buyer')") + "\n" + BUYER, other_files={"shop/models.py": LIST_MODELS + "\n\nclass LateOrder(Order):\n    class Meta:\n        proxy = True\n"}),
    Form("N_PLUS_ONE/admin-list", "receiver: __str__ changed, the admin is in another file", FLAGGED, LIST_MODELS.replace('return "Order {}".format(self.pk)', 'return self.customer.name  # <-'), "shop/models.py",
         {"shop/admin.py": ADMIN_HEAD + "admin.site.register(Order)\n"}),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, __str__ changed and the admin loads the key", NOT_FLAGGED, LIST_MODELS.replace('return "Order {}".format(self.pk)', 'return self.customer.name'), "shop/models.py",
         {"shop/admin.py": ADMIN + "    list_select_related = ('customer',)\n"}),
    Form("N_PLUS_ONE/admin-list", "receiver: a mixin of another file", FLAGGED, "class Buyer:\n    def buyer(self, order):\n        return order.customer.name  # <-\n", "shop/columns.py",
         {"shop/admin.py": MIXED + columns("('id', 'buyer')", False)}),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, a mixin of another file whose method is no column", NOT_FLAGGED, "class Buyer:\n    def buyer(self, order):\n        return order.customer.name\n", "shop/columns.py",
         {"shop/admin.py": MIXED + columns("('id', 'total')", False)}),
    Form("N_PLUS_ONE/admin-list", "iteration: a function goes through the rows", FLAGGED, ADMIN_HEAD + "def comma_list(items):\n    return ', '.join([str(item) for item in items])\n\n\n"
         "@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n" + columns("('id', 'paid')") + "\n    def paid(self, order):\n        return comma_list(order.payments.all())\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the column looks for the annotation first", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False)
         + "\n    def paid(self, order):\n        if hasattr(order, 'paid_sum'):\n            return order.paid_sum\n        return order.payments.count()\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, only some rows ask", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False)
         + "\n    def buyer(self, order):\n        if order.total < 0:\n            return order.customer.name\n        return '-'\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, some rows leave the function before", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n    def buyer(self, order):\n        if order.total >= 0:\n            return '-'\n        return order.customer.name\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the test asks for the key and for more", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n    def buyer(self, order):\n        if order.customer_id and order.total < 0:\n            return order.customer.name\n        return '-'\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, one row for each customer", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n    def buyer(self, order):\n        if order.customer_id not in self.names:\n            self.names[order.customer_id] = order.customer.name\n        return self.names[order.customer_id]\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, another method fills the key", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n    def buyer(self, order):\n        self.fill(order)\n        return order.customer.name\n\n    def fill(self, order):\n        order.customer = self.found[order.customer_id]\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the computed name of an annotation", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n    def buyer(self, order):\n        if hasattr(order, self.short_name):\n            return getattr(order, self.short_name)\n        return order.customer.name\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: only rows without the object leave before", FLAGGED, ADMIN + columns("('id', 'buyer')") + "\n    def buyer(self, order):\n        if not order.customer_id:\n            return '-'\n        return order.customer.name\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the function goes through the rows only sometimes", NOT_FLAGGED, ADMIN_HEAD + "def comma_list(items, full=False):\n    if full:\n        return ', '.join([str(item) for item in items])\n    return '-'\n\n\n"
         "@admin.register(Order)\nclass OrderAdmin(admin.ModelAdmin):\n" + columns("('id', 'paid')", False) + "\n    def paid(self, order):\n        return comma_list(order.payments.all())\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, a base of the manager is not known", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER,
         other_files=with_manager("from pack.models import PackManager\n\n\nclass OrderManager(PackManager, models.Manager):\n    pass\n", "OrderManager()")),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the class made by from_queryset() changes how rows are read", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER,
         other_files=with_manager(QUERYSET + "    def order_by(self, *names):\n        return super().order_by(*names).select_related('customer')\n\n\nclass OrderManager(models.Manager.from_queryset(OrderQuerySet)):\n    pass\n",
                                  "OrderManager()")),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the list loads the rows in a method it calls", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER
         + "\n    def get_changelist_instance(self, request):\n        page = super().get_changelist_instance(request)\n        self.fill(page.result_list)\n        return page\n"
         "\n    def fill(self, rows):\n        models.prefetch_related_objects(rows, 'customer')\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the admin class is taken away again", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER + "\n\nadmin.site.unregister(Order)\n"),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, 6.* allows 6.1", NOT_FLAGGED, ADMIN + columns("('id', 'closed_by')", False), other_files={"requirements.txt": "Django==6.*\n"}),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, one of two ranges is an old one", NOT_FLAGGED, ADMIN + columns("('id', 'closed_by')", False),
         other_files={"pyproject.toml": "[tool.poetry.dependencies]\ndjango = \"^5.2 || ^6.1\"\n"}),
    Form("N_PLUS_ONE/admin-list", "naming: quiet, get_list_display() changes the columns", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER
         + "\n    def get_list_display(self, request):\n        return [name for name in super().get_list_display(request) if name != 'buyer']\n"),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, the allowed versions of Django differ", NOT_FLAGGED, ADMIN + columns("('id', 'closed_by')", False), other_files={"requirements.txt": "Django>=5.2,<6.2\n"}),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, every allowed version is an old one", FLAGGED, ADMIN + columns("('id', 'closed_by')"), other_files={"requirements.txt": "Django>=5.2,<6.0\n"}),
    Form("N_PLUS_ONE/admin-list", "naming: get_list_display() adds a column", FLAGGED, ADMIN + columns("('id',)", False) + "\n" + BUYER
         + "\n    def get_list_display(self, request):\n        names = list(self.list_display)\n        names.append('buyer')  # <-\n        return names\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the paginator loads the rows", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n" + BUYER
         + "\n    def get_paginator(self, request, queryset, *rest):\n        return super().get_paginator(request, queryset.select_related('customer'), *rest)\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: a query by the key, rows without it leave before", FLAGGED, ADMIN + columns("('id', 'city')"), other_files={"shop/models.py": LIST_MODELS.replace(
         'return "Order {}".format(self.pk)\n', 'return "Order {}".format(self.pk)\n\n    def city(self):\n        if not self.customer_id:\n            return None\n        return Customer.objects.get(pk=self.customer_id).name\n')}),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, a query by the key for some rows", NOT_FLAGGED, ADMIN + columns("('id', 'city')", False), other_files={"shop/models.py": LIST_MODELS.replace(
         'return "Order {}".format(self.pk)\n', 'return "Order {}".format(self.pk)\n\n    def city(self):\n        if self.total > 0:\n            return None\n        return Customer.objects.get(pk=self.customer_id).name\n')}),
    Form("N_PLUS_ONE/admin-list", "naming: a column written in the returned tuple", FLAGGED, ADMIN + columns("('id',)", False)
         + "\n    def paid(self, order):\n        return order.payments.count()\n\n    def get_list_display(self, request):\n        first, *rest = super().get_list_display(request)\n        return (first, 'paid', *rest)  # <-\n"),
    Form("N_PLUS_ONE/admin-list", "naming: quiet, a function chooses the columns", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False)
         + "\n    def paid(self, order):\n        return order.payments.count()\n\n    def get_list_display(self, request):\n        return tuple(filter(request.user.sees, self.list_display))\n"),
    Form("N_PLUS_ONE/admin-list", "naming: quiet, the returned list is another one", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False)
         + "\n    def paid(self, order):\n        return order.payments.count()\n\n    short = ('id',)\n\n    def get_list_display(self, request):\n        return self.short\n"),
    Form("N_PLUS_ONE/admin-list", "naming: quiet, the list is cut", NOT_FLAGGED, ADMIN + columns("('id', 'paid')", False)
         + "\n    def paid(self, order):\n        return order.payments.count()\n\n    def get_list_display(self, request):\n        names = list(self.list_display)\n        names = names[:1]\n        return names\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, setattr() fills the key", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False)
         + "\n    def buyer(self, order):\n        setattr(order, 'customer', self.found[order.customer_id])\n        return order.customer.name\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the page sets the key of its rows", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False)
         + "\n    def buyer(self, order):\n        return order.customer.name\n\n    def get_changelist_instance(self, request):\n        page = super().get_changelist_instance(request)\n        for order in page.result_list:\n            order.customer = self.found[order.customer_id]\n        return page\n"),
    Form("N_PLUS_ONE/admin-list", "arguments: joined, only an example pins an old version", NOT_FLAGGED, ADMIN + columns("('id', 'closed_by')", False),
         other_files={"requirements.txt": "Django>=5.2  # was django==5.2.1\n", "docs/requirements.txt": "django==5.2.1\n"}),
    # nothing is asked
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, the id of the key", NOT_FLAGGED, ADMIN + columns("('id', 'buyer')", False) + "\n    def buyer(self, order):\n        return order.customer_id\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, a property over columns", NOT_FLAGGED, ADMIN + columns("('id', 'double')", False)),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, a method that is no column", NOT_FLAGGED, ADMIN + columns("('id', 'total')", False) + "    readonly_fields = ('buyer',)\n\n" + BUYER),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, a table only the staff fills", NOT_FLAGGED, ADMIN_HEAD + "@admin.register(Kind)\nclass KindAdmin(admin.ModelAdmin):\n" + columns("('title', 'above')", False)
           + "\n    def above(self, kind):\n        return kind.parent.title\n"),
    Form("N_PLUS_ONE/admin-list", "receiver: quiet, an inline", NOT_FLAGGED, ADMIN_HEAD + "class PaymentInline(admin.TabularInline):\n    model = Payment\n    readonly_fields = ('buyer',)\n\n    def buyer(self, payment):\n        return payment.order.total\n"),
    # an API list
    Form("N_PLUS_ONE/api-list", "receiver: property that asks", FLAGGED, api("['id', 'is_paid']", mark=MARK)),
    Form("N_PLUS_ONE/api-list", "receiver: property behind two keys", FLAGGED, api("['id', 'city_name']", mark=MARK)),
    Form("N_PLUS_ONE/api-list", "naming: property given a name by source", FLAGGED, api("['id', 'paid']", fields="    paid = serializers.BooleanField(source='is_paid')\n", mark=MARK)),
    Form("N_PLUS_ONE/api-list", "wrapping: property whose keys are loaded", NOT_FLAGGED, api("['id', 'city_name']", rows="select_related('customer__city')")),
    Form("N_PLUS_ONE/api-list", "receiver: property over columns", NOT_FLAGGED, api("['id', 'double']")),
    Form("N_PLUS_ONE/api-list", "receiver: plain columns", NOT_FLAGGED, api("['id', 'total']")),
]
FORMS += [form._replace(path=form.path or ("shop/api.py" if form.rule_id.endswith("api-list") else "shop/admin.py"), other_files={**LIST_FILES, **dict(form.other_files)})
          for form in LIST_FORMS]
