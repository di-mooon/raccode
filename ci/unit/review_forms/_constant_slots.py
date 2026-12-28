"""Forms of the search for repeated constants (data for ci/unit/test_rc_slots.py; the underscore keeps them away from the forms of
review_checks.py until the search is connected to it). A line marked # <- <code>/<sub-rule> is reported with it; every other line of the
form is silent. Each form is a small project: {path: text}; MODELS lies in all of them."""

MODELS = {
    "shop/__init__.py": "",
    "config/settings.py": 'INSTALLED_APPS = ["django.contrib.contenttypes", "shop"]\nROOT_URLCONF = "config.urls"\nDATABASES = {}\n',
    "shop/models.py": '''import enum

from django.db import models


class Order(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "New"
        PAID = "paid", "Paid"
        CLOSED = "closed", "Closed"

    LOW, HIGH = "low", "high"
    PRIORITIES = ((LOW, "Low"), (HIGH, "High"))

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)
    priority = models.CharField(max_length=10, choices=PRIORITIES)
    comment = models.TextField()


class DeliveryKind(enum.Enum):
    COURIER = "courier"
    PICKUP = "pickup"
    LOCKER = "locker"
''',
    "shop/consts.py": '''STATE_QUEUED = "queued"
STATE_ACTIVE = "active"
STATE_LOST = "lost"
MASK = "$hidden$"
DEFAULT_MODE = "replace"
FINAL_STATES = ("done", "failed", "canceled", "expired")
''',
    "shop/tasks.py": 'TASK_BROKEN = "broken"\n',
    # the fields are written with the names: a text is the exception
    "shop/counts.py": '''from shop.models import Order


def counts():
    unpaid = Order.objects.filter(status=Order.Status.NEW, priority=Order.LOW).count()
    return unpaid, Order.objects.filter(status=Order.Status.PAID, priority=Order.HIGH).count()
''',
}

FORMS = {
    # 1. a field declared with names
    "lookup": '''from shop.models import Order


def unpaid():
    return Order.objects.filter(status="new")  # <- USE_EXISTING_CONSTANT/declared-field
''',
    "lookup in a list and in Q": '''from django.db.models import Q
from shop.models import Order


def some():
    first = Order.objects.exclude(status__in=["new", "closed"])  # <- USE_EXISTING_CONSTANT/declared-field
    return first.filter(Q(status="paid") | Q(comment="paid"))  # <- USE_EXISTING_CONSTANT/declared-field
''',
    "create, update and assignment": '''from shop.models import Order


def make():
    order = Order.objects.create(status="new", comment="new")  # <- USE_EXISTING_CONSTANT/declared-field
    order.status = "paid"  # <- USE_EXISTING_CONSTANT/declared-field
    order.save()
    Order.objects.filter(pk=1).update(status="closed")  # <- USE_EXISTING_CONSTANT/declared-field
''',
    "comparison": '''from shop.models import Order


def is_paid(order: Order):
    if order.comment == "paid":
        return None
    return order.status == "paid"  # <- USE_EXISTING_CONSTANT/declared-field
''',
    "a tuple of plain class constants": '''from shop.models import Order


def urgent(order: Order):
    return order.priority in ("high",)  # <- USE_EXISTING_CONSTANT/declared-field
''',
    # 2. a parameter, a result, a variable
    "enum annotation of a parameter": '''from shop.models import DeliveryKind


def price(kind: DeliveryKind):
    return 0 if kind.value == "pickup" else 5  # <- USE_EXISTING_CONSTANT/declared-field
''',
    "the parameter goes to the field": '''from shop.models import Order


def move(order: Order, status):
    order.status = status


def close(order: Order):
    move(order, "closed")  # <- USE_EXISTING_CONSTANT/passed-value
''',
    "the place and its owner are called like the names": '''from shop.models import DeliveryKind


class Delivery:
    def reset(self):
        self.kind = "pickup"  # <- USE_EXISTING_CONSTANT/declared-field


class Parcel:
    def reset(self):
        self.kind = "pickup"


def late(delivery, row, parcel):
    if delivery.kind == "locker" or row["delivery"]["kind"] == "courier":
        return build_delivery(kind="locker")
    return parcel.kind == "locker" or parcel.place == "locker"


def first_delivery_kind():
    return "courier"


def last_kind():
    return "courier"
''',
    "a longer name, and one without its last word": '''from shop.models import DeliveryKind


def send(row, default_delivery_kind="courier"):
    return {"delivery": "pickup", "deliveries_left": "pickup", "row": row}


def print_name(row, delivery_text="courier"):
    return row, delivery_text
''',
    "the state of the owner": '''from shop import tasks


def lost(task, order):
    return task.status == "broken" or task.owner == "broken" or order.status == "broken"
''',
    "other callers pass the names": '''from shop.consts import STATE_ACTIVE, STATE_QUEUED


def mark(task, value):
    task.note(value)


def start(task):
    mark(task, STATE_QUEUED)
    mark(task, STATE_ACTIVE)
    mark(task, "lost")  # <- USE_EXISTING_CONSTANT/written-by-name
''',
    "a text parameter without a set of names": '''from shop.models import Order


def move(order: Order, comment):
    order.comment = comment


def close(order: Order):
    move(order, "closed")
''',
    # 3. the same expression, the name of the place, the set of the values
    "the same expression beside": '''from shop import consts


def state_of(row):
    if row.state == consts.STATE_ACTIVE:
        return 1
    return 2 if row.state == "lost" else 3  # <- named
''',
    "the place is called like the enum": '''from shop.models import DeliveryKind


def names(row):
    return DeliveryKind(row["delivery_kind"]) if row["delivery_kind"] != "locker" else None  # <- named
''',
    "all values belong to one enum": '''def price(row):
    if row["way"] == "courier":  # <- named
        return 5
    if row["way"] in ("pickup", "locker"):  # <- named
        return 0
''',
    "one of the values does not belong to it": '''def price(row):
    if row["way"] == "courier":
        return 5
    if row["way"] in ("pickup", "drone"):
        return 0
''',
    "a telling text of an imported module": '''from shop.consts import FINAL_STATES, MASK


def is_open(row, password):
    return row.state not in FINAL_STATES and password != "$hidden$"  # <- named
''',
    # places where a literal is right
    "no value of the vocabulary": '''from typing import Literal

from shop.models import Order

NEW_LABEL = "new"
Way = Literal["courier", "pickup", "locker"]


def page(request, order: Order):
    title = "paid"
    names = {"status": title}
    fields = ["new", "paid", "closed"]
    print("closed", request.GET.get("paid"))
    return names, fields, Order.objects.values("status", "priority")
''',
    "the name of a default": '''from shop.consts import DEFAULT_MODE


class Merger:
    def __init__(self, mode=DEFAULT_MODE):
        self.mode = mode

    def run(self):
        return self.mode == "replace"
''',
    "a method of the protocol": '''from shop.consts import MASK

GET = "GET"


def view(request):
    return MASK if request.method == "GET" else None
''',
}

# Forms with files of their own
PROJECTS = {
    "a test writes the value on purpose": {
        "shop/tests_order.py": "from shop.models import Order\n\n\ndef check_status(order: Order):\n    assert order.status == 'paid'\n",
        "tests/test_order.py": "from shop.models import Order\n\n\ndef test_status(order: Order):\n    assert order.status == 'paid'\n"},
    "an Ansible module is sent alone": {
        "plugins/order_state.py": "from ansible.module_utils.basic import AnsibleModule\n\n\ndef main(way):\n    if way == 'courier':\n        return 1\n"
                                  "    if way == 'pickup' or way == 'locker':\n        return AnsibleModule\n"},
    "a constant defined twice": {
        "shop/keys.py": 'LOCK_KEY = "billing:run_lock"\n',
        "shop/jobs.py": 'DEFAULT_LOCK_KEY = "billing:run_lock"\n'},
    "one lock under two names": {
        "shop/keys.py": 'BILLING_LOCK = "billing:run_lock"  # <- DUPLICATE_CONSTANT/one-fact\n\n\ndef take(store):\n    return store.add(BILLING_LOCK)\n',
        "shop/jobs.py": 'BILLING_RUN_LOCK_KEY = "billing:run_lock"  # <- DUPLICATE_CONSTANT/one-fact\n\n\ndef drop(store):\n    return store.delete(BILLING_RUN_LOCK_KEY)\n'},
    "one timeout of one program under two names": {
        "shop/keys.py": 'from shop.jobs import watch\n\nRECEIPT_PRINTER_TIMEOUT = 7  # <- DUPLICATE_CONSTANT/one-fact\n\n\ndef look(run):\n    return watch(run) or run(timeout=RECEIPT_PRINTER_TIMEOUT)\n',
        "shop/jobs.py": 'DEFAULT_RECEIPT_PRINTER_TIMEOUT = 7  # <- DUPLICATE_CONSTANT/one-fact\n\n\ndef watch(run):\n    return run(timeout=DEFAULT_RECEIPT_PRINTER_TIMEOUT)\n'},
    "a timeout and a number of tries of one program": {
        "shop/keys.py": 'RECEIPT_PRINTER_TIMEOUT = 7\n\n\ndef look(run):\n    return run(timeout=RECEIPT_PRINTER_TIMEOUT)\n',
        "shop/jobs.py": 'RECEIPT_PRINTER_RETRIES = 7\n\n\ndef watch(run):\n    return run(times=RECEIPT_PRINTER_RETRIES)\n'},
    "a longer name of one text is another meaning": {
        "shop/keys.py": 'USER_MAIL_SUBJECT = "Message from the shop"\n', "shop/jobs.py": 'NEW_USER_MAIL_SUBJECT = "Message from the shop"\n'},
    "a name that says only the value": {
        "shop/keys.py": 'SKIPPED = "skipped"\n', "shop/jobs.py": 'SKIPPED = "skipped"\n'},
    "formats of two languages, settings of two parts": {
        "shop/formats/en/formats.py": 'TIME_FORMAT = "H:i:s"\n', "shop/formats/fr/formats.py": 'TIME_FORMAT = "H:i:s"\n',
        "shop/pay/settings.py": 'APP_LABEL = "shop"\n', "shop/mail/settings.py": 'APP_LABEL = "shop"\n'},
    "every class has an enum of its own": {
        "shop/rights.py": "from enum import Enum\n" + "".join(
            "\n\nclass {}Rights:\n    class Scopes(Enum):\n        LIST = 'list'\n        VIEW = 'view'\n{}".format(name, "        {0} = '{0}'\n".format("DROP" if name in "AB" else "EDIT" + name)) for name in "ABCDE")},
    "most classes have the same enum inside": {
        "shop/jobs.py": "from enum import Enum\n" + "".join(
            "\n\nclass {}Job:\n    class Stage(Enum):  {}\n        NEW = 'new'\n        RUNNING = 'running'\n        {}\n".format(
                name, "" if name == "E" else "# <- DUPLICATE_CONSTANT/enum", "STUCK = 'stuck'" if name == "E" else "READY = 'ready'") for name in "ABCDE").replace(":  \n", ":\n")},
    "another order of a named list": {
        "shop/jobs.py": 'def steps():\n    return ["done", "canceled", "expired", "failed"]\n'},
    "names of fields": {
        "shop/admin.py": 'from shop.models import DeliveryKind\n\n\nclass ParcelAdmin:\n    raw_id_fields = ("courier", "pickup", "locker")\n\n\ndef columns(row):\n'
                         '    for field_name in ("courier", "pickup", "locker"):\n        row.pop(field_name)\n    return DeliveryKind\n'},
    "a limit next to a zero": {
        "shop/limits.py": 'MINIMUM_DAYS = 0\n\n\ndef check(days):\n    return days < MINIMUM_DAYS or days == 0\n'},
    "a list that describes the names": {
        "shop/choice.py": 'class Choice:\n    def __init__(self, value, label, color=None):\n        self.value, self.label, self.color = value, label, color\n',
        "shop/colors.py": 'from shop.choice import Choice\n\n\nclass Color:\n    RED = "red"\n    GREEN = "green"\n    BLUE = "blue"\n\n    CHOICES = [Choice(RED, "Red", color=RED), Choice(GREEN, "Green", color=GREEN), Choice(BLUE, "Blue", color=BLUE)]\n',
        "shop/stages.py": 'from shop.choice import Choice\n\n\nclass Stage:\n    CHOICES = [Choice("new", "New", color="green"), Choice("old", "Old", color="red")]\n'},
    "a private constant of another module": {
        "shop/versions.py": '_FIRST = "2.1"\n\n\ndef limits(first, last):\n    return first, last\n\n\ndef all_versions():\n    return limits(_FIRST, "9")\n',
        "shop/calls.py": 'from shop import versions\n\n\ndef call():\n    return versions.limits("2.1", "7")\n'},
    "a default handed on": {
        "shop/config.py": 'from shop.consts import STATE_ACTIVE, STATE_QUEUED\n\n\ndef read(row, name, default=None):\n    return row.get(name) or default\n\n\n'
                          'def all_of(row):\n    return read(row, "a", STATE_ACTIVE), read(row, "b", STATE_QUEUED), read(row, "c", "lost")\n'},
    "options of an Ansible module": {
        "plugins/modules/{}.py".format(name): 'from ansible.module_utils.basic import AnsibleModule\n\n\ndef main():\n'
                                              '    return AnsibleModule(argument_spec=dict(state=dict(choices=["there", "gone", "started", "stopped"])))\n' for name in ("one", "two", "three")},
    "other names for one value": {
        "shop/keys.py": 'PAGE_TITLE = "Order list"\n', "shop/jobs.py": 'REPORT_NAME = "Order list"\n'},
    "limits of one folder": {
        "shop/a/one.py": "ROW_LIMIT = 100\n", "shop/a/two.py": "ROW_LIMIT = 100\n",
        "shop/a/__init__.py": "", "shop/b/__init__.py": "", "shop/b/three.py": "ROW_LIMIT = 100\nPAGE_LIMIT = 100\n"},
    "settings of two components": {
        "shop/one_lock.py": 'LOCK_NAME = "one"\nLOCK_WAIT = 120\n', "shop/two_lock.py": 'LOCK_NAME = "two"\nLOCK_WAIT = 120\n'},
    "an enum defined twice": {
        "shop/one.py": 'import enum\n\n\nclass Mode(enum.Enum):  # <- DUPLICATE_CONSTANT/enum\n    FAST = "fast"\n    SLOW = "slow"\n',
        "shop/two.py": 'from enum import Enum\n\n\nclass Mode(Enum):  # <- DUPLICATE_CONSTANT/enum\n    SLOW = "slow"\n    FAST = "fast"\n'},
    "a named collection written out": {
        "shop/jobs.py": 'def is_final(state):\n    return state in ["failed", "done", "expired", "canceled"]  # <- USE_EXISTING_CONSTANT/near-collection\n'},
    "another order is another meaning": {
        "shop/keys.py": 'UP = ("info", "low", "medium", "high", "critical")\n', "shop/jobs.py": 'DOWN = ("critical", "high", "medium", "low", "info")\n'},
    "two trees built alike": {
        "agent/linux/lib/keys.py": 'OPT_PACKAGE = "package-name"\n', "agent/windows/lib/keys.py": 'OPT_PACKAGE = "package-name"\n'},
    "a name every plugin declares": {
        "shop/plugins/{}/__init__.py".format(name): 'VERSION = "not-known"\n' for name in ("a", "b", "c", "d", "e")},
    "one name in two branches": {
        "shop/keys.py": 'import sys\n\nif sys.platform == "win32":\n    CONFIG_PATH = "app-config"\nelse:\n    CONFIG_PATH = "app-config"\n'},
    # one finding for a value of a field, at its first line: the message counts the places
    "a value of a field in three places without a name": {
        "shop/tables.py": "from django.db import models\n\n\nclass Parcel(models.Model):\n    state = models.CharField(max_length=9)\n    name = models.CharField(max_length=9)\n",
        "shop/one.py": 'from shop.tables import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing", name="missing")  # <- UNNAMED_VALUE/field-set-and-asked\n',
        "shop/two.py": 'from shop.tables import Parcel\n\n\ndef lose(parcel: Parcel):\n    if parcel.state != "missing":\n'
                       '        parcel.state = "missing"\n        parcel.name = "missing"\n'},
    "a list in three places without a name": {
        "shop/one.py": 'def is_early(step):\n    return step in ("draft", "check", "sign", "send")  # <- UNNAMED_VALUE/list\n',
        "shop/two.py": 'def is_late(step):\n    if step in ("sign", "send", "draft", "check"):  # <- UNNAMED_VALUE/list-asked\n        return None\n'
                       '    return step not in ["draft", "check", "sign", "send"]  # <- UNNAMED_VALUE/list-asked\n'},
    "a field whose values are declared without names": {
        "shop/tables.py": 'from django.db import models\n\nSTATES = (("missing", "Missing"), ("found", "Found"))\nLABELS = {"by_air": "Air", "by_sea": "Sea"}\n\n\nclass Parcel(models.Model):\n'
                          '    ROUTES = [("short", "Short"), ("scenic", "Scenic")]\n    state = models.CharField(max_length=9, choices=STATES)\n'
                          '    way = models.CharField(max_length=9, choices=[(key, label) for key, label in LABELS.items()])\n    route = models.CharField(max_length=9)\n'
                          '    tag = models.CharField(max_length=9, unique=True)\n    scheme = models.CharField(max_length=9)\n    kind = models.CharField(max_length=9)\n'
                          '    carrier = models.CharField(max_length=9)\n',
        "shop/kinds.py": 'from enum import Enum\n\nCARRIER_PIGEON = "pigeon"\n\n\nclass Shape(Enum):\n    ROUND = ("rounded", 1)\n    FLAT = ("flattened", 2)\n\n    @property\n    def db_name(self):\n'
                         '        return self.value[0]\n',
        "shop/one.py": 'from shop.tables import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing", way="by_air", route="scenic", tag="first_one", scheme="doi", kind="rounded",\n'
                       '                                 carrier="pigeon")\n',
        "shop/two.py": 'from shop.tables import Parcel\n\n\ndef lose(parcel: Parcel):\n    if parcel.state != "missing" and parcel.way == "by_air" and parcel.route == "scenic" and parcel.tag == "first_one":\n'
                       '        parcel.state = "missing"\n        parcel.way = "by_air"\n        parcel.route = "scenic"\n        parcel.tag = "first_one"\n'
                       '    if parcel.scheme == "doi" or parcel.kind == "rounded" or parcel.carrier == "pigeon":\n        parcel.scheme = "doi"\n        parcel.kind = "rounded"\n        parcel.carrier = "pigeon"\n'},
    "a place of a library filled by chance": {
        "shop/dates.py": 'from datetime import datetime\n\nBILL_FORMAT = "%Y-%m-%d"\n\n\ndef bill_day(text):\n    return datetime.strptime(text, BILL_FORMAT)\n',
        "depot/visits.py": 'from datetime import datetime\n\n\ndef visit_day(text):\n    return datetime.strptime(text, "%Y-%m-%d")\n'},
    "a constant of a command and of a view": {
        "shop/management/commands/sweep.py": 'from django.core.cache import caches\nfrom django.core.management.base import BaseCommand\n\n\nclass Command(BaseCommand):\n    cache_alias = "page_stats"\n'
                                             '    CACHE_ALIAS = "page_stats"\n\n    def handle(self, *args, **options):\n        caches[self.CACHE_ALIAS].clear()\n',
        "shop/pages.py": 'from django.core.cache import caches\n\n\ndef count(page):\n    return caches["page_stats"].get(page)\n'},
    "a table of rows": {
        "shop/rows.py": 'from shop.models import Order\n\nROWS = [\n    Order(status="paid"),  # <- USE_EXISTING_CONSTANT/declared-field\n'
                        + '    Order(status="new"),\n    Order(status="paid"),\n' * 3 + ']\n'},
    "states of a task queue and names of fields": {
        "shop/jobs.py": 'from celery import shared_task\nfrom django.db import models\n\n\nclass Job(models.Model):\n    state = models.CharField(max_length=9)\n    changed_field = models.CharField(max_length=9)\n\n\n'
                        '@shared_task\ndef watch(pk):\n    return Job.objects.filter(pk=pk, state="REVOKED", changed_field="weight")\n',
        "shop/two.py": 'from shop.jobs import Job\n\n\ndef stop(job: Job):\n    if job.state != "REVOKED" and job.changed_field != "weight":\n        job.state = "REVOKED"\n        job.changed_field = "weight"\n'},
    "a set of names in a class with methods, and one name of a class with methods": {
        "shop/devices.py": 'class Device:\n    KIND_BAG = "pci"\n    KIND_BOX = "usb"\n    KIND_ROLL = "sata"\n    LABEL_KEY = "device_label"\n\n    def __init__(self, row):\n        self.type = row["type"]\n\n'
                           '    def label(self, row):\n        return row.labels[self.LABEL_KEY]\n',
        "shop/panel.py": 'def color(dev):\n    if dev.type == "pci":  # <- named\n        return 1\n    if dev.type == "usb":  # <- named\n'
                         '        return 2\n    return 3 if dev.type == "sata" else 0  # <- named\n'},
    "an answer that equals the answer for another case, a part of a text": {
        "shop/grades.py": 'UNKNOWN_GRADE = "medium"\n\n\ndef grade(score):\n    if score is None:\n        return UNKNOWN_GRADE\n    return "medium" if score > 4 else "low"\n',
        "shop/filters.py": 'EQUAL = "equal"\nNOT_EQUAL = "not_equal"\nIS_EMPTY = "empty"\n\n\ndef apply(rule):\n    if rule.operator == EQUAL:\n        return 1\n    return 2 if "equal" in rule.operator else 0\n'},
}

# A place typed with Literal[...] says its values itself and the type checker proves them, also when a base class declares the field with an enum
BLOCKS = '''from enum import Enum
from typing import Literal


class BlockType(str, Enum):
    TOOL = "tool"
    TEXT = "text_run"
    IMAGE = "image_ref"


ToolTag = Literal["tool"]


class Block:
    type: BlockType
    old_type: BlockType = BlockType.TEXT


class Base:
    @property
    def type(self) -> BlockType:
        return BlockType.TEXT
'''

LITERAL_TYPES = {
    "the tag of a subclass": '''from typing import Literal
from shop.blocks import Base, Block


class Tool(Block):
    type: Literal["tool"] = "tool"


class Image(Base):
    type: Literal["image_ref"] = "image_ref"


class SmallTool(Tool):
    type = "tool"


class Text(Block):
    type = "text_run"  # <- USE_EXISTING_CONSTANT/declared-field
''',
    "the tag under other names": '''import typing as t
from typing import Annotated, Optional
from typing import Literal as OneOf
from pydantic import Field
from shop import blocks
from shop.blocks import Block, ToolTag

Tag = ToolTag


class A(Block):
    type: OneOf["tool"] = "tool"


class B(Block):
    type: t.Literal["tool"] = "tool"


class C(Block):
    type: Annotated[Optional[OneOf["tool"]], "the tag"] = "tool"


class D(Block):
    type: OneOf["tool"] | None = "tool"


class E(Block):
    type: Tag = "tool"


class F(Block):
    type: blocks.ToolTag = "tool"


class G(Block):
    type: "ToolTag" = "tool"


class H(Block):
    type: OneOf["tool"] = Field(default="tool")


class I(Block):
    type: OneOf["tool"] = Field("tool")


class J(Block):
    type: str = Field(default="tool")  # <- USE_EXISTING_CONSTANT/declared-field
''',
    "a subclass that narrows the field is read and made": '''from typing import Literal
from shop.blocks import Block


class Tool(Block):
    type: Literal["tool"]


def read(tool: Tool, block: Block):
    if tool.type == "tool" or tool.old_type == "tool":  # <- USE_EXISTING_CONSTANT/declared-field
        return Tool(type="tool")
    return block.type == "tool"  # <- USE_EXISTING_CONSTANT/declared-field
''',
    "parameters, variables and the members themselves": '''from typing import Literal as OneOf
from typing import Union
from shop.blocks import Block, BlockType, ToolTag


def read(block_type: OneOf["tool", "text_run"] = "tool", *, other_type: ToolTag = "tool") -> OneOf["image_ref"]:
    block_type_2: Union[OneOf["tool"], None] = "tool"
    block_types: list[OneOf["tool", "text_run"]] = ["tool", "text_run"]
    return "image_ref"


def typed(block_type: BlockType = "tool"):  # <- USE_EXISTING_CONSTANT/declared-field
    made: OneOf["tool"] = pick(Block(type="tool"))  # <- USE_EXISTING_CONSTANT/declared-field
    return made
''',
    "a table where only one column is a Literal": '''from typing import Literal
from shop.blocks import BlockType

ROWS: dict[str, tuple[Literal["always", "never"], str]] = {
    "block_type": ("never", "tool"),  # <- named
    "size": ("always", ""),
}
Mode = Literal["tool", "always"]
MODES: dict[str, tuple[Mode, int]] = {"block_type": ("tool", 1)}
FIRST: dict[str, Literal["image_ref"]] = {"block_type": "image_ref"}
TYPES: dict[str, Literal["always", "never"] | str] = {"block_type": "text_run"}  # <- named


def kinds():
    return BlockType, ROWS
''',
}
PROJECTS.update((name, {"shop/blocks.py": BLOCKS, "shop/tags.py": text}) for name, text in LITERAL_TYPES.items())

# The place is called like the vocabulary, but means something else or cannot take the name
MEANS_SOMETHING_ELSE = {
    "the name of a member, not its value": {"shop/levels.py": '''import enum


class AlertLevel(enum.Enum):
    LOW = "LOW"
    HIGH = "HIGH"
''', "shop/views.py": '''from shop.levels import AlertLevel


def shown(alert, row):
    name = alert.alert_level.name
    if alert.alert_level.name == "HIGH" or name == "LOW":
        return True
    return row["alert_level"] == "HIGH"  # <- named


def level_of(alert_level):
    if alert_level == "HIGH":
        return None
    return AlertLevel[alert_level]


def value_of(alert_level):
    if alert_level == "HIGH":  # <- named
        return None
    return AlertLevel(alert_level)
'''},
    "the attribute every class sets for itself": {"shop/items.py": '''class Item:
    ITEM_KIND = ""


class Disk(Item):
    ITEM_KIND = "disk"


class Label:
    LABEL_KIND = "label"
''', "shop/views.py": '''from shop.items import Disk, Label


def is_disk(item, row):
    if getattr(item, "ITEM_KIND") == "disk" or item.ITEM_KIND == "disk":
        return isinstance(item, Disk)
    return row["label_kind"] == "label" and Label  # <- named
'''},
    "the module of the constant uses this one": {"shop/reader.py": '''def is_fast(row):
    return row["reader_mode"] == "fast"
''', "shop/engine.py": '''import enum


class ReaderMode(enum.Enum):
    FAST = "fast"
    SLOW = "slow"


def run(row):
    from shop.reader import is_fast
    return is_fast(row)
''', "shop/views.py": '''def is_slow(row):
    return row["reader_mode"] == "slow"  # <- named
'''},
}
PROJECTS.update(MEANS_SOMETHING_ELSE)

# One word of a place belongs to many vocabularies: it counts when the project writes the names under the same word somewhere
USES = '''from shop.models import DeliveryKind
from shop.tasks import TASK_BROKEN


def plan(kind=DeliveryKind.LOCKER.value, delivery=DeliveryKind.PICKUP.value, status=TASK_BROKEN):
    return kind, delivery, status
'''
PROJECTS.update((name, {"shop/views.py": FORMS[name], "shop/used.py": USES}) for name in (
    "the place and its owner are called like the names", "a longer name, and one without its last word", "the state of the owner"))
PROJECTS.update({
    "one word nobody else writes the names under": {"shop/views.py": '''from shop import tasks
from shop.models import DeliveryKind


def late(delivery, task):
    return delivery.kind == "locker" or delivery == "pickup" or task.status == "broken"


def names(row):
    return DeliveryKind(row["delivery_kind"]) if row["delivery_kind"] != "locker" else tasks  # <- named
'''},
    "a program next to the product": {"tools/load.py": '''import requests


def order(host):
    return requests.post(host, json={"delivery_kind": "locker"})
''', "tools/fill.py": '''from shop.models import Order


def row():
    return Order, {"delivery_kind": "locker"}  # <- named
''', "shop/ways.py": '''import enum


class SendingWay(enum.Enum):
    TRAIN = "train"
    PLANE = "plane"
''', "shop/check.py": '''import requests


def order(host):
    return requests.post(host, json={"sending_way": "train"})


if __name__ == "__main__":
    order("localhost")
'''},
    "a type of the network": {"shop/files.py": '''import enum


class ContentType(enum.Enum):
    PDF = "application/pdf"
    BUNDLE = "bundle"
''', "shop/views.py": '''def is_known(row):
    if row["content_type"] == "application/pdf":
        return True
    return row["content_type"] == "bundle"  # <- named
'''},
})
