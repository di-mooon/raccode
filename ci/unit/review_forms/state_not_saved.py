"""Forms of the STATE_NOT_SAVED sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- is
reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED); the runner removes the marker."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path")
Form.__new__.__defaults__ = ("app/services.py",)


MODELS = '''
from django.db import models


class Order(models.Model):
    status = models.CharField(max_length=20)
    note = models.TextField()

    def soft_delete(self):
        self.status = "deleted"
        self.save(update_fields=["status"])


class Item(models.Model):
    name = models.CharField(max_length=20)
    price = models.IntegerField()
'''


def with_models(code):
    return {"app/models.py": MODELS, "app/services.py": code}

FORMS = [
    Form("STATE_NOT_SAVED/caller-does-not-save", "binding: model parameter changed, the caller drops it", FLAGGED, with_models('''
from app.models import Order


def mark_paid(order: Order):
    order.status = "paid"  # <-


def run(cache, key):
    order = cache.get(key)
    mark_paid(order)
    return key
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "receiver: the function calls a saving method of the object (safe_update)", NOT_FLAGGED, with_models('''
from app.models import Order


def mark_paid(order: Order):
    order.status = "paid"  # <-
    order.safe_update(update_fields=["status"])


def run(order_id):
    mark_paid(Order.objects.get(pk=order_id))
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "arguments: a method of the object called with commit=True", NOT_FLAGGED, with_models('''
from app.models import Order


def mark_paid(order: Order):
    order.status = "paid"  # <-
    order.store_status("paid", commit=True)


def run(order_id):
    mark_paid(Order.objects.get(pk=order_id))
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "binding: the object is locked again by its pk and that copy is saved", NOT_FLAGGED, with_models('''
from app.models import Order


def locked_orders():
    return Order.objects.select_for_update()


def mark_paid(order: Order):
    locked = locked_orders().get(pk=order.pk)
    locked.status = "paid"
    locked.save(update_fields=["status"])
    order.status = "paid"  # <-


def run(order_id):
    mark_paid(Order.objects.get(pk=order_id))
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "iteration: the caller passes the loop variable over its own parameter on", NOT_FLAGGED, with_models('''
from app.models import Order


def mark_paid(order: Order):
    order.status = "paid"  # <-


def mark_all(orders):
    for order in orders:
        mark_paid(order)
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "strings: the docstring says the caller saves", NOT_FLAGGED, with_models('''
from app.models import Order


def mark_paid(order: Order):
    """Set the status in memory; doesn't save."""
    order.status = "paid"  # <-


def run(order_id):
    mark_paid(Order.objects.get(pk=order_id))
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "naming: a parameter named like a model, annotated with another class", NOT_FLAGGED, with_models('''
class AnnotationIR:
    status = None


def merge(order: AnnotationIR):
    order.status = "merged"  # <-


def run(cache, key):
    merge(cache.get(key))
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "wrapping: the function is passed as a callback to a saver", NOT_FLAGGED, with_models('''
from app.models import Order


def reset(order: Order):
    order.status = "new"  # <-


def store(order, change):
    change(order)
    order.save()


def run(order):
    store(order, reset)
''')),
    Form("STATE_NOT_SAVED/loaded-row-not-saved", "binding: the row goes on under another name", NOT_FLAGGED, with_models('''
from app.models import Order


def preview(order_id, show):
    profile = None
    order = Order.objects.get(pk=order_id)
    order.status = "preview"  # <-
    profile = order
    show(profile)
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "arguments: the function returns the names of the fields it changed", NOT_FLAGGED, with_models('''
from app.models import Order


def clear_note(order: Order):
    fields = []
    order.note = ""  # <-
    fields.append("note")
    return fields


def run(cache, key):
    clear_note(cache.get(key))
''')),
    Form("STATE_NOT_SAVED/caller-does-not-save", "naming: an attribute no model has (for the template)", NOT_FLAGGED, with_models('''
from app.models import Order


def decorate(order: Order):
    order.publisher_name = "x"  # <-


def run(order_id):
    decorate(Order.objects.get(pk=order_id))
''')),
    Form("STATE_NOT_SAVED/loop-row-not-saved", "iteration: for row in Model.objects.filter(...)", FLAGGED, with_models('''
from app.models import Item


def reprice():
    for item in Item.objects.filter(price__lt=0):
        item.price = 0  # <-
'''), ),
    Form("STATE_NOT_SAVED/loop-row-not-saved", "iteration: the rows are saved with save() in the loop", NOT_FLAGGED, with_models('''
from app.models import Item


def reprice():
    for item in Item.objects.filter(price__lt=0):
        item.price = 0  # <-
        item.save()
''')),
    Form("STATE_NOT_SAVED/loaded-row-not-saved", "binding: x = Model.objects.get(...) changed, not saved", FLAGGED, with_models('''
from app.models import Order


def close(order_id):
    order = Order.objects.get(pk=order_id)
    order.status = "closed"  # <-
    if order.status:
        return order_id
''')),
    Form("STATE_NOT_SAVED/loaded-row-not-saved", "wrapping: the loaded row is returned inside a dict", NOT_FLAGGED, with_models('''
from app.models import Order


def preview(order_id):
    order = Order.objects.get(pk=order_id)
    order.status = "preview"  # <-
    return {"order": order}
''')),
    Form("STATE_NOT_SAVED/bulk-update-of-iterator", "iteration: bulk_update of the queryset read with iterator()", FLAGGED, with_models('''
from app.models import Item


def reprice(queryset):
    for item in queryset.iterator():
        item.price = 0
    Item.objects.bulk_update(queryset, ["price"])  # <-
''')),
    Form("STATE_NOT_SAVED/bulk-update-of-iterator", "iteration: bulk_update of the list collected in the loop", NOT_FLAGGED, with_models('''
from app.models import Item


def reprice(queryset):
    changed = []
    for item in queryset.iterator():
        item.price = 0
        changed.append(item)
    Item.objects.bulk_update(changed, ["price"])  # <-
''')),
    Form("STATE_NOT_SAVED/field-left-out", "arguments: save(update_fields=[...]) without a set field", FLAGGED, with_models('''
from app.models import Order


def close(view):
    order = view.get_object()
    order.status = "closed"
    order.note = "done"
    order.save(update_fields=["status"])  # <-
''')),
    Form("STATE_NOT_SAVED/field-left-out", "arguments: the field is saved by bulk_update of a list built from the rows", NOT_FLAGGED, with_models('''
from app.models import Item


def rename(queryset):
    stubs = []
    for item in queryset.filter(price=0):
        item.name = "free"
        stubs.append(Item(pk=item.pk, name=item.name))
    Item.objects.bulk_update(stubs, ["name"])
    queryset.update(price=1)  # <-
''')),
    Form("STATE_NOT_SAVED/changed-row-not-saved", "binding: get_object() changed and dropped", FLAGGED, with_models('''
def close(view):
    order = view.get_object()
    order.status = "closed"  # <-
    return None
''')),
    Form("STATE_NOT_SAVED/changed-row-not-saved", "receiver: a soft delete method of the model saves the row", NOT_FLAGGED, with_models('''
def close(view):
    order = view.get_object()
    order.note = "deleted by moderator"  # <-
    order.soft_delete()
''')),
    Form("STATE_NOT_SAVED/changed-row-not-saved", "naming: attributes of rows for a template, not fields of the model", NOT_FLAGGED, with_models('''
from app.models import Item


def overview():
    items = Item.objects.filter(price__gt=0)
    for item in items:
        item.status = "shown"  # <-
    return None
''')),
]

ROW_AXES = {
    "naming": "n/a: the types of the rows decide, not names",
    "receiver": "n/a: the row is known by its model",
    "iteration": "n/a: a loop is the same form",
    "binding": "n/a: the flow of the function follows the variables",
    "strings": "n/a: no text decides the form",
    "wrapping": "n/a: a call around it does not change the write",
    "async": "n/a: the async ORM has the same calls with an a in front",
    "py2": "n/a: the project model reads Python 3 only",
    "js": "n/a: Python only",
}
AXES = {
    "STATE_NOT_SAVED/change-dropped": ROW_AXES,
    "STATE_NOT_SAVED/field-not-in-update": ROW_AXES,
    "STATE_NOT_SAVED/caller-does-not-save": {
        "wrapping": "n/a: a decorator does not change who saves",
        "async": "n/a: asave/abulk_update are mapped to their sync names by the same code (one helper)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "STATE_NOT_SAVED/loop-row-not-saved": {
        "naming": "n/a: the loop variable name is free",
        "receiver": "n/a: Model.objects only",
        "arguments": "n/a: filter arguments do not change the form",
        "binding": "n/a: the loop target is the binding",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: asave/abulk_update are mapped to their sync names by the same code (one helper)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "STATE_NOT_SAVED/loaded-row-not-saved": {
        "naming": "n/a: get/first/last/create are one form",
        "receiver": "n/a: Model.objects only",
        "arguments": "n/a: lookup arguments do not change the form",
        "iteration": "n/a: no loop in the form",
        "strings": "n/a: no strings in the form",
        "async": "n/a: asave/abulk_update are mapped to their sync names by the same code (one helper)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "STATE_NOT_SAVED/bulk-update-of-iterator": {
        "naming": "n/a: iterator() is matched by name",
        "receiver": "n/a: the manager is not resolved",
        "arguments": "n/a: the fields list does not change the form",
        "binding": "n/a: the queryset name is the key",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: asave/abulk_update are mapped to their sync names by the same code (one helper)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "STATE_NOT_SAVED/field-left-out": {
        "naming": "n/a: update_fields and bulk_update fields are one form",
        "receiver": "n/a: get_object, serializer.save and querysets are one holder helper",
        "iteration": "n/a: a loop over the rows is the same holder",
        "binding": "n/a: the holder is the binding",
        "strings": "n/a: field names are literals of the list",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: asave/abulk_update are mapped to their sync names by the same code (one helper)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
    "STATE_NOT_SAVED/changed-row-not-saved": {
        "arguments": "n/a: no arguments decide the form",
        "iteration": "n/a: a loop is the same holder",
        "strings": "n/a: no strings in the form",
        "wrapping": "n/a: no wrapper",
        "async": "n/a: asave/abulk_update are mapped to their sync names by the same code (one helper)",
        "py2": "n/a: the check parses Python 3 only",
        "js": "n/a: Python check",
    },
}


# ---------- a change nothing reads any more ----------
LOST_FILES = {
    "manage.py": "import os\n\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'proj.settings')\n", "proj/__init__.py": "", "shop/__init__.py": "",
    "proj/settings.py": "ROOT_URLCONF = 'proj.urls'\nINSTALLED_APPS = ['shop']\nMIDDLEWARE = []\n",
    "shop/models.py": "from django.db import models\n\n\nclass Note(models.Model):\n    is_read = models.BooleanField(default=False)\n    is_dead = models.BooleanField(default=False)\n    count = models.IntegerField(default=0)\n",
}


def lost(*lines):
    return {**LOST_FILES, "shop/services.py": "from shop.models import Note\n\n\ndef go(pk, log):\n" + "".join("    " + line + "\n" for line in lines)}


LOST_READ = "note = Note.objects.get(pk=pk)"
FORMS += [
    Form("STATE_NOT_SAVED/change-dropped", "arguments: nothing follows", FLAGGED, lost(LOST_READ, "note.is_read = True  # <-", "return None")),
    Form("STATE_NOT_SAVED/change-dropped", "arguments: a counter grows in memory only", FLAGGED, lost(
        "try:", "    note = Note.objects.get(pk=pk)", "    note.count += 1  # <-", "except Note.DoesNotExist:", "    Note.objects.create(count=1)")),
    Form("STATE_NOT_SAVED/change-dropped", "arguments: saved", NOT_FLAGGED, lost(LOST_READ, "note.is_read = True  # <-", "note.save()")),
    Form("STATE_NOT_SAVED/change-dropped", "arguments: only for the page", NOT_FLAGGED, lost(LOST_READ, "note.is_read = True  # <-", "return {'note': note}")),
    Form("STATE_NOT_SAVED/change-dropped", "arguments: a list holds the row already", NOT_FLAGGED, lost(LOST_READ, "log.append(note)", "note.is_read = True  # <-", "return log")),
    Form("STATE_NOT_SAVED/change-dropped", "arguments: read once more in the next round", NOT_FLAGGED, lost(
        LOST_READ, "for item in log:", "    if note.is_read:", "        return item", "    note.is_read = item  # <-")),
    Form("STATE_NOT_SAVED/change-dropped", "arguments: a second name holds the row", NOT_FLAGGED, lost("log.note = note = Note.objects.get(pk=pk)", "note.is_read = True  # <-", "log.note.save()")),
    Form("STATE_NOT_SAVED/change-dropped", "arguments: a dict keeps the row", NOT_FLAGGED, lost(
        "notes = Note.objects.in_bulk([pk])", "note = notes.get(pk)", "note.is_read = True  # <-", "Note.objects.bulk_update(notes.values(), ['is_read'])")),
    Form("STATE_NOT_SAVED/change-dropped", "arguments: locals() reads it", NOT_FLAGGED, lost(LOST_READ, "note.is_read = True  # <-", "return locals()")),
    Form("STATE_NOT_SAVED/field-not-in-update", "arguments: update_fields leaves one out", FLAGGED, lost(
        "for note in Note.objects.filter(count=1):", "    note.is_read = True", "    note.is_dead = True  # <-", "    note.save(update_fields=['is_read'])")),
    Form("STATE_NOT_SAVED/field-not-in-update", "arguments: each round reads the next row", FLAGGED, lost(
        "for note in Note.objects.filter(count=1):", "    if note.count:", "        note.is_dead = True  # <-", "        note.save(update_fields=['is_read'])")),
    Form("STATE_NOT_SAVED/field-not-in-update", "arguments: both are named", NOT_FLAGGED, lost(
        LOST_READ, "note.is_dead = True  # <-", "note.save(update_fields=['is_read', 'is_dead'])")),
    Form("STATE_NOT_SAVED/field-not-in-update", "arguments: the row goes on", NOT_FLAGGED, lost(
        LOST_READ, "note.is_dead = True  # <-", "note.save(update_fields=['is_read'])", "return note")),
]


# ---------- a method of the model saves a part of what it sets ----------
def of_row(*lines, more="", service=""):
    """def close(self, now) of the model Note with these lines; more: other methods; service: a caller."""
    method = "\n    def close(self, now):\n" + "".join("        " + line + "\n" for line in lines)
    return {**LOST_FILES, "shop/models.py": LOST_FILES["shop/models.py"] + method + more, **({"shop/services.py": service} if service else {})}


LEFT_OUT = ("self.is_read = True", "if now:", "    self.is_dead = True  # <-", "self.save(update_fields=['is_read'])")
CLOSES = "from shop.models import Note\n\n\ndef go(pk, now):\n    note = Note.objects.get(pk=pk)\n    note.close(now)\n"
FORMS += [
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: a method of the row sets and saves", FLAGGED, of_row(*LEFT_OUT)),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: the method gives the row back, its caller only shows it", FLAGGED, of_row(*LEFT_OUT, "return self", service=CLOSES + "    return note.count\n")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: a method of the row that only reads follows", FLAGGED, of_row(
        *LEFT_OUT, "return self.title()", more="\n    def title(self):\n        return str(self.count)\n")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: the caller saves the row", NOT_FLAGGED, of_row(*LEFT_OUT, service=CLOSES + "    note.save()\n")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: the caller saves the row before the call", FLAGGED, of_row(*LEFT_OUT, service=CLOSES.replace("    note.close", "    note.save()\n    note.close"))),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: the caller saves this field", NOT_FLAGGED, of_row(*LEFT_OUT, service=CLOSES + "    note.save(update_fields=['is_dead'])\n")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: a second save of the method has it", NOT_FLAGGED, of_row(*LEFT_OUT, "self.save(update_fields=['is_dead'])")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: another method of the row saves it", NOT_FLAGGED, of_row(
        *LEFT_OUT, "self.keep()", more="\n    def keep(self):\n        self.save(update_fields=['is_dead'])\n")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: a query writes the field", NOT_FLAGGED, of_row(*LEFT_OUT, "Note.objects.filter(pk=self.pk).update(is_dead=True)")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: save() of the row calls the method", NOT_FLAGGED, of_row(
        *LEFT_OUT, more="\n    def save(self, *args, **kwargs):\n        self.close(None)\n        super().save(*args, **kwargs)\n")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: the list grows with the field", NOT_FLAGGED, of_row(
        "fields = ['is_read']", "if now:", "    self.is_dead = True  # <-", "    fields.append('is_dead')", "self.save(update_fields=fields)")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: set after the save, for the answer only", NOT_FLAGGED, of_row("self.save(update_fields=['is_read'])", "self.is_dead = True  # <-")),
    Form("STATE_NOT_SAVED/field-not-in-update", "receiver: an attribute that is no field", NOT_FLAGGED, of_row("self.shown_at = now  # <-", "self.save(update_fields=['is_read'])")),
]
