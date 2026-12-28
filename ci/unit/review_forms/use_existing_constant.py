"""Forms of the USE_EXISTING_CONSTANT sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <-
(// <- in JavaScript) of the file at path is reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED).
files holds the other files of the repository (the module of the constant). The forms run as a whole-project review; with a file under "BASE:" as a branch over a base."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("shop/views.py", None)

SCRIPT_MODULE = {
    "web/package.json": "{}",
    "web/src/constants.ts": "export const CACHE_NO_STORE = 'private, no-store';\n"
                            "const ADMIN_EMAIL = 'admin@example.com';\n",
    "web/src/kinds.ts": "export enum CaseView {\n  Cases = 'cases',\n  Board = 'board',\n}\n",
}

STORE_MODULE = {
    "web/package.json": '{"name": "web"}\n',
    "web/src/keys.ts": "export const TOKEN_KEY = 'shop:token';\n",
    "web/src/session.ts": "import { TOKEN_KEY } from './keys';\n\nexport const read = () => localStorage.getItem(TOKEN_KEY);\nexport const keep = (token) => localStorage.setItem(TOKEN_KEY, token);\n",
}
STATE_MODULE = {
    "web/package.json": "{}",
    "web/src/state.ts": "export enum OrderState {\n  Paid = 'paid',\n  Closed = 'closed',\n}\n"
                        "export const TAB = {\n  Overview: 'overview',\n  Bills: 'bills',\n} as const;\n"
                        "export type Tab = (typeof TAB)[keyof typeof TAB];\n"
                        "export interface Order {\n  state: OrderState;\n  note: string;\n}\n",
    "web/src/tabs.ts": "import { TAB } from './state';\n\nexport function openTab(name: string) {\n  return '#' + name;\n}\n\n"
                       "export function openBills() {\n  return openTab(TAB.Bills);\n}\n\n"
                       "export function openFirst() {\n  return openTab(TAB.Overview);\n}\n",
}
WRITTEN_MODULE = dict(STATE_MODULE, **{"web/src/old.ts": "export const old = ['overview',\n  'overview',\n  'overview'];\n"})   # no habit of names
TYPEOF_MODULE = {
    "web/package.json": "{}",
    "web/src/options.ts": "export enum ConfigOptionType {\n  String = 'string',\n  Number = 'number',\n}\n"
                          "export const CORE_PACKAGE = '@shop/core';\n",
}

# The whole project of the forms of the search by place: a declared field, an enum, module constants
PLACE_MODULE = {
    "shop/__init__.py": "",
    "config/settings.py": 'INSTALLED_APPS = ["django.contrib.contenttypes", "shop"]\nDATABASES = {}\n',
    "shop/models.py": "import enum\n\nfrom django.db import models\n\n\nclass Order(models.Model):\n"
                      "    class Status(models.TextChoices):\n        NEW = \"new\", \"New\"\n        PAID = \"paid\", \"Paid\"\n"
                      "        CLOSED = \"closed\", \"Closed\"\n\n"
                      "    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NEW)\n"
                      "    comment = models.TextField()\n\n\nclass DeliveryKind(enum.Enum):\n    COURIER = \"courier\"\n"
                      "    PICKUP = \"pickup\"\n    LOCKER = \"locker\"\n",
    "shop/counts.py": "from shop.models import Order\n\n\ndef unpaid():\n    return Order.objects.filter(status=Order.Status.NEW).count()\n\n\n"
                      "def paid():\n    return Order.objects.filter(status=Order.Status.PAID).count()\n",
    "shop/consts.py": 'STATE_QUEUED = "queued"\nSTATE_ACTIVE = "active"\nSTATE_LOST = "lost"\nMASK = "$hidden$"\n'
                      'FINAL_STATES = ("done", "failed", "canceled", "expired")\n',
}
MARKED_CALLS = "from shop.consts import STATE_ACTIVE, STATE_QUEUED\n\n\ndef mark(task, value):\n    task.note(value)\n\n\n" \
               "def start(task):\n    mark(task, STATE_QUEUED)\n    mark(task, STATE_ACTIVE)\n"

DAY_MODULE = 'FIRST_DAY = "2026-04-01"\n'
DAY_CALLS = 'from app import config\n\n\ndef report(ask):\n    ask(config.FIRST_DAY)\n    ask(config.FIRST_DAY, 1)\n    ask(config.FIRST_DAY, 2)\n    ask(config.FIRST_DAY, 3)\n    ask(config.FIRST_DAY, 4)\n\n\n' \
    'def world(state):\n    return state.get("as_of", "2026-04-01")\n'

FORMS = [
    Form("USE_EXISTING_CONSTANT/string-literal", "js: exported constant of an imported module", FLAGGED,
         "import { CACHE_NO_STORE } from './constants';\n\nexport function headers() {\n"
         "  return { cache: 'private, no-store' };  // <-\n}\n", "web/src/api.ts", SCRIPT_MODULE),
    Form("USE_EXISTING_CONSTANT/string-literal", "js: constant the module does not export (cannot be imported, as _NAME)",
         NOT_FLAGGED, "import { CACHE_NO_STORE } from './constants';\n\nexport function seed() {\n"
         "  return { email: 'admin@example.com' };\n}\n", "web/src/seed.ts", SCRIPT_MODULE),
    Form("USE_EXISTING_CONSTANT/string-literal", "js: constant of a script that exports nothing", NOT_FLAGGED,
         "export function seed() {\n  return { email: 'admin@example.com' };\n}\n", "web/src/seed.ts",
         {"web/package.json": "{}", "web/src/analytics-seed.ts": "const ADMIN_EMAIL = 'admin@example.com';\n"
                                                                  "console.log(ADMIN_EMAIL);\n"}),
    Form("USE_EXISTING_CONSTANT/string-literal", "js: an item of a list of another vocabulary", NOT_FLAGGED,
         "import { CACHE_NO_STORE } from './constants';\n\nexport const config = {\n"
         "  disabledPaths: ['/token', 'private, no-store', '/update-user', '/verify-password'],\n};\n",
         "web/src/auth.ts", SCRIPT_MODULE),
    Form("USE_EXISTING_CONSTANT/string-literal", "js: the result of typeof", NOT_FLAGGED,
         "import { ConfigOptionType } from './options';\n\nexport function clean(config: any) {\n"
         "  if (typeof config.logo === 'string') delete config.logo;\n  return ConfigOptionType;\n}\n",
         "web/src/config.ts", TYPEOF_MODULE),
    Form("USE_EXISTING_CONSTANT/string-literal", "js: typeof on the right of the comparison", NOT_FLAGGED,
         "import { ConfigOptionType } from './options';\n\nexport function clean(config: any) {\n"
         "  return 'string' === typeof config.logo ? ConfigOptionType : null;\n}\n",
         "web/src/config.ts", TYPEOF_MODULE),
    Form("USE_EXISTING_CONSTANT/string-literal", "js: a case of switch (typeof ...)", NOT_FLAGGED,
         "import { ConfigOptionType } from './options';\n\nexport function clean(config: any) {\n"
         "  switch (typeof config.logo) {\n    case 'string':\n      return ConfigOptionType;\n  }\n"
         "  return null;\n}\n", "web/src/config.ts", TYPEOF_MODULE),
    Form("USE_EXISTING_CONSTANT/enum-member", "js: the same text compared without typeof", FLAGGED,
         "import { ConfigOptionType } from './options';\n\nexport function isText(config: any) {\n"
         "  return config.optionType === 'string';  // <-\n}\n", "web/src/config.ts", TYPEOF_MODULE),
    Form("USE_EXISTING_CONSTANT/string-literal", "strings: a scoped package name", NOT_FLAGGED,
         "import { CORE_PACKAGE } from './options';\n\nexport const MAPPINGS = {\n"
         "  useList: ['@shop/core'],\n  other: CORE_PACKAGE,\n};\n", "web/src/codemod.ts", TYPEOF_MODULE),
    Form("USE_EXISTING_CONSTANT/string-literal", "js: z.literal of a schema", NOT_FLAGGED,
         "import { z } from 'zod';\nimport { CACHE_NO_STORE } from './constants';\n\n"
         "export const Schema = z.object({ cache: z.literal('private, no-store') });\n", "web/src/schema.ts",
         SCRIPT_MODULE),
    Form("USE_EXISTING_CONSTANT/enum-member", "js: the branches of a conditional", NOT_FLAGGED,
         "import { CaseView } from './kinds';\n\nexport function label(count: number) {\n"
         "  return [count === 1 ? 'case' : 'cases', CaseView];\n}\n", "web/src/label.ts", SCRIPT_MODULE),
    Form("USE_EXISTING_CONSTANT/enum-member", "js: a property typed with that literal in another file", NOT_FLAGGED,
         "import { CaseView } from './kinds';\n\nexport function feature() {\n"
         "  return { featureType: 'board', view: CaseView };\n}\n", "web/src/feature.ts",
         dict(SCRIPT_MODULE, **{"web/src/types.ts": "export interface BoardFeature {\n  featureType: 'board';\n}\n"})),
    Form("USE_EXISTING_CONSTANT/enum-member", "js: TypeScript enum imported by name", FLAGGED,
         "import { CaseView } from './kinds';\n\nexport function isList(view: CaseView) {\n"
         "  return view.kind === 'cases';  // <-\n}\n", "web/src/view.ts", SCRIPT_MODULE),
    # declared-field: the place is declared with the names
    Form("USE_EXISTING_CONSTANT/declared-field", 'arguments: a lookup, create and update', FLAGGED,
         'from shop.models import Order\n\n\ndef make():\n    Order.objects.create(status="new")  # <-\n    return Order.objects.filter(status="paid").update(status="closed")  # <-\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-field", 'receiver: an attribute of a typed parameter', FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"  # <-\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/passed-value", 'binding: the parameter goes to the field', FLAGGED,
         'from shop.models import Order\n\n\ndef move(order: Order, status):\n    order.status = status\n\n\ndef close(order: Order):\n    move(order, "closed")  # <-\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/passed-value", 'binding: a variable of the function goes to the field', FLAGGED,
         'from shop.models import Order\n\n\ndef close(order: Order, status=None):\n    if not status:\n        status = "closed"  # <-\n    order.status = status\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/passed-value", 'binding: a later line translates the variable', NOT_FLAGGED,
         'from shop.models import Order\n\nSTATES = {"finished": "closed"}\n\n\ndef load(order: Order, row):\n    status = row.get("state")\n'
         '    if not status:\n        status = "closed"\n    status = STATES.get(status, "new")\n    order.status = status\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/passed-value", 'binding: the variable is a parameter typed with Literal', NOT_FLAGGED,
         'from typing import Literal\n\nfrom shop.models import Order\n\n\ndef close(order: Order, status: Literal["closed", "sent"] | None = None):\n'
         '    if not status:\n        status = "closed"\n    order.status = status\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/passed-value", 'strings: a text the declaration of the field does not have', NOT_FLAGGED,
         'from shop.models import Order\n\n\ndef move(order: Order, status):\n    order.status = status\n\n\ndef close(order: Order):\n    move(order, "held")\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-field", 'wrapping: a list in __in and a Q object', FLAGGED,
         'from django.db.models import Q\nfrom shop.models import Order\n\n\ndef some():\n    first = Order.objects.exclude(status__in=["new", "closed"])  # <-\n    return first.filter(Q(status="paid"))  # <-\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-field", 'iteration: compared inside a comprehension', FLAGGED,
         'from shop.models import Order\n\n\ndef paid():\n    return [order for order in Order.objects.all() if order.status == "paid"]  # <-\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-field", 'async: an awaited lookup', FLAGGED,
         'from shop.models import Order\n\n\nasync def first_paid():\n    return await Order.objects.aget(status="paid")  # <-\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: a field without names that holds the same text', NOT_FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.comment == "paid"\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-field", 'strings: a text the declaration does not have', NOT_FLAGGED,
         'from shop.models import Order\n\n\ndef held():\n    return Order.objects.filter(status="held")\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: the project writes the values as texts everywhere', NOT_FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"\n',
         files={**PLACE_MODULE, "shop/reports.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def report_{0}():\n    return Order.objects.filter(status="{1}")\n'.format(number, value) for number, value in enumerate(["new", "paid", "closed"] * 2))}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: the folder writes the values as texts, the names stand in others', NOT_FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"\n', "desk/a.py",
         files={**PLACE_MODULE, "shop/reports.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def report_{0}():\n    return Order.objects.filter(status=Order.Status.{1})\n'.format(number, value) for number, value in enumerate(["NEW", "PAID", "CLOSED"] * 4)),
             "desk/list.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def desk_{0}():\n    return Order.objects.filter(status="{1}")\n'.format(number, value) for number, value in enumerate(["new", "paid", "closed"] * 2))}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: only a few texts in the folder', FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"  # <-\n', "desk/a.py",
         files={**PLACE_MODULE, "shop/reports.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def report_{0}():\n    return Order.objects.filter(status=Order.Status.{1})\n'.format(number, value) for number, value in enumerate(["NEW", "PAID", "CLOSED"] * 4)),
             "desk/list.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def desk_{0}():\n    return Order.objects.filter(status="{1}")\n'.format(number, value) for number, value in enumerate(["new", "closed", "new"]))}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: the texts stand in another folder', FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"  # <-\n', "desk/a.py",
         files={**PLACE_MODULE, "shop/reports.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def report_{0}():\n    return Order.objects.filter(status=Order.Status.{1})\n'.format(number, value) for number, value in enumerate(["NEW", "PAID", "CLOSED"] * 4)),
             "till/list.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def desk_{0}():\n    return Order.objects.filter(status="{1}")\n'.format(number, value) for number, value in enumerate(["new", "paid", "closed"] * 2))}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: one text among places that write the names', FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"  # <-\n',
         files={**PLACE_MODULE, "shop/reports.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def report_{0}():\n    return Order.objects.filter(status=Order.Status.{1})\n'.format(number, value) for number, value in enumerate(["NEW", "PAID", "CLOSED"] * 2))}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: no code uses a name of the set', NOT_FLAGGED,
         'from shop.models import Banner\n\n\ndef top():\n    return Banner.objects.filter(where="top")\n',
         files={**PLACE_MODULE, "shop/models.py": 'from django.db import models\n\n\nclass Banner(models.Model):\n    class Where(models.TextChoices):\n'
                '        TOP = "top"\n        SIDE = "side"\n\n    where = models.CharField(max_length=10, choices=Where.choices)\n'}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: only the default of the field writes a name of its enum', FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"  # <-\n',
         files={**PLACE_MODULE, "shop/counts.py": ""}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: only the default of the field writes a name, the names are plain constants', NOT_FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"\n',
         files={**PLACE_MODULE, "shop/counts.py": "", "shop/models.py": 'from django.db import models\n\n\nclass Order(models.Model):\n    NEW = "new"\n    PAID = "paid"\n'
                '    STATUSES = [(NEW, "New"), (PAID, "Paid")]\n\n    status = models.CharField(max_length=10, choices=STATUSES, default=NEW)\n'}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: more texts than twice the names at this field', NOT_FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"\n',
         files={**PLACE_MODULE, "BASE:shop/apps.py": "", "shop/reports.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def report_{0}():\n    return Order.objects.filter(status="{1}")\n'.format(number, value) for number, value in enumerate(["new", "paid", "closed", "new", "paid", "closed", "new"]))}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: the branch itself writes many texts at once', FLAGGED,
         'from shop.models import Order\n\n\n' + "\n\n".join(
             'def report_{0}():\n    return Order.objects.filter(status="{1}"){2}\n'.format(number, value, "  # <-" if number < 3 else "")
             for number, value in enumerate(["new", "paid", "closed"] * 4)),
         files={**PLACE_MODULE, "BASE:shop/apps.py": ""}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: another field with the same names is written with texts', FLAGGED,
         'from shop.models import Order\n\n\ndef paid():\n    return Order.objects.filter(status="paid")  # <-\n',
         files={**PLACE_MODULE, "BASE:shop/apps.py": "",
                "shop/models.py": 'from django.db import models\n\n\nclass Status(models.TextChoices):\n    NEW = "new"\n    PAID = "paid"\n    CLOSED = "closed"\n\n\n'
                                  'class Order(models.Model):\n    status = models.CharField(choices=Status.choices)\n\n\n'
                                  'class Letter(models.Model):\n    phase = models.CharField(choices=Status.choices)\n',
                "shop/counts.py": 'from shop.models import Order, Status\n\n\ndef unpaid():\n    return Order.objects.filter(status=Status.NEW)\n\n\n'
                                  'def done():\n    return Order.objects.filter(status=Status.CLOSED)\n',
                "shop/reports.py": 'from shop.models import Letter\n\n\n' + "\n\n".join(
                    'def report_{0}():\n    return Letter.objects.filter(phase="{1}")\n'.format(number, value) for number, value in enumerate(["new", "paid", "closed"] * 3))}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: the texts of another field do not count', FLAGGED,
         'from shop.models import Order\n\n\ndef is_paid(order: Order):\n    return order.status == "paid"  # <-\n',
         files={**PLACE_MODULE, "BASE:shop/apps.py": "", "shop/reports.py": 'from shop.models import Order\n\n\n' + "\n\n".join(
             'def report_{0}():\n    return Order.objects.filter(comment="{1}")\n'.format(number, value) for number, value in enumerate(["new", "paid", "closed"] * 3))}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: the names stand at other places, the field is written with numbers', NOT_FLAGGED,
         'from shop.models import Job\n\n\ndef running():\n    return Job.objects.filter(state=1)\n',
         files={**PLACE_MODULE, "shop/models.py": 'from django.db import models\n\n\nclass Job(models.Model):\n    class State(models.IntegerChoices):\n'
                '        QUEUED = 0\n        RUNNING = 1\n        DONE = 2\n\n    state = models.IntegerField(choices=State.choices)\n',
                "shop/counts.py": 'from shop.models import Job\n\nLABELS = {Job.State.QUEUED: "waits", Job.State.DONE: "ready"}\n\n\ndef color(job):\n'
                                  '    return [LABELS[Job.State.DONE], LABELS[Job.State.QUEUED]]\n'}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'naming: a number among places that write the names', FLAGGED,
         'from shop.models import Job\n\n\ndef running():\n    return Job.objects.filter(state=1)  # <-\n',
         files={**PLACE_MODULE, "shop/models.py": 'from django.db import models\n\n\nclass Job(models.Model):\n    class State(models.IntegerChoices):\n'
                '        QUEUED = 0\n        RUNNING = 1\n        DONE = 2\n\n    state = models.IntegerField(choices=State.choices)\n',
                "shop/state.txt": "a job has a state\n", "shop/old.py": 'print "the state"\n',   # read by no parser
                "shop/counts.py": 'from shop.models import Job\n\n\ndef done():\n    return Job.objects.filter(state=Job.State.DONE)\n\n\n'
                                  'def queued():\n    return Job.objects.filter(state=Job.State.QUEUED)\n'}),
    Form("USE_EXISTING_CONSTANT/declared-field", 'arguments: a script that is run by hand', NOT_FLAGGED,
         'from shop.models import Order\n\n\ndef seed():\n    return Order.objects.create(status="new")\n', "scripts/seed_orders.py", files=PLACE_MODULE),
    # written-by-name: the project writes the constant by its name as a rule
    Form("USE_EXISTING_CONSTANT/written-by-name", 'arguments: other callers pass the names', FLAGGED,
         MARKED_CALLS + '    mark(task, "lost")  # <-\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/written-by-name", 'strings: the project writes this text more often than the name', NOT_FLAGGED,
         MARKED_CALLS + '    mark(task, "lost")\n\n\ndef again(task):\n    mark(task, "lost")\n    mark(task, "lost")\n    mark(task, "active")\n    mark(task, "queued")\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/written-by-name", 'binding: a function sets the name again at run time', NOT_FLAGGED,
         DAY_CALLS, files={"app/config.py": DAY_MODULE + '\n\ndef move(day):\n    global FIRST_DAY\n    FIRST_DAY = day\n'}),
    Form("USE_EXISTING_CONSTANT/written-by-name", 'binding: another module sets the name again', NOT_FLAGGED,
         DAY_CALLS + '\n\ndef move(day):\n    config.FIRST_DAY = day\n', files={"app/config.py": DAY_MODULE}),
    Form("USE_EXISTING_CONSTANT/written-by-name", 'binding: nobody sets the name again', FLAGGED,
         DAY_CALLS.replace('"2026-04-01")\n', '"2026-04-01")  # <-\n'), files={"app/config.py": DAY_MODULE}),
    Form("USE_EXISTING_CONSTANT/near-collection", 'wrapping: another order in a membership test', FLAGGED,
         'def is_final(state):\n    return state in ["failed", "done", "expired", "canceled"]  # <-\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/near-collection", 'naming: the function never speaks of what the name says', NOT_FLAGGED,
         'def is_over(state):\n    return state in ["failed", "done", "expired", "canceled"]\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/near-collection", 'wrapping: a table of the module is data of its own', NOT_FLAGGED,
         'FINAL_MARKS = dict(red=["done", "failed", "canceled", "expired"])\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/near-collection", 'binding: an ordered list', NOT_FLAGGED,
         'def steps():\n    return ["done", "canceled", "expired", "failed"]\n',
         files=PLACE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-script-place", "js: a field declared with an enum", FLAGGED,
         "import type { Order } from './state';\n\nexport function isPaid(order: Order) {\n  return order.state === 'paid';  // <-\n}\n",
         "web/src/pay.ts", STATE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-script-place", "binding: the type of an object of constants, the project writes its names", FLAGGED,
         "import { TAB, type Tab } from './state';\n\nexport function isFirst(tab: Tab) {\n  return tab === 'overview';  // <-\n}\n\n"
         "export function isSecond(tab: Tab) {\n  return tab === TAB.Bills;\n}\n",
         "web/src/pay.ts", WRITTEN_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-script-place", "binding: the type of an object of constants, nobody writes its names there", NOT_FLAGGED,
         "import type { Tab } from './state';\n\nexport function isFirst(tab: Tab) {\n  return tab === 'overview';\n}\n",
         "web/src/pay.ts", STATE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-script-place", "naming: another field of the same type with an equal text", NOT_FLAGGED,
         "import type { Order } from './state';\n\nexport function isPaid(order: Order) {\n  return order.note === 'paid';\n}\n",
         "web/src/pay.ts", STATE_MODULE),
    Form("USE_EXISTING_CONSTANT/declared-script-place", "strings: a parameter typed with a union of texts", NOT_FLAGGED,
         "export function isPaid(state: 'paid' | 'closed') {\n  return state === 'paid';\n}\n",
         "web/src/pay.ts", STATE_MODULE),
    Form("USE_EXISTING_CONSTANT/same-script-place", "js: the parameter gets the constant in another call", FLAGGED,
         "import { openTab } from './tabs';\n\nexport function start() {\n  return openTab('overview');  // <-\n}\n",
         "web/src/start.ts", WRITTEN_MODULE),
    Form("USE_EXISTING_CONSTANT/same-script-place", "receiver: a function of another module with the same name", NOT_FLAGGED,
         "function openTab(name: string) {\n  return name;\n}\n\nexport function start() {\n  return openTab('overview');\n}\n",
         "web/src/start.ts", STATE_MODULE),
    Form("USE_EXISTING_CONSTANT/script-written-by-name", "js: the key of a store the project writes by its name", FLAGGED,
         "export function leave() {\n  localStorage.removeItem('shop:token');  // <-\n}\n",
         "web/src/leave.ts", STORE_MODULE),
    Form("USE_EXISTING_CONSTANT/script-written-by-name", "strings: the project writes the text as often as the name", NOT_FLAGGED,
         "export function leave() {\n  localStorage.removeItem('shop:token');\n}\n",
         "web/src/leave.ts", dict(STORE_MODULE, **{"web/src/old.ts": "export const old = () => [read('shop:token'),\n  read('shop:token')];\n"})),
    Form("USE_EXISTING_CONSTANT/script-written-by-name", "binding: only its own module reads the constant", NOT_FLAGGED,
         "export function leave() {\n  localStorage.removeItem('shop:token');\n}\n",
         "web/src/leave.ts", {"web/package.json": STORE_MODULE["web/package.json"], "web/src/keys.ts": STORE_MODULE["web/src/keys.ts"] + "\nexport const all = [TOKEN_KEY,\n  TOKEN_KEY];\n"}),
    Form("USE_EXISTING_CONSTANT/script-written-by-name", "naming: two constants have the text", NOT_FLAGGED,
         "export function leave() {\n  localStorage.removeItem('shop:token');\n}\n",
         "web/src/leave.ts", dict(STORE_MODULE, **{"web/src/events.ts": "export const TOKEN_EVENT = 'shop:token';\n"})),
    Form("USE_EXISTING_CONSTANT/script-written-by-name", "receiver: the name of a field", NOT_FLAGGED,
         "export function leave(rows) {\n  return rows['shop:token'];\n}\n",
         "web/src/leave.ts", STORE_MODULE),
]

AXES = {
    "USE_EXISTING_CONSTANT/declared-script-place": {
        "receiver": "n/a: a form of same-script-place",
        "arguments": "n/a: an argument is one more place: form of same-script-place",
        "iteration": "n/a: a loop does not change the place of a text",
        "wrapping": "n/a: what is left out is decided once for the search in scripts",
        "async": "n/a: await does not change the place of a text",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "USE_EXISTING_CONSTANT/script-written-by-name": {
        "arguments": "n/a: an argument is one more place: form of same-script-place",
        "iteration": "n/a: a loop does not change the place of a text",
        "wrapping": "n/a: what is left out is decided once for the search in scripts",
        "async": "n/a: await does not change the place of a text",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "USE_EXISTING_CONSTANT/same-script-place": {
        "naming": "n/a: a form of declared-script-place",
        "binding": "n/a: a form of declared-script-place",
        "strings": "n/a: a form of declared-script-place",
        "arguments": "n/a: an argument is one more place: form of same-script-place",
        "iteration": "n/a: a loop does not change the place of a text",
        "wrapping": "n/a: what is left out is decided once for the search in scripts",
        "async": "n/a: await does not change the place of a text",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "USE_EXISTING_CONSTANT/declared-field": {
        "binding": "n/a: a value that comes through a parameter is told as passed-value: form of passed-value",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search by place reads Python only",
    },
    "USE_EXISTING_CONSTANT/written-by-name": {
        "naming": "n/a: the place decides, not its name",
        "wrapping": "n/a: lists and conditions are taken apart once for all sub-rules: forms of declared-field",
        "receiver": "n/a: the receiver is resolved the same way for all sub-rules: forms of declared-field",
        "iteration": "n/a: a loop does not change the place of a literal: form of declared-field",
        "async": "n/a: await does not change the place of a literal: form of declared-field",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search by place reads Python only",
    },
    "USE_EXISTING_CONSTANT/near-collection": {
        "naming": "n/a: the place decides, not its name",
        "arguments": "n/a: an argument is one more place: forms of declared-field",
        "strings": "n/a: texts are compared as a whole: forms of ByValue in test_rc_slots.py",
        "receiver": "n/a: the receiver is resolved the same way for all sub-rules: forms of declared-field",
        "iteration": "n/a: a loop does not change the place of a literal: form of declared-field",
        "async": "n/a: await does not change the place of a literal: form of declared-field",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search by place reads Python only",
    },
    "USE_EXISTING_CONSTANT/passed-value": {
        "naming": "n/a: only the place or the value counts",
        "receiver": "n/a: the receiver is resolved the same way for all sub-rules: forms of declared-field",
        "arguments": "n/a: an argument is one more place: forms of declared-field",
        "iteration": "n/a: a loop does not change the place of a literal: form of declared-field",
        "async": "n/a: await does not change the place of a literal: form of declared-field",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search by place reads Python only",
        "wrapping": "n/a: lists and conditions are taken apart once for all sub-rules: forms of declared-field",
    },
    "USE_EXISTING_CONSTANT/string-literal": {
        "naming": "n/a: how a name and a text are compared: forms of ByValue in test_rc_slots.py",
        "receiver": "n/a: a script place is read by its tokens, the receiver does not change it",
        "arguments": "n/a: a script place is read by its tokens: the js forms",
        "iteration": "n/a: a loop does not change the place of a text",
        "binding": "n/a: which constant a script can import: the js forms",
        "wrapping": "n/a: what is left out is decided once for the search in scripts",
        "async": "n/a: await does not change the place of a text",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
    "USE_EXISTING_CONSTANT/enum-member": {
        "naming": "n/a: how a name and a text are compared: forms of ByValue in test_rc_slots.py",
        "receiver": "n/a: a script place is read by its tokens, the receiver does not change it",
        "arguments": "n/a: a script place is read by its tokens: the js forms",
        "iteration": "n/a: a loop does not change the place of a text",
        "strings": "n/a: a member text is matched as a whole text, forms of string-literal",
        "binding": "n/a: which constant a script can import: the js forms",
        "wrapping": "n/a: what is left out is decided once for the search in scripts",
        "async": "n/a: await does not change the place of a text",
        "py2": "n/a: a rule for JavaScript and TypeScript",
    },
}
