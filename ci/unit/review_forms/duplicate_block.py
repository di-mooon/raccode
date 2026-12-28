"""Forms of DUPLICATE_BLOCK sub-rules: data for ci/unit/test_review_checks__forms.py (the line marked # <- is flagged).
Form(rule_id, "axis: variant", FLAGGED or NOT_FLAGGED, code of the new file, its path, existing, new): existing =
((path, text), ...) committed at the base, new = ((path, text), ...) written by the branch next to the form's file.
base "tree" = the run is a whole-project review (--base 4b825dc6..., every file new)."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code path existing new base",
                  defaults=("app/orders.py", (), (), "HEAD"))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

CHARGE = ("app/accounts.py", '''def charge(request, settings):
    account = request.user.account
    if account.is_blocked or account.balance < settings.minimum_balance:
        raise PaymentRequired("account", account.id, account.balance)
    account.balance -= settings.price_of("import")
    account.save(update_fields=["balance"])
''')

BACKUP = ("app/backups.py", '''def backup(request, folder):
    tables = [table for table in connection_tables() if table not in SKIPPED_TABLES]
    started = clock.now()
    connection = StorageClient(settings.STORAGE_URL, timeout=settings.STORAGE_TIMEOUT)
    connection.login(settings.STORAGE_USER, settings.STORAGE_KEY)
    if not connection.exists(folder):
        connection.make_folder(folder, private=True)
        connection.allow(folder, request.team.storage_group)
    for table in tables:
        with dump_of(table) as dump:
            connection.upload(folder, table, dump, overwrite=True)
    Backup.objects.create(team=request.team, started=started, tables=len(tables))
''')

FORMS = [
    Form("DUPLICATE_FUNCTION/likely-copy", "naming: the work of a function written out inside a longer one", FLAGGED, '''def import_rows(request, rows):
    log.info("import of %s rows", len(rows))
    settings = load_settings(request.team)
    if not settings.uploads_enabled:
        raise PermissionDenied("imports are off")
    account = request.user.account  # <-
    if account.is_blocked or account.balance < settings.minimum_balance:
        raise PaymentRequired("account", account.id, account.balance)
    account.balance -= settings.price_of("import")
    account.save(update_fields=["balance"])
    created = [Row(team=request.team, **row) for row in rows]
    Row.objects.bulk_create(created, batch_size=500)
    signals.rows_imported.send(sender=Row, count=len(created))
    return {"created": len(created)}
''', path="app/imports.py", existing=(CHARGE,)),
    Form("DUPLICATE_BLOCK/existing-helper", "arguments: a longer function that calls the helper", NOT_FLAGGED, '''from app.accounts import charge


def import_rows(request, rows):
    log.info("import of %s rows", len(rows))
    settings = load_settings(request.team)
    if not settings.uploads_enabled:
        raise PermissionDenied("imports are off")
    charge(request, settings)
    created = [Row(team=request.team, **row) for row in rows]
    Row.objects.bulk_create(created, batch_size=500)
    return {"created": len(created)}
''', path="app/imports.py", existing=(CHARGE,)),
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: the same lines inside two functions that do other work too", FLAGGED, '''def export_orders(request, folder):
    orders = Order.objects.filter(team=request.team, closed_at__isnull=False).order_by("closed_at")
    names = [column.name for column in Order.columns if column.is_shown]
    log.info("export of %s orders to %s", len(orders), folder)
    connection = StorageClient(settings.STORAGE_URL, timeout=settings.STORAGE_TIMEOUT)  # <-
    connection.login(settings.STORAGE_USER, settings.STORAGE_KEY)
    if not connection.exists(folder):
        connection.make_folder(folder, private=True)
        connection.allow(folder, request.team.storage_group)
    for order in orders:
        connection.put("{}/{}.csv".format(folder, order.number), order.as_csv(names))
    return len(orders)
''', path="app/exports.py", existing=(BACKUP,)),
    Form("DUPLICATE_BLOCK/block-copy", "binding: only the set-up of a client in common", NOT_FLAGGED, '''def ping(request):
    connection = StorageClient(settings.STORAGE_URL, timeout=settings.STORAGE_TIMEOUT)
    connection.login(settings.STORAGE_USER, settings.STORAGE_KEY)
    return connection.ping()
''', path="app/health.py", existing=(BACKUP,)),
    Form("DUPLICATE_FUNCTION/possible-copy", "naming: the lines of a function, word for word, inside a longer one", FLAGGED, '''def import_rows(request, rows, invoice, user):
    log.info("import of %s rows", len(rows))
    settings = load_settings(request.team)
    if not settings.uploads_enabled:
        raise PermissionDenied("imports are off")
    created = [Row(team=request.team, **row) for row in rows]
    invoice.status = "closed"  # <-
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
    Row.objects.bulk_create(created, batch_size=500)
    signals.rows_imported.send(sender=Row, count=len(created))
''', path="app/imports.py", existing=(("app/bills.py", '''def close_bill(invoice, user):
    invoice.status = "closed"
    invoice.closed_by = user
    invoice.save(update_fields=["status", "closed_by", "closed_at", "total"])
    notify_owner(invoice.owner, "closed", {"number": invoice.number, "total": invoice.total})
    history.add(invoice, user, "closed", {"number": invoice.number, "total": invoice.total})
    mailer.send(invoice.owner.email, "closed", {"number": invoice.number, "total": invoice.total})
'''),)),
]

# ---- ten lines that do work, word for word: nothing is left to decide ----
SHIPPING = '''    boxes = [box for box in Box.objects.filter(shop=shop, is_active=True) if box.volume >= volume]
    box = min(boxes, key=lambda found: found.price)
    weight = sum(line.amount * line.product.weight for line in lines) + box.weight
    tariff = Tariff.objects.get(zone=zone_of(address), limit__gte=weight)
    price = tariff.price + tariff.price_of_kilo * weight
    if address.is_remote:
        price += settings.REMOTE_PRICE
    if shop.has_insurance:
        price += price * settings.INSURANCE_RATE
    label = make_label(address, box.code, weight)
    history.write("shipping", shop.id, label=label, price=price)
'''
SHIP = "def ship(shop, lines, address, volume):{mark}\n" + SHIPPING + "    return price\n"

FORMS += [
    Form("DUPLICATE_BLOCK/existing-helper", "naming: a long function, word for word, inside a longer one", FLAGGED,
         "def close(order, user):\n    shop, lines, address = order.shop, order.lines.all(), user.address\n"
         "    volume = order.volume or shop.volume\n    order.closed_by = user\n" + SHIPPING.replace(" if box.volume >= volume]",
         " if box.volume >= volume]  # <-") + "    order.total = price + order.price\n    order.save()\n    notify(user, order)\n",
         path="app/orders.py", existing=(("app/shipping.py", SHIP.replace("{mark}", "")),)),
    Form("DUPLICATE_BLOCK/block-copy", "naming: many equal lines inside two functions that do other work too", FLAGGED,
         "def close(order, user):\n    shop, lines, address = order.shop, order.lines.all(), user.address\n"
         "    volume = order.volume or shop.volume\n    order.closed_by = user\n" + SHIPPING.replace(" if box.volume >= volume]",
         " if box.volume >= volume]  # <-") + "    order.total = price + order.price\n    order.save()\n    notify(user, order)\n",
         path="app/orders.py", existing=(("app/returns.py", "def take_back(request, parcel):\n    shop = request.shop\n"
         "    lines = [line for line in parcel.lines if line.is_returned]\n    address, volume = parcel.sender, parcel.volume\n"
         "    parcel.check(request.user)\n" + SHIPPING + "    parcel.refund(price, by=request.user)\n    parcel.close()\n"
         "    mailer.send(parcel.sender.email, \"returned\")\n    return parcel\n"),)),
]

# ---- the same statements twice in one function ----
COUNT = """    for {row} in {rows}:{mark}
        if {row}.price > {limit}:
            total += {row}.price
            stock.add({row}, reason="{reason}")
        else:
            stock.skip({row})
        for part in {row}.parts:
            if part.is_ok:
                stock.keep(part)
        stock.done({row})
"""
CALLS = """    group = parser.add_argument_group("{name}"){mark}
    group.add_argument("--first", default=1)
    group.add_argument("--second", default=2)
    group.add_argument("--third", default=3)
    group.add_argument("--fourth", default=4)
    group.add_argument("--fifth", default=5)
    group.add_argument("--sixth", default=6)
    group.add_argument("--seventh", default=7)
    group.add_argument("--eighth", default=8)
    group.add_argument("--ninth", default=9)
"""


def count(row, rows, limit=10, reason="new", mark="", text=COUNT):
    for name, value in (("row", row), ("rows", rows), ("limit", limit), ("reason", reason), ("mark", mark)):
        text = text.replace("{" + name + "}", str(value))
    return text


def load(*parts, head="def load(old, new, stock):"):
    return head + "\n    total = 0\n" + "".join(parts) + "    return total\n"


MARK = "  # <-"
SHORT = COUNT.replace("""        for part in {row}.parts:
            if part.is_ok:
                stock.keep(part)
""", "")
ASYNC = COUNT.replace("    for {row} in", "    async for {row} in").replace("stock.done", "await stock.done")
FORMS += [
    Form("DUPLICATE_BLOCK/twice-in-function", "naming: another variable and another list", FLAGGED, load(count("row", "old"), count("item", "new", mark=MARK)), path="app/stock.py"),
    Form("DUPLICATE_BLOCK/twice-in-function", "strings: another value and another text", FLAGGED,
         load(count("row", "old"), count("row", "new", 20, "returned", MARK)), path="app/stock.py"),
    Form("DUPLICATE_BLOCK/twice-in-function", "binding: in the two branches of an if", FLAGGED, load("    if stock.is_open:\n", *(
        "".join("    " + line + "\n" for line in part.splitlines()) for part in (count("row", "old"),)), "    else:\n", *(
            "".join("    " + line + "\n" for line in part.splitlines()) for part in (count("row", "new", mark=MARK),))), path="app/stock.py"),
    Form("DUPLICATE_BLOCK/twice-in-function", "async: a coroutine", FLAGGED,
         load(count("row", "old", text=ASYNC), count("row", "new", mark=MARK, text=ASYNC), head="async def load(old, new, stock):"), path="app/stock.py"),
    Form("DUPLICATE_BLOCK/twice-in-function", "iteration: six statements", NOT_FLAGGED, load(count("row", "old", text=SHORT), count("row", "new", text=SHORT)), path="app/stock.py"),
    Form("DUPLICATE_BLOCK/twice-in-function", "arguments: a table of calls without a decision", NOT_FLAGGED, "def options(parser):\n" + CALLS.replace("{name}", "one").replace("{mark}", "")
         + CALLS.replace("{name}", "two").replace("{mark}", ""), path="app/options.py"),
    Form("DUPLICATE_BLOCK/twice-in-function", "binding: one variable here, two there", NOT_FLAGGED,
         load(count("row", "old"), count("row", "new").replace("stock.done(row)", "stock.done(part)")), path="app/stock.py"),
    Form("DUPLICATE_BLOCK/twice-in-function", "receiver: another method is called", NOT_FLAGGED,
         load(count("row", "old"), count("row", "new").replace("stock.keep(part)", "stock.drop(part)")), path="app/stock.py"),
]

AXES = {
    "DUPLICATE_BLOCK/twice-in-function": {
        "wrapping": "n/a: the lists of statements of every block of the function are compared, whatever stands around them",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_BLOCK/existing-helper": {
        "receiver": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "iteration": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "binding": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "strings": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "wrapping": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "async": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
    "DUPLICATE_BLOCK/block-copy": {
        "receiver": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "arguments": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "iteration": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "strings": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "wrapping": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "async": "n/a: every sub-rule compares the same normal form (DUPLICATE_FUNCTION/function-copy, ci/unit/test_rc_clones.py)",
        "py2": "n/a: a file this Python cannot parse is told as not compared",
        "js": "n/a: scripts have rules of their own (DUPLICATE_FUNCTION/script-copy)",
    },
}
