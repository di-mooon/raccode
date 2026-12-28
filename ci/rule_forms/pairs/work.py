"""Rules about transactions, tasks, races, threads and requests to other systems."""
from rule_forms.pairs import also, harmless, harmless_places, repaired, rule

MODELS = '''from django.db import models


class Order(models.Model):
    status = models.CharField(max_length=20)
    number = models.IntegerField(default=0)
    external_ref = models.CharField(max_length=40)


class Payment(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")
    amount = models.IntegerField(default=0)
    event_id = models.CharField(max_length=40)
'''
TASKS = '''from celery import shared_task

from shop.models import Order


@shared_task
def build_archive(order_id):
    order = Order.objects.get(pk=order_id)
    order.status = "archived"
    order.save(update_fields=["status"])
'''
SHOP = {"shop/__init__.py": "", "shop/models.py": MODELS, "shop/tasks.py": TASKS}

rule("TASK_BEFORE_COMMIT", "shop/services.py", '''from django.db import transaction

from shop.tasks import build_archive


def export(order):
    with transaction.atomic():
        order.status = "exported"
        order.save()
        build_archive.delay(order.pk)  # <-
''', SHOP)
repaired("on_commit with a lambda", ("build_archive.delay(order.pk)", "transaction.on_commit(lambda: build_archive.delay(order.pk))"))
repaired("on_commit with partial", ("build_archive.delay(order.pk)", "transaction.on_commit(partial(build_archive.delay, order.pk))"), ("from django.db", "from functools import partial\n\nfrom django.db"))
repaired("behind the block", ("        build_archive.delay(order.pk)", "    build_archive.delay(order.pk)"))
repaired("delay_on_commit", (".delay(", ".delay_on_commit("))
repaired("a function given to on_commit", ("        build_archive.delay(order.pk)", "\n        def start():\n            build_archive.delay(order.pk)\n        transaction.on_commit(start)"))
repaired("the task class of the project waits for the commit", {"shop/tasks.py": TASKS.replace("from celery import shared_task\n", "from celery import Task, shared_task\nfrom django.db import transaction\n").replace("@shared_task\n", "class AfterCommit(Task):\n    def delay(self, *args, **kwargs):\n        transaction.on_commit(lambda: super(AfterCommit, self).delay(*args, **kwargs))\n\n\n@shared_task(base=AfterCommit)\n")})
harmless("nothing is written before the task", ("        order.status = \"exported\"\n        order.save()\n", ""))
harmless_places("test", "generated")

rule("EXTERNAL_IN_TRANSACTION", "shop/services.py", '''import requests
from django.db import transaction


def send(order):
    with transaction.atomic():
        order.save()
        requests.post("https://erp/orders", json={"id": order.pk}, timeout=30)  # <-
''', SHOP)
repaired("behind the block", ("        requests.post", "    requests.post"))
repaired("on_commit", ("requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)", "transaction.on_commit(lambda: requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30))"))
repaired("before the block", ("    with transaction.atomic():\n        order.save()\n        requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)", "    requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)\n    with transaction.atomic():\n        order.save()"))
repaired("a function given to on_commit", ("        requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)", "\n        def push():\n            requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)\n        transaction.on_commit(push)"))
repaired("an outbox row, sent by a task", ("requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)", "Payment.objects.create(order=order, event_id=\"push\")"), ("import requests\nfrom django.db import transaction\n", "from django.db import transaction\n\nfrom shop.models import Payment\n"))
harmless_places("test", "generated")

rule("NO_TRANSACTION", "shop/services.py", '''from shop.models import Order, Payment


def pay(order_id, amount):
    order = Order.objects.get(pk=order_id)
    order.total -= amount  # <-
    order.save()
    Payment.objects.create(order=order, amount=amount)
''', SHOP)
repaired("atomic as a block", ("    order = Order.objects.get(pk=order_id)\n    order.total -= amount\n    order.save()\n    Payment.objects.create(order=order, amount=amount)", "    with transaction.atomic():\n        order = Order.objects.select_for_update().get(pk=order_id)\n        order.total -= amount\n        order.save()\n        Payment.objects.create(order=order, amount=amount)"), ("from shop.models", "from django.db import transaction\n\nfrom shop.models"))
repaired("atomic as a decorator", ("def pay", "@transaction.atomic\ndef pay"), ("Order.objects.get", "Order.objects.select_for_update().get"), ("from shop.models", "from django.db import transaction\n\nfrom shop.models"))
repaired("the caller holds the transaction", ("def pay", "@transaction.atomic\ndef pay_all(ids):\n    for order_id in ids:\n        pay(order_id, 1)\n\n\ndef pay"), ("from shop.models", "from django.db import transaction\n\nfrom shop.models"))
repaired("ATOMIC_REQUESTS", {"config/settings.py": "DATABASES = {\"default\": {\"ENGINE\": \"django.db.backends.postgresql\", \"ATOMIC_REQUESTS\": True}}\n", "shop/views.py": "from shop.services import pay\n\n\ndef pay_view(request):\n    pay(request.POST[\"order\"], 1)\n"})
repaired("one write is left", ("    order.total -= amount\n    order.save()\n", ""))
repaired("the decorator atomic of its own name", ("def pay", "@atomic\ndef pay"), ("Order.objects.get", "Order.objects.select_for_update().get"), ("from shop.models", "from django.db.transaction import atomic\n\nfrom shop.models"))
harmless_places("test", "generated")

rule("STALE_SAVE", "shop/services.py", '''import requests

from shop.models import Order


def send(order_id):
    order = Order.objects.get(pk=order_id)
    response = requests.post("https://erp/orders", json={"id": order.pk}, timeout=30)
    order.status = response.text
    order.save()  # <-
''', SHOP)
repaired("update_fields", ("order.save()", "order.save(update_fields=[\"status\"])"))
repaired("update of the row", ("    order.status = response.text\n    order.save()", "    Order.objects.filter(pk=order.pk).update(status=response.text)"))
repaired("read again before the change", ("    order.status = response.text", "    order.refresh_from_db()\n    order.status = response.text"))
repaired("a new read under a lock", ("    order.status = response.text\n    order.save()", "    with transaction.atomic():\n        order = Order.objects.select_for_update().get(pk=order_id)\n        order.status = response.text\n        order.save()"), ("import requests\n", "import requests\nfrom django.db import transaction\n"))
repaired("the save before the call", ("    response = requests.post(\"https://erp/orders\", json={\"id\": order.pk}, timeout=30)\n    order.status = response.text\n    order.save()", "    order.status = \"sent\"\n    order.save()\n    requests.post(\"https://erp/orders\", json={\"id\": order_id}, timeout=30)"))
harmless_places("test", "generated")

rule("STATUS_BEFORE_EFFECT", "shop/tasks.py", '''import requests


def ship(order):
    if order.status == "shipped":
        return
    order.status = "shipped"  # <-
    order.save()
    requests.post("https://carrier/ship", json={"id": order.pk}, timeout=10)
''', SHOP)
repaired("the state after the call", ("    order.status = \"shipped\"\n    order.save()\n    requests.post(\"https://carrier/ship\", json={\"id\": order.pk}, timeout=10)", "    requests.post(\"https://carrier/ship\", json={\"id\": order.pk}, timeout=10)\n    order.status = \"shipped\"\n    order.save()"))
repaired("a state between", ("order.status = \"shipped\"", "order.status = \"shipping\""), ("timeout=10)\n", "timeout=10)\n    order.status = \"shipped\"\n    order.save()\n"))
repaired("the state is taken back when the call fails", ("    requests.post(\"https://carrier/ship\", json={\"id\": order.pk}, timeout=10)", "    try:\n        requests.post(\"https://carrier/ship\", json={\"id\": order.pk}, timeout=10)\n    except requests.RequestException:\n        order.status = \"new\"\n        order.save()\n        raise"))
repaired("both in one transaction", ("    order.status = \"shipped\"\n    order.save()\n    requests.post(", "    with transaction.atomic():\n        order.status = \"shipped\"\n        order.save()\n        requests.post("), ("import requests\n", "import requests\nfrom django.db import transaction\n"), ("timeout=10)", "timeout=10).raise_for_status()"))
repaired("the state in the success branch only", ("    order.status = \"shipped\"\n    order.save()\n    requests.post(\"https://carrier/ship\", json={\"id\": order.pk}, timeout=10)", "    if requests.post(\"https://carrier/ship\", json={\"id\": order.pk}, timeout=10).ok:\n        order.status = \"shipped\"\n        order.save()"))
harmless_places("test", "generated")

rule("STATE_NOT_SAVED", "shop/services.py", '''from shop.models import Order


def close(order_id):
    order = Order.objects.get(pk=order_id)
    order.status = "closed"  # <-
    return None
''', SHOP)
repaired("save", ("    return None", "    order.save()\n    return None"))
repaired("save with update_fields", ("    return None", "    order.save(update_fields=[\"status\"])\n    return None"))
repaired("update instead", ("    order = Order.objects.get(pk=order_id)\n    order.status = \"closed\"\n", "    Order.objects.filter(pk=order_id).update(status=\"closed\")\n"))
repaired("a helper saves it", ("    return None", "    store(order)\n    return None"), ("def close", "def store(order):\n    order.save()\n\n\ndef close"))
repaired("the caller gets it and saves it", ("    return None", "    return order\n\n\ndef close_and_store(order_id):\n    close(order_id).save()"))
repaired("bulk_update", ("    return None", "    Order.objects.bulk_update([order], [\"status\"])\n    return None"))
harmless("the change is shown in a page only", ("    return None", "    return render(None, \"order.html\", {\"order\": order})"), ("from shop.models", "from django.shortcuts import render\n\nfrom shop.models"))
harmless_places("test", "generated")

rule("NON_IDEMPOTENT_HANDLER", "shop/tasks.py", '''from celery import shared_task

from shop.models import Order


@shared_task(acks_late=True)
def mail_all(subject):
    for order in Order.objects.filter(status="new"):
        order.send_mail(subject)  # <-
''', SHOP)
repaired("each one is marked after its mail", ("        order.send_mail(subject)", "        order.send_mail(subject)\n        order.status = \"mailed\"\n        order.save(update_fields=[\"status\"])"))
repaired("no second delivery", ("@shared_task(acks_late=True)", "@shared_task"))
repaired("a task for each mail", ("        order.send_mail(subject)", "        mail_one.delay(order.pk, subject)"), ("@shared_task(acks_late=True)", "@shared_task\ndef mail_one(pk, subject):\n    Order.objects.get(pk=pk).send_mail(subject)\n\n\n@shared_task(acks_late=True)"))
repaired("a key of the sent ones in the cache", ("        order.send_mail(subject)", "        if cache.add(\"mail-{}-{}\".format(order.pk, subject), 1, 86400):\n            order.send_mail(subject)"), ("from shop.models", "from django.core.cache import cache\n\nfrom shop.models"))
repaired("a row with a unique key first", ("        order.send_mail(subject)", "        _, is_new = Payment.objects.get_or_create(order=order, event_id=subject)\n        if is_new:\n            order.send_mail(subject)"), ("import Order\n", "import Order, Payment\n"))
harmless_places("test", "generated")

rule("EVENT_ORDER", "shop/tasks.py", '''from celery import shared_task

from shop.models import Order


@shared_task
def set_status(order_id, status):
    Order.objects.filter(pk=order_id).update(status=status)  # <-
''', SHOP)
repaired("the state is read when the task runs", ("def set_status(order_id, status):\n    Order.objects.filter(pk=order_id).update(status=status)", "def set_status(order_id):\n    order = Order.objects.get(pk=order_id)\n    order.status = \"paid\" if order.payments.exists() else \"new\"\n    order.save(update_fields=[\"status\"])"))
repaired("only a newer number wins", ("status):", "status, number):"), ("filter(pk=order_id).update(status=status)", "filter(pk=order_id, number__lt=number).update(status=status, number=number)"))
repaired("only from the state before", ("filter(pk=order_id)", "filter(pk=order_id, status=\"new\")"), ("(status=status)", "(status=\"paid\")"), ("order_id, status)", "order_id)"))
repaired("the time of the event is compared", ("status):\n", "status, happened_at):\n    order = Order.objects.get(pk=order_id)\n    if order.changed_at and order.changed_at >= happened_at:\n        return\n"))
repaired("a final state is a constant of the task", ("def set_status(order_id, status)", "def close(order_id)"), ("status=status", "status=\"closed\""))
harmless_places("test", "generated")

rule("SPLIT_COMMITS", "shop/services.py", '''from shop.billing import charge


def place(order):
    charge(order)  # <-
    order.save()
''', dict(SHOP, **{"shop/billing.py": '''from django.db import transaction

from shop.models import Payment


def charge(order):
    with transaction.atomic():
        Payment.objects.create(order=order)
'''}))
repaired("one block around both", ("    charge(order)\n    order.save()", "    with transaction.atomic():\n        charge(order)\n        order.save()"), ("from shop.billing", "from django.db import transaction\n\nfrom shop.billing"))
repaired("a decorator on the function", ("def place", "@transaction.atomic\ndef place"), ("from shop.billing", "from django.db import transaction\n\nfrom shop.billing"))
repaired("the called function saves both", ("    charge(order)\n    order.save()", "    charge(order)"), {"shop/billing.py": "from django.db import transaction\n\nfrom shop.models import Payment\n\n\ndef charge(order):\n    with transaction.atomic():\n        Payment.objects.create(order=order)\n        order.save()\n"})
repaired("every caller holds the transaction", ("def place", "def place_all(orders):\n    with transaction.atomic():\n        for order in orders:\n            place(order)\n\n\ndef place"), ("from shop.billing", "from django.db import transaction\n\nfrom shop.billing"))
repaired("requests are atomic", {"config/settings.py": "DATABASES = {\"default\": {\"ENGINE\": \"django.db.backends.postgresql\", \"ATOMIC_REQUESTS\": True}}\n"})
harmless_places("test", "generated")

rule("COUNTER_RACE", "shop/tasks.py", """from celery import shared_task

from shop.models import Order


@shared_task
def count_visit(order_id):
    order = Order.objects.get(pk=order_id)
    order.number += 1  # <-
    order.save()
""", SHOP)
repaired("F in an update", ("    order = Order.objects.get(pk=order_id)\n    order.number += 1\n    order.save()", "    Order.objects.filter(pk=order_id).update(number=F(\"number\") + 1)"), ("from shop.models", "from django.db.models import F\n\nfrom shop.models"))
repaired("F on the row", ("order.number += 1", "order.number = F(\"number\") + 1"), ("from shop.models", "from django.db.models import F\n\nfrom shop.models"))
repaired("a lock on the row", ("    order = Order.objects.get(pk=order_id)\n    order.number += 1\n    order.save()", "    with transaction.atomic():\n        order = Order.objects.select_for_update().get(pk=order_id)\n        order.number += 1\n        order.save()"), ("from shop.models", "from django.db import transaction\n\nfrom shop.models"))
repaired("a lock taken in the manager", ("Order.objects.get(pk=order_id)", "Order.objects.locked(order_id)"), ("def count_visit", "@transaction.atomic\ndef count_visit"), ("from shop.models", "from django.db import transaction\n\nfrom shop.models"), {"shop/models.py": MODELS.replace("class Order(", "class OrderManager(models.Manager):\n    def locked(self, pk):\n        return self.select_for_update().get(pk=pk)\n\n\nclass Order(").replace("    external_ref = models.CharField(max_length=40)\n", "    external_ref = models.CharField(max_length=40)\n    objects = OrderManager()\n")})
repaired("a compare and set", ("    order.number += 1\n    order.save()", "    Order.objects.filter(pk=order_id, number=order.number).update(number=order.number + 1)"))
harmless_places("test", "generated")

CALL = "SESSION.get(\"https://erp/orders/{}\".format(number))"
rule("HTTP_WITHOUT_TIMEOUT", "shop/client.py", """import requests

SESSION = requests.Session()


def load(number):
    return SESSION.get("https://erp/orders/{}".format(number)).json()  # <-
""", {"shop/__init__.py": ""})
repaired("a number", (CALL, CALL[:-1] + ", timeout=10)"))
repaired("a setting", (CALL, CALL[:-1] + ", timeout=settings.ERP_TIMEOUT)"), ("import requests\n", "import requests\nfrom django.conf import settings\n"))
repaired("a pair of times", (CALL, CALL[:-1] + ", timeout=(3, 20))"))
repaired("an adapter that sets it", ("SESSION = requests.Session()\n", "\n\nclass Limited(HTTPAdapter):\n    def send(self, request, **options):\n        options[\"timeout\"] = options.get(\"timeout\") or 10\n        return super().send(request, **options)\n\n\nSESSION = requests.Session()\nSESSION.mount(\"https://\", Limited())\n"), ("import requests\n", "import requests\nfrom requests.adapters import HTTPAdapter\n"))
repaired("an adapter of another module", ("SESSION = requests.Session()\n", "SESSION = requests.Session()\nSESSION.mount(\"https://\", Limited())\n"), ("import requests\n", "import requests\n\nfrom shop.http import Limited\n"), {"shop/http.py": "from requests.adapters import HTTPAdapter\n\n\nclass Limited(HTTPAdapter):\n    def send(self, request, **options):\n        options[\"timeout\"] = options.get(\"timeout\") or 10\n        return super().send(request, **options)\n"})
repaired("a session class of its own", ("SESSION = requests.Session()\n", "\n\nclass Limited(requests.Session):\n    def request(self, *given, **options):\n        options.setdefault(\"timeout\", 10)\n        return super().request(*given, **options)\n\n\nSESSION = Limited()\n"))
repaired("a session made by a function of the project", ("SESSION = requests.Session()\n", "SESSION = limited_session()\n"), ("import requests\n", "from shop.http import limited_session\n"), {"shop/http.py": "import requests\n\n\nclass Limited(requests.Session):\n    def request(self, *given, **options):\n        options.setdefault(\"timeout\", 10)\n        return super().request(*given, **options)\n\n\ndef limited_session():\n    return Limited()\n"})
repaired("another client with a limit of its own", ("requests.Session()", "httpx.Client()"), ("import requests\n", "import httpx\n"))
harmless_places("test", "generated")

rule("UNBOUNDED_RETRY", "shop/client.py", '''import time

import requests


def load(url):
    while True:  # <-
        try:
            return requests.get(url, timeout=5).json()
        except requests.RequestException:
            time.sleep(1)
''', SHOP)
repaired("a for over the attempts", ("    while True:\n", "    for _ in range(5):\n"), ("            time.sleep(1)\n", "            time.sleep(1)\n    raise RuntimeError(\"no answer\")\n"))
repaired("a counter in the handler", ("    while True:\n", "    attempts = 0\n    while True:\n"), ("            time.sleep(1)", "            attempts += 1\n            if attempts > 5:\n                raise\n            time.sleep(1)"))
repaired("a deadline", ("    while True:\n", "    deadline = time.monotonic() + 60\n    while time.monotonic() < deadline:\n"), ("            time.sleep(1)\n", "            time.sleep(1)\n    raise TimeoutError(url)\n"))
repaired("a deadline in the handler", ("    while True:\n", "    started = time.monotonic()\n    while True:\n"), ("            time.sleep(1)", "            if time.monotonic() - started > 60:\n                raise\n            time.sleep(1)"))
repaired("tenacity with a limit", ("    while True:\n        try:\n            return requests.get(url, timeout=5).json()\n        except requests.RequestException:\n            time.sleep(1)", "    return requests.get(url, timeout=5).json()"), ("def load", "@retry(stop=stop_after_attempt(5), wait=wait_fixed(1))\ndef load"), ("import requests\n", "import requests\nfrom tenacity import retry, stop_after_attempt, wait_fixed\n"), ("import time\n\n", ""))
repaired("the number of attempts in a while", ("    while True:\n", "    left = 5\n    while left:\n        left -= 1\n"), ("            time.sleep(1)\n", "            time.sleep(1)\n    raise RuntimeError(\"no answer\")\n"))
harmless("a worker that waits for work for ever", ("            return requests.get(url, timeout=5).json()", "            handle(requests.get(url, timeout=5).json())"), ("def load(url)", "def handle(message):\n    print(message)\n\n\ndef serve_forever(url)"))
harmless_places("test", "generated")

rule("BLOCKING_IN_ASYNC", "shop/services.py", '''from shop.models import Order


async def profile(request):
    return Order.objects.get(pk=request.GET["id"])  # <-
''', SHOP)
repaired("the async method", ("return Order.objects.get(", "return await Order.objects.aget("))
repaired("sync_to_async on the method", ("Order.objects.get(pk=request.GET[\"id\"])", "await sync_to_async(Order.objects.get)(pk=request.GET[\"id\"])"), ("from shop.models", "from asgiref.sync import sync_to_async\n\nfrom shop.models"))
repaired("a helper under sync_to_async", ("Order.objects.get(pk=request.GET[\"id\"])", "await load(request.GET[\"id\"])"), ("async def", "@sync_to_async\ndef load(pk):\n    return Order.objects.get(pk=pk)\n\n\nasync def"), ("from shop.models", "from asgiref.sync import sync_to_async\n\nfrom shop.models"))
repaired("asyncio.to_thread", ("Order.objects.get(pk=request.GET[\"id\"])", "await asyncio.to_thread(Order.objects.get, pk=request.GET[\"id\"])"), ("from shop.models", "import asyncio\n\nfrom shop.models"))
repaired("no coroutine at all", ("async def", "def"))
repaired("async for over the rows", ("return Order.objects.get(pk=request.GET[\"id\"])", "return [order.pk async for order in Order.objects.filter(pk=request.GET[\"id\"])]"))
harmless_places("test", "generated")

rule("ASYNC_MISUSE", "shop/services.py", '''async def refresh(item):
    return item


async def handle(item):
    refresh(item)  # <-
    return item
''', SHOP)
repaired("await", ("    refresh(item)\n", "    await refresh(item)\n"))
repaired("a task that is kept", ("    refresh(item)\n", "    task = asyncio.create_task(refresh(item))\n    await task\n"), ("async def refresh", "import asyncio\n\n\nasync def refresh"))
repaired("gather", ("    refresh(item)\n", "    await asyncio.gather(refresh(item), refresh(item))\n"), ("async def refresh", "import asyncio\n\n\nasync def refresh"))
repaired("a task group", ("    refresh(item)\n", "    async with asyncio.TaskGroup() as group:\n        group.create_task(refresh(item))\n"), ("async def refresh", "import asyncio\n\n\nasync def refresh"))
repaired("given back to the caller", ("    refresh(item)\n    return item", "    return await refresh(item)"))
harmless_places("generated")

rule("THREAD_LIFECYCLE", "shop/workers.py", '''from concurrent.futures import ThreadPoolExecutor

POOL = ThreadPoolExecutor()


def release(lock):
    POOL.submit(lock.release)  # <-
''', SHOP)
repaired("the result is read", ("    POOL.submit(lock.release)", "    return POOL.submit(lock.release).result()"))
repaired("a callback reads the error", ("    POOL.submit(lock.release)", "    POOL.submit(lock.release).add_done_callback(report)"), ("def release", "def report(future):\n    if future.exception():\n        logging.error(\"release failed\", exc_info=future.exception())\n\n\ndef release"), ("from concurrent", "import logging\nfrom concurrent"))
repaired("the future goes to the caller", ("    POOL.submit(lock.release)", "    return POOL.submit(lock.release)"))
repaired("the work logs its own error", ("    POOL.submit(lock.release)", "    POOL.submit(safely, lock.release)"), ("def release", "def safely(action):\n    try:\n        action()\n    except Exception:\n        logging.exception(\"release failed\")\n\n\ndef release"), ("from concurrent", "import logging\nfrom concurrent"))
repaired("the futures are waited for together", ("def release(lock):\n    POOL.submit(lock.release)", "def release(locks):\n    futures = [POOL.submit(lock.release) for lock in locks]\n    for future in as_completed(futures):\n        future.result()"), ("import ThreadPoolExecutor", "import ThreadPoolExecutor, as_completed"))
harmless_places("test", "generated")

rule("SHARED_STATE_WITHOUT_LOCK", "shop/workers.py", '''import threading

absent = []


def reader(queue):
    label = queue.get()
    if label in absent:
        absent.remove(label)  # <-


def writer(label):
    absent.append(label)


def start(queue):
    threading.Thread(target=reader, args=(queue,)).start()
    threading.Thread(target=writer, args=("a",)).start()
''', SHOP)
repaired("a lock around both", ("absent = []\n", "absent = []\nLOCK = threading.Lock()\n"), ("    if label in absent:\n        absent.remove(label)", "    with LOCK:\n        if label in absent:\n            absent.remove(label)"), ("    absent.append(label)", "    with LOCK:\n        absent.append(label)"))
repaired("a queue instead of the list", ("absent = []\n", "absent = queue_module.Queue()\n"), ("import threading\n", "import queue as queue_module\nimport threading\n"), ("    if label in absent:\n        absent.remove(label)", "    absent.get(timeout=1)\n    return label"), ("absent.append(label)", "absent.put(label)"))
repaired("acquire and release", ("absent = []\n", "absent = []\nLOCK = threading.RLock()\n"), ("    if label in absent:\n        absent.remove(label)", "    LOCK.acquire()\n    try:\n        if label in absent:\n            absent.remove(label)\n    finally:\n        LOCK.release()"), ("    absent.append(label)", "    with LOCK:\n        absent.append(label)"))
repaired("the state belongs to one thread", ("absent = []\n", "local = threading.local()\n"), ("    if label in absent:\n        absent.remove(label)", "    seen = getattr(local, \"seen\", [])\n    if label in seen:\n        seen.remove(label)"), ("    absent.append(label)", "    print(label)"))
repaired("each call has its own list", ("absent = []\n\n\n", "\n"), ("def reader(queue):\n    label = queue.get()\n", "def reader(queue):\n    absent = []\n    label = queue.get()\n"), ("    absent.append(label)", "    print(label)"))
harmless_places("test", "generated")

rule("TASK_CONTRACT", "shop/services.py", '''from shop.models import Order


def consume(redis_client):
    ids = redis_client.lrange("orders", 0, -1)
    orders = Order.objects.in_bulk(ids)
    for order_id in ids:
        orders.get(order_id)  # <-
''', SHOP)
repaired("int for the key", ("orders.get(order_id)", "orders.get(int(order_id))"))
repaired("int for the whole list", ("redis_client.lrange(\"orders\", 0, -1)", "[int(item) for item in redis_client.lrange(\"orders\", 0, -1)]"))
repaired("list(map(int, ...))", ("redis_client.lrange(\"orders\", 0, -1)", "list(map(int, redis_client.lrange(\"orders\", 0, -1)))"))
repaired("the keys as text on both sides", ("Order.objects.in_bulk(ids)", "{str(order.pk): order for order in Order.objects.filter(pk__in=ids)}"))
repaired("the rows are walked, not looked up", ("    for order_id in ids:\n        orders.get(order_id)", "    for order in orders.values():\n        print(order)"))
harmless_places("test", "generated")


rule("ALREADY_CHECKED", "app/rates.py", '''RATES = {}


def load_rate(code):
    if code not in RATES:
        raise KeyError(code)
    return {"code": code, "rate": 1}


def show_rate(code):
    rate = load_rate(code)
    if rate is None:  # <-
        return "none"
    return rate["code"]
''', base={"app/rates.py": "RATES = {}\n"})
also("not", ("rate is None", "not rate"))
also("other names", ("    rate = load_rate(code)\n    if rate is None:", "    found = load_rate(code)\n    if found is None:"), ('return rate["code"]', 'return found["code"]'))
also("walrus", ("    rate = load_rate(code)\n    if rate is None:", "    if (rate := load_rate(code)) is None:"))
also("no caller gives None", '''def show_rate(rows):
    return count_rate({"rows": rows})


def count_rate(rate):
    if rate is None:  # <-
        return "none"
    return len(rate)
''')
repaired("the lines are gone", ('    if rate is None:\n        return "none"\n', ""))
repaired("the called function gives None again", ("raise KeyError(code)", "return None"))
repaired("the error is caught where it comes from", ("    rate = load_rate(code)\n    if rate is None:\n", "    try:\n        rate = load_rate(code)\n    except KeyError:\n"))
repaired("the function asks the table itself", ("    rate = load_rate(code)\n    if rate is None:\n", "    rate = RATES.get(code)\n    if rate is None:\n"))
repaired("the question is about the argument", ("    rate = load_rate(code)\n    if rate is None:\n        return \"none\"\n", "    if code is None:\n        return \"none\"\n    rate = load_rate(code)\n"))
harmless("the result is declared optional", ("def load_rate(code):", "def load_rate(code) -> 'dict | None':"))
harmless("another program may load the rates", ("    if rate is None:", "    # a plugin may replace load_rate\n    if rate is None:"))
harmless_places("test")

rule("ALREADY_HANDLED", "app/put.py", '''class Twice(Exception):
    pass


def put_row(rows, row):
    if row in rows:
        raise Twice(row)
    rows.append(row)


def look_at(row):
    return bool(row)


def save_row(rows, row):
    try:
        look_at(row)
    except Twice:  # <-
        return 409
    return 201
''', base={"app/put.py": "ROWS = []\n"})
also("the error has a name", ("    except Twice:", "    except Twice as error:"), ("return 409", "return str(error)"))
also("two calls in the block", ("        look_at(row)\n", "        look_at(row)\n        look_at(rows)\n"))
also("with an else", ("        return 409\n    return 201", "        return 409\n    else:\n        return 201"))
repaired("the block calls the function that raises", ("        look_at(row)\n", "        put_row(rows, row)\n"))
repaired("the handler is gone", ("    try:\n        look_at(row)\n    except Twice:\n        return 409\n", "    look_at(row)\n"))
repaired("the check raises the error itself", ("    return bool(row)", "    if not row:\n        raise Twice(row)\n    return True"))
repaired("the check calls the function that raises", ("    return bool(row)", "    return put_row([], row)"))
repaired("the handler catches what the block raises", ("    except Twice:", "    except TypeError:"))
harmless("the block calls a function it was given", ("def save_row(rows, row):", "def save_row(rows, row, look_at):"))
harmless("the error belongs to a library", ("class Twice(Exception):", "import requests\n\n\nclass Twice(requests.HTTPError):"))
harmless_places("test")
