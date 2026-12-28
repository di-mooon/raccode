"""Rules about copies of code and of values."""
from rule_forms.pairs import again, also, harmless, harmless_places, repaired, rule

BODY = '''def price_lines(order, currency, rate):
    lines = []
    for item in order.items:
        if item.is_free or item.amount <= 0:
            continue
        price = round(item.price * item.amount * rate, 2)
        discount = price * item.discount / 100 if item.discount else 0
        lines.append({"name": item.name, "price": price - discount, "currency": currency})
    lines.sort(key=lambda line: line["price"], reverse=True)
    return lines
'''
OLD = {"billing/__init__.py": "", "shop/__init__.py": "", "billing/prices.py": BODY}
CALLER = "\n\ndef report(order):\n    return price_lines(order, \"EUR\", 1)\n"
OTHER = '''def customer_card(customer, today):
    card = {"name": customer.name, "since": customer.created.isoformat()}
    if customer.birthday and customer.birthday.month == today.month:
        card["badge"] = "birthday"
    for address in customer.addresses:
        card.setdefault("cities", set()).add(address.city)
    card["cities"] = sorted(card.get("cities", ()))
    return card
'''


def as_method(source, name):
    """The function as the only method of a class."""
    return "class {}:\n".format(name) + "".join("    " + line if line.strip() else line for line in source.splitlines(True))


def copy_pairs(code, text, called, through_module):
    rule(code, "shop/prices.py", text, OLD)
    clean = text.replace("  # <-", "")
    repaired("the old function is called", (clean, called))
    repaired("the old function through its module", (clean, through_module))
    repaired("both call a common module", (clean, called.replace("billing.prices", "shop.common")), {
        "billing/prices.py": "from shop.common import price_lines\n\n__all__ = [\"price_lines\"]\n", "shop/common.py": BODY})
    repaired("a subclass takes the method", (clean, "from billing.prices import Prices\n\n\nclass ShopPrices(Prices):\n    currency = \"EUR\"\n"),
             {"billing/prices.py": as_method(BODY.replace("(order, c", "(self, order, c"), "Prices")})
    repaired("another function altogether", (clean, OTHER))
    harmless("a copy of two short lines", (clean, "def first(rows):\n    return rows[0] if rows else None\n"))
    harmless_places("generated")


copy_pairs("DUPLICATE_FUNCTION", BODY.replace("rate):\n", "rate):  # <-\n", 1) + CALLER,
           "from billing.prices import price_lines\n" + CALLER,
           "from billing import prices\n\n\ndef report(order):\n    return prices.price_lines(order, \"EUR\", 1)\n")
STORE = '''from billing.prices import price_lines


def store_lines(order, currency, rate, store):
    store.lock(order.pk)
    store.put(order.pk, price_lines(order, currency, rate))
    store.unlock(order.pk)
'''
copy_pairs("DUPLICATE_BLOCK", BODY.replace("def price_lines(order, currency, rate):\n    lines = []\n",
                                           "def store_lines(order, currency, rate, store):\n    store.lock(order.pk)\n    lines = []  # <-\n").replace(
    "    return lines\n", "    store.put(order.pk, lines)\n    store.unlock(order.pk)\n"),
    STORE, STORE.replace("from billing.prices import price_lines", "from billing import prices").replace("price_lines(", "prices.price_lines("))

GUEST = """from shop.models import ROLE, Member


def is_guest_without_rights(slug, project, user):
    return Member.objects.filter(workspace__slug=slug, project_id=project, member=user, role=ROLE.GUEST.value, is_active=True, project__guest_view_all_features=False).exists()
"""
HIDDEN = """from shop.models import ROLE, Member


def hidden_from_guest(slug, project, user):  # <-
    member = Member.objects.filter(
        workspace__slug=slug, project_id=project, member=user, role=ROLE.GUEST.value, is_active=True, project__guest_view_all_features=False,
    ).first()
    return member is not None
"""
CLEAN = HIDDEN.replace("  # <-", "")
rule("SIMILAR_FUNCTION", "shop/issues.py", HIDDEN, {"billing/__init__.py": "", "shop/__init__.py": "", "shop/access.py": GUEST})
repaired("the old function is called", (CLEAN, "from shop.access import is_guest_without_rights\n\n\ndef issue(slug, project, user):\n    return not is_guest_without_rights(slug, project, user)\n"))
repaired("the old function under another name", (CLEAN, "from shop.access import is_guest_without_rights as hidden_from_guest\n\n\ndef issue(slug, project, user):\n    return not hidden_from_guest(slug, project, user)\n"))
repaired("both ask the manager", (CLEAN, CLEAN[:CLEAN.index("    member =")] + "    return Member.objects.guests_of(slug, project, user).first() is not None\n"), {"shop/access.py": GUEST[:GUEST.index("    return")] + "    return Member.objects.guests_of(slug, project, user).exists()\n"})
repaired("a permission class of the framework", (CLEAN, "from shop.access import is_guest_without_rights\n\n\nclass NotHidden:\n    def has_permission(self, request, view):\n        return not is_guest_without_rights(view.slug, view.project, request.user)\n"))
repaired("another function altogether", (CLEAN, OTHER))
harmless_places("generated")

MODELS = '''from django.db import models


class Order(models.Model):
    status = models.CharField(max_length=20)
    total = models.IntegerField(default=0)
    region = models.CharField(max_length=20)
    paid_at = models.DateTimeField(null=True)
'''
FILTER = "Order.objects.filter(status=\"paid\", total__gt=5, region=region, paid_at__isnull=False)"
rule("SIMILAR_QUERY", "shop/report.py", """from shop.models import Order


def names(region):  # <-
    rows = {0}
    return [row.region for row in rows]


def total(region):
    result = 0
    for row in {0}:
        result += row.total
    return result
""".format(FILTER), {"shop/__init__.py": "", "shop/models.py": MODELS})
SECOND = "    result = 0\n    for row in {}:\n        result += row.total\n    return result\n".format(FILTER)
repaired("one function", ("\n\ndef total(region):\n" + SECOND, ""))
repaired("a method of the queryset", (FILTER, "Order.objects.paid_in(region)"), {"shop/models.py": MODELS.replace("class Order(", "class OrderQuerySet(models.QuerySet):\n    def paid_in(self, region):\n        return self.filter(status=\"paid\", total__gt=5, region=region, paid_at__isnull=False)\n\n\nclass Order(") + "    objects = OrderQuerySet.as_manager()\n"})
repaired("a helper gives the rows", (FILTER, "paid(region)"), ("def names(region)", "def paid(region):\n    return {}\n\n\ndef names(region)".format(FILTER)))
repaired("the caller gives the rows", (FILTER, "orders"), ("(region)", "(orders)"))
repaired("two different questions", (SECOND, SECOND.replace(FILTER, "Order.objects.filter(region=region, status=\"new\")")))
harmless_places("generated")

VALUE = "NO_ROWS_TEXT = \"The report is empty, nothing was sold\"\n"
SHOWN = VALUE + "\n\ndef show(rows):\n    return rows or NO_ROWS_TEXT\n"
rule("DUPLICATE_CONSTANT", "shop/sales.py", """NO_ROWS_TEXT = "The report is empty, nothing was sold"  # <-


def page(rows):
    return rows or NO_ROWS_TEXT
""", {"shop/__init__.py": "", "shop/report.py": SHOWN})
repaired("imported", (VALUE, "from shop.report import NO_ROWS_TEXT\n"))
repaired("taken through the module", (VALUE, "from shop import report\n"), ("or NO_ROWS_TEXT", "or report.NO_ROWS_TEXT"))
repaired("both take it from the settings", (VALUE, "from django.conf import settings\n"), ("or NO_ROWS_TEXT", "or settings.NO_ROWS_TEXT"), {"shop/report.py": "from django.conf import settings\n\n\ndef show(rows):\n    return rows or settings.NO_ROWS_TEXT\n", "config/settings.py": VALUE})
repaired("a common module", (VALUE, "from shop.texts import NO_ROWS_TEXT\n"), {"shop/report.py": SHOWN.replace(VALUE, "from shop.texts import NO_ROWS_TEXT\n"), "shop/texts.py": VALUE})
repaired("another value", ("The report is empty, nothing was sold", "No customers came to this shop today"), ("NO_ROWS_TEXT", "NO_CUSTOMERS_TEXT"))
harmless("the same name for another thing", ("The report is empty, nothing was sold", "Choose a day in the calendar"))
harmless_places("generated")

rule("USE_EXISTING_CONSTANT", "shop/workspace.py", """from shop.roles import Role


def is_admin(member):
    if member.role == "admin":  # <-
        return True
    return member.role == Role.OWNER
""", {"shop/__init__.py": "", "shop/roles.py": "from enum import Enum\n\n\nclass Role(str, Enum):\n    ADMIN = \"admin\"\n    OWNER = \"owner\"\n"}, whole=True)
also("a member with a name of its own", ("\"admin\"", "\"workspace_admin\""), {"shop/roles.py": "from enum import Enum\n\n\nclass Role(str, Enum):\n    ADMIN = \"workspace_admin\"\n    OWNER = \"workspace_owner\"\n"})
also("choices of a model", {"shop/roles.py": "from django.db import models\n\n\nclass Role(models.TextChoices):\n    ADMIN = \"admin\", \"Admin\"\n    OWNER = \"owner\", \"Owner\"\n"})
also("in a tuple", ("== \"admin\"", "in (\"admin\", \"owner\")"))
also("written into the field", ("    if member.role == \"admin\":\n        return True\n", "    member.role = \"admin\"\n"))
also("a filter of a query", ("    if member.role == \"admin\":\n        return True\n", "    if member.team.members.filter(role=\"admin\").exists():\n        return True\n"))
repaired("the member of the enum", ("\"admin\"", "Role.ADMIN"))
repaired("the value of the member", ("\"admin\"", "Role.ADMIN.value"))
repaired("through the module", ("\"admin\"", "roles.Role.ADMIN"), ("from shop.roles import Role", "from shop import roles"), ("== Role", "== roles.Role"))
repaired("a parameter", ("\"admin\"", "role"), ("(member)", "(member, role=Role.ADMIN)"))
repaired("a set made of the members", ("member.role == \"admin\"", "member.role in ADMINS"), ("def is_admin", "ADMINS = {Role.ADMIN}\n\n\ndef is_admin"))
repaired("a method of the enum", ("member.role == \"admin\"", "Role(member.role).is_admin"))
harmless("a text for people", ("member.role == \"admin\"", "member.note == \"The admin invites you\""))
harmless_places("test", "generated")


# ---------- one pair for each kind of copy ----------

def in_class(source, name, base=""):
    """A function as the only method of a class, with self."""
    return as_method(source.replace("(order, c", "(self, order, c"), name + base)


def changed_copies(source):
    """The same work as people write it the second time: other names, one other value, one more line, types, a docstring."""
    renamed = source.replace("lines = []", "rows = []").replace("lines.", "rows.").replace("return lines", "return rows").replace(
        "item", "position").replace("order.positions", "order.items")
    also("other names of the variables", source_edit(source, renamed))
    also("one other value", source_edit(source, source.replace(", 2)", ", 4)")))
    also("one more line", source_edit(source, source.replace("    return lines\n", "    order.count = len(lines)\n    return lines\n")))
    also("with types and a docstring", source_edit(source, source.replace("currency, rate):\n    lines = []\n", "currency: str, rate: float) -> list:\n    \"\"\"Lines of an order.\"\"\"\n    lines: list = []\n")))
    also("other texts of the keys", source_edit(source, source.replace("\"name\"", "\"title\"").replace("\"price\"", "\"cost\"")))


def source_edit(old, new):
    if old == new:
        raise ValueError("the copy did not change")
    return (old, new)


CURRENT_CODE = BODY.replace("  # <-", "")
again("DUPLICATE_FUNCTION")
changed_copies(CURRENT_CODE)

FIRST_CLASS = "class Base:\n    pass\n\n\n" + in_class(BODY, "Invoice", "(Base)") + "\n    def title(self):\n        return \"invoice\"\n"
SECOND_CLASS = "class Offer:\n    kind = \"offer\"\n\n" + "".join("    " + line if line.strip() else line for line in BODY.replace("(order, c", "(self, order, c").splitlines(True)) \
    + "\n    def describe(self, order):\n        return \"{} {}\".format(self.kind, order.pk)\n"
METHOD = SECOND_CLASS[SECOND_CLASS.index("    def price_lines"):SECOND_CLASS.index("\n    def describe")]
CLASSES = {"billing/__init__.py": "", "shop/__init__.py": "", "billing/invoice.py": FIRST_CLASS}
MIXIN = {"shop/lines.py": in_class(BODY, "PriceLines"), "billing/invoice.py": "from shop.lines import PriceLines\n\n\nclass Base:\n    pass\n\n\nclass Invoice(PriceLines, Base):\n    def title(self):\n        return \"invoice\"\n"}
rule("DUPLICATE_FUNCTION/method-copy", "shop/offer.py", SECOND_CLASS.replace("currency, rate):\n", "currency, rate):  # <-\n", 1), CLASSES)
also("other names of the variables", (METHOD, METHOD.replace("lines = []", "rows = []").replace("lines.", "rows.").replace("return lines", "return rows").replace("item", "position").replace("order.positions", "order.items")))
also("one other value", (METHOD, METHOD.replace(", 2)", ", 4)")))
also("another name of the method", (METHOD, METHOD.replace("def price_lines", "def lines_of")))
also("one more line", (METHOD, METHOD.replace("        return lines\n", "        self.count = len(lines)\n        return lines\n")))
also("a method that does the work of a function", {"billing/invoice.py": BODY})
repaired("both classes take a mixin", ("class Offer:", "from shop.lines import PriceLines\n\n\nclass Offer(PriceLines):"), (METHOD, ""), MIXIN)
repaired("the class extends the first one", ("class Offer:", "from billing.invoice import Invoice\n\n\nclass Offer(Invoice):"), (METHOD, ""))
repaired("both call a function", ("class Offer:", "from shop.lines import price_lines\n\n\nclass Offer:"),
         (METHOD, "    def price_lines(self, order, currency, rate):\n        return price_lines(order, currency, rate)\n"),
         {"shop/lines.py": BODY, "billing/invoice.py": "from shop.lines import price_lines\n\n\nclass Base:\n    pass\n\n\nclass Invoice(Base):\n    def lines(self, order):\n        return price_lines(order, \"EUR\", 1)\n"})
repaired("the first one is asked", ("class Offer:", "from billing.invoice import Invoice\n\n\nclass Offer:"),
         (METHOD, "    def price_lines(self, order, currency, rate):\n        return Invoice().price_lines(order, currency, rate)\n"))
repaired("another method altogether", (METHOD, "".join("    " + line if line.strip() else line for line in OTHER.replace("(customer, today)", "(self, customer, today)").splitlines(True))))
harmless("a short method of every class", (METHOD, "    def title(self):\n        return \"offer\"\n"))
harmless_places("generated")

PARENT = in_class(BODY, "Invoice")
rule("DUPLICATE_FUNCTION/override", "shop/offer.py", "from billing.invoice import Invoice\n\n\n" + in_class(BODY.replace("rate, 2)", "rate, 4)"), "Offer", "(Invoice)").replace("rate):\n", "rate):  # <-\n", 1),
     dict(CLASSES, **{"billing/invoice.py": PARENT}))
OVERRIDE = in_class(BODY.replace("rate, 2)", "rate, 4)"), "Offer", "(Invoice)")
STEPS = PARENT.replace("round(item.price * item.amount * rate, 2)", "self.price_of(item, rate)") + "\n    def price_of(self, item, rate):\n        return round(item.price * item.amount * rate, 2)\n"
repaired("only what differs is overridden", (OVERRIDE, "class Offer(Invoice):\n    def price_of(self, item, rate):\n        return round(item.price * item.amount * rate, 4)\n"), {"billing/invoice.py": STEPS})
repaired("a field of the class for what differs", (OVERRIDE, "class Offer(Invoice):\n    digits = 4\n"), {"billing/invoice.py": PARENT.replace("rate, 2)", "rate, self.digits)").replace("class Invoice:\n", "class Invoice:\n    digits = 2\n\n")})
repaired("super() does the work", (OVERRIDE, "class Offer(Invoice):\n    def price_lines(self, order, currency, rate):\n        lines = super().price_lines(order, currency, rate)\n        return [line for line in lines if line[\"price\"]]\n"))
repaired("a parameter of the first one", (OVERRIDE, "class Offer(Invoice):\n    def price_lines(self, order, currency, rate, digits=4):\n        return super().price_lines(order, currency, rate, digits)\n"), {"billing/invoice.py": PARENT.replace("currency, rate)", "currency, rate, digits=2)").replace("rate, 2)", "rate, digits)")})
repaired("the copy is deleted", (OVERRIDE, "class Offer(Invoice):\n    kind = \"offer\"\n"))
harmless("another work under the same name", (OVERRIDE, "class Offer(Invoice):\n    def price_lines(self, order, currency, rate):\n        return [{\"name\": \"offer\", \"price\": order.total, \"currency\": currency}]\n"))
harmless_places("generated")

STORE_CLASS = """class {}:
    def __init__(self, folder, limit):
        self.folder = folder
        self.limit = limit
        self.rows = {{}}

    def put(self, key, value):
        if len(self.rows) >= self.limit:
            oldest = min(self.rows, key=lambda item: self.rows[item][0])
            del self.rows[oldest]
        self.rows[key] = (self.clock(), value)

    def take(self, key, default=None):
        found = self.rows.get(key)
        if found is None:
            return default
        moment, value = found
        if self.clock() - moment > 60:
            del self.rows[key]
            return default
        return value
"""
rule("DUPLICATE_CLASS/class-copy", "shop/kept.py", STORE_CLASS.format("Kept").replace("class Kept:", "class Kept:  # <-"),
     {"billing/__init__.py": "", "shop/__init__.py": "", "billing/store.py": STORE_CLASS.format("Store")})
KEPT = STORE_CLASS.format("Kept")
also("one other value", ("moment > 60", "moment > 300"))
also("another name of a field", ("self.rows", "self.items"))
also("one more method", ("        return value\n", "        return value\n\n    def clear(self):\n        self.rows.clear()\n"))
repaired("the first class is taken", (KEPT, "from billing.store import Store\n\n\ndef kept(folder):\n    return Store(folder, 10)\n"))
repaired("a subclass", (KEPT, "from billing.store import Store\n\n\nclass Kept(Store):\n    seconds = 300\n"))
repaired("the first one under another name", (KEPT, "from billing.store import Store as Kept\n\n__all__ = [\"Kept\"]\n"))
repaired("a common module", (KEPT, "from shop.common import Store as Kept\n\n__all__ = [\"Kept\"]\n"), {"shop/common.py": STORE_CLASS.format("Store"), "billing/store.py": "from shop.common import Store\n\n__all__ = [\"Store\"]\n"})
repaired("the class holds the first one", (KEPT, "from billing.store import Store\n\n\nclass Kept:\n    def __init__(self, folder):\n        self.store = Store(folder, 10)\n\n    def put(self, key, value):\n        self.store.put(key, value)\n"))
harmless("two classes of settings", (KEPT, "class Kept:\n    folder = \"kept\"\n    limit = 10\n    name = \"kept\"\n"))
harmless_places("generated")

BLOCK_HEAD = "def offer_text(order, currency, rate, mail):\n    mail.open(order.customer)\n"
BLOCK_LINES = BODY[BODY.index("    lines = []"):BODY.index("    return lines")]
BLOCK_TAIL = "    for line in lines:\n        mail.write(\"{} {}\".format(line[\"name\"], line[\"price\"]))\n    mail.close()\n"
INVOICE = "def invoice_total(order, currency, rate, tax):\n    if order.is_closed:\n        raise ValueError(order.pk)\n" + BLOCK_LINES + "    total = sum(line[\"price\"] for line in lines)\n    return total + total * tax / 100\n"
rule("DUPLICATE_BLOCK/block-copy", "shop/mails.py", BLOCK_HEAD + BLOCK_LINES.replace("    lines = []\n", "    lines = []  # <-\n") + BLOCK_TAIL,
     {"billing/__init__.py": "", "shop/__init__.py": "", "billing/totals.py": INVOICE})
also("one other value", (", 2)", ", 4)"))
also("other names", ("item", "position"), ("order.positions", "order.items"))
CALL = "    lines = price_lines(order, currency, rate)\n"
TOTALS_CALL = INVOICE.replace(BLOCK_LINES, CALL)
repaired("both call a new function", (BLOCK_HEAD, "from billing.totals import price_lines\n\n\n" + BLOCK_HEAD), (BLOCK_LINES, CALL), {"billing/totals.py": BODY + "\n\n" + TOTALS_CALL})
repaired("both call a function of a new module", (BLOCK_HEAD, "from shop.lines import price_lines\n\n\n" + BLOCK_HEAD), (BLOCK_LINES, CALL), {"shop/lines.py": BODY, "billing/totals.py": "from shop.lines import price_lines\n\n\n" + TOTALS_CALL})
repaired("a method of the order", (BLOCK_LINES, "    lines = order.price_lines(currency, rate)\n"), {"billing/totals.py": INVOICE.replace(BLOCK_LINES, "    lines = order.price_lines(currency, rate)\n")})
repaired("the caller gives the lines", ("currency, rate, mail", "lines, mail"), (BLOCK_LINES, ""))
repaired("other work", (BLOCK_LINES, "    lines = [{\"name\": order.title, \"price\": order.total}]\n"))
harmless_places("generated")
