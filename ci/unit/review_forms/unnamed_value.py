"""Forms of the UNNAMED_VALUE sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- of the file at
path is reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED). files holds the other files of the repository."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("shop/views.py", None)


def parcels(field="state = models.CharField(max_length=9)"):
    return {
        "shop/__init__.py": "",
        "config/settings.py": 'INSTALLED_APPS = ["django.contrib.contenttypes", "shop"]\nDATABASES = {}\n',
        "shop/models.py": "from django.db import models\n\n\nclass Parcel(models.Model):\n    " + field
                          + "\n    title = models.CharField(max_length=9)\n",
        "shop/tasks.py": 'from shop.models import Parcel\n\n\ndef lose(parcel: Parcel):\n    if parcel.state != "missing":\n'
                         '        parcel.state = "missing"\n        parcel.title = "missing"\n',
    }


STEPS = {"shop/__init__.py": "",
         "shop/map.py": 'def is_late(step):\n    if step in {"check", "draft", "send", "sign"}:\n        return None\n'
                         '    return step not in ("draft", "check", "sign", "send")\n'}
IN_ORDER = {"shop/__init__.py": "",
            "shop/texts.py": "def short(text):\n    return text.strip()\n",
            "shop/map.py": 'from shop.texts import short\n\n\ndef is_late(step):\n    if short(step) in ("draft", "check", "sign", "send"):\n        return None\n    return step not in ("draft", "check", "sign", "send")\n'}
ASKED = dict(parcels(), **{"shop/tasks.py": 'from shop.models import Parcel\n\n\ndef lose(parcel: Parcel):\n    if parcel.state != "missing":\n        parcel.notify()\n'
                           '    return Parcel.objects.exclude(state="missing")\n'})

FORMS = [
    Form("UNNAMED_VALUE/field-set-and-asked", "arguments: a lookup by the text two other places of the field hold", FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing")  # <-\n', files=parcels()),
    Form("UNNAMED_VALUE/field-set-and-asked", "receiver: compared on a typed parameter", FLAGGED,
         'from shop.models import Parcel\n\n\ndef is_lost(parcel: Parcel):\n    return parcel.state == "missing"  # <-\n', files=parcels()),
    Form("UNNAMED_VALUE/field", "receiver: only asked for, another system writes it", FLAGGED,
         'from shop.models import Parcel\n\n\ndef is_lost(parcel: Parcel):\n    return parcel.state == "missing"  # <-\n', files=ASKED),
    Form("UNNAMED_VALUE/field-set-and-asked", "arguments: only asked for, another system writes it", NOT_FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing")\n', files=ASKED),
    Form("UNNAMED_VALUE/field-set-and-asked", "naming: a field that holds free text", NOT_FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(title="missing")\n', files=parcels()),
    Form("UNNAMED_VALUE/field-set-and-asked", "binding: the text has a name", NOT_FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing")\n',
         files=dict(parcels(), **{"shop/states.py": 'import enum\n\n\nclass State(enum.Enum):\n    MISSING = "missing"\n'})),
    Form("UNNAMED_VALUE/field-set-and-asked", "binding: a type of another module lists what the field may hold", NOT_FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing")\n',
         files=dict(parcels(), **{"shop/schemas.py": 'from typing import Literal\n\n\nclass ParcelOut:\n    state: Literal["missing", "sent"]\n'})),
    Form("UNNAMED_VALUE/field-set-and-asked", "strings: a constraint of the table lists what the field may hold", NOT_FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing")\n',
         files=dict(parcels(), **{"shop/tables.py": 'CHECKS = {"parcel_state": "state IN (\'missing\', \'sent\')"}\n'})),
    Form("UNNAMED_VALUE/field-set-and-asked", "receiver: a type lists the text for another field", FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing")  # <-\n',
         files=dict(parcels(), **{"shop/schemas.py": 'from typing import Literal\n\n\nclass FileOut:\n    upload: Literal["missing", "sent"]\n'})),
    Form("UNNAMED_VALUE/list-asked", "wrapping: the same test in two modules", FLAGGED,
         'from shop.texts import short\n\n\ndef is_early(step):\n    return short(step) in ["draft", "check", "sign", "send"]  # <-\n', files=IN_ORDER),
    Form("UNNAMED_VALUE/list-asked", "wrapping: a frozenset and the ends of a path", FLAGGED,
         'from shop.texts import short\n\n\ndef is_early(step):\n    return short(step) in frozenset({"draft", "check", "sign", "send"}) or step.endswith(tuple(["draft"]))  # <-\n', files=IN_ORDER),
    Form("UNNAMED_VALUE/list-asked", "naming: a type of the project lists the values", NOT_FLAGGED,
         'from shop.texts import short\n\n\ndef is_early(step):\n    return short(step) in ("draft", "check", "sign", "send")\n',
         files=dict(IN_ORDER, **{"shop/kinds.py": 'from typing import Literal\n\nStep = Literal["draft", "check", "sign", "send", "lost"]\n'})),
    Form("UNNAMED_VALUE/list-asked", "receiver: the other place belongs to a program of its own", NOT_FLAGGED,
         'from shop.texts import short\n\n\ndef is_early(step):\n    return short(step) in ("draft", "check", "sign", "send")\n',
         files={**{path.replace("shop/map.py", "mail/map.py"): text for path, text in IN_ORDER.items()}, "mail/Dockerfile": "FROM python\n", "mail/__init__.py": ""}),
    Form("UNNAMED_VALUE/list-asked", "naming: a list that is no test", NOT_FLAGGED,
         'from shop.texts import short\n\n\ndef steps():\n    return [short(step) for step in ["draft", "check", "sign", "send"]]\n', files=IN_ORDER),
    Form("UNNAMED_VALUE/list-asked", "strings: the letters of an answer", NOT_FLAGGED,
         'from shop.texts import short\n\n\ndef is_early(step):\n    return short(step) in ["dr", "ch", "si", "se"]\n',
         files={name: text.replace("draft", "dr").replace("check", "ch").replace("sign", "si").replace("send", "se") for name, text in IN_ORDER.items()}),
    Form("UNNAMED_VALUE/list-in-order", "wrapping: the same texts in one order in two modules", FLAGGED,
         'from shop.texts import short\n\n\ndef steps():\n    return [short(step) for step in ["draft", "check", "sign", "send"]]  # <-\n', files=IN_ORDER),
    Form("UNNAMED_VALUE/list-in-order", "binding: a script that takes nothing from the project", NOT_FLAGGED,
         'def is_early(step):\n    return step in ["draft", "check", "sign", "send"]\n', files=IN_ORDER),
    Form("UNNAMED_VALUE/list-in-order", "arguments: the list names the parts of its own function", NOT_FLAGGED,
         'from shop.texts import short\n\n\ndef work(timer, order):\n    clock = timer(steps=["draft", "check", "sign", "send"])\n    clock.start("draft")\n    clock.start("check")\n'
         '    return short(order)\n', files=IN_ORDER),
    Form("UNNAMED_VALUE/list-in-order", "wrapping: the file is written by a program", NOT_FLAGGED,
         '"""' + "The licence of the shop. " * 40 + '"""\n# This file is auto generated, do not edit\nfrom shop.texts import short\n\n\ndef steps():\n    return [short(step) for step in ["draft", "check", "sign", "send"]]\n', files=IN_ORDER),
    Form("UNNAMED_VALUE/list-in-order", "strings: the letters of an answer", NOT_FLAGGED,
         'from shop.texts import short\n\n\ndef is_early(step):\n    return short(step) in ["dr", "ch", "si", "se"]\n',
         files={name: text.replace("draft", "dr").replace("check", "ch").replace("sign", "si").replace("send", "se") for name, text in IN_ORDER.items()}),
    Form("UNNAMED_VALUE/list-in-order", "strings: another order was chosen for another question", NOT_FLAGGED,
         'def steps():\n    return ["check", "draft", "sign", "send"]\n', files=IN_ORDER),
    Form("UNNAMED_VALUE/list-in-order", "naming: the copy of a module for another version", NOT_FLAGGED,
         'def is_early(step):\n    return step in ["draft", "check", "sign", "send"]\n', files={"shop/__init__.py": "", "shop/map_v2.py": IN_ORDER["shop/map.py"]}),
    Form("UNNAMED_VALUE/field", "naming: a field that holds free text", NOT_FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(title="missing")\n', files=parcels()),
    Form("UNNAMED_VALUE/field", "binding: the text has a name", NOT_FLAGGED,
         'from shop.models import Parcel\n\n\ndef lost():\n    return Parcel.objects.filter(state="missing")\n',
         files=dict(parcels(), **{"shop/states.py": 'import enum\n\n\nclass State(enum.Enum):\n    MISSING = "missing"\n'})),
    Form("UNNAMED_VALUE/list", "wrapping: the same texts in a list, a tuple and a set of two modules", FLAGGED,
         'def is_early(step):\n    return step in ["draft", "check", "sign", "send"]  # <-\n', files=STEPS),
    Form("UNNAMED_VALUE/list", "strings: one text differs", NOT_FLAGGED,
         'def is_early(step):\n    return step in ["draft", "check", "sign", "print"]\n', files=STEPS),
]

AXES = {
    "UNNAMED_VALUE/field-set-and-asked": {
        "iteration": "n/a: a loop does not change the place of a literal",
        "strings": "n/a: texts are compared as a whole",
        "wrapping": "n/a: a list in __in is taken apart as in USE_EXISTING_CONSTANT/declared-field",
        "async": "n/a: await does not change the place of a literal",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search reads Python only",
    },
    "UNNAMED_VALUE/field": {
        "arguments": "n/a: the forms of field-set-and-asked",
        "iteration": "n/a: a loop does not change the place of a literal",
        "strings": "n/a: texts are compared as a whole",
        "wrapping": "n/a: a list in __in is taken apart as in USE_EXISTING_CONSTANT/declared-field",
        "async": "n/a: await does not change the place of a literal",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search reads Python only",
    },
    "UNNAMED_VALUE/list-asked": {
        "receiver": "n/a: a list has no receiver",
        "arguments": "n/a: the value that is asked about does not matter",
        "iteration": "n/a: a loop over the list is list-in-order",
        "binding": "n/a: a named list is USE_EXISTING_CONSTANT/near-collection",
        "async": "n/a: await does not change a list",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search reads Python only",
    },
    "UNNAMED_VALUE/list-in-order": {
        "receiver": "n/a: a list has no receiver",
        "arguments": "n/a: the place of the list does not matter",
        "iteration": "n/a: a loop does not change the texts of a list",
        "binding": "n/a: a named list is USE_EXISTING_CONSTANT/near-collection",
        "async": "n/a: await does not change a list",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search reads Python only",
    },
    "UNNAMED_VALUE/list": {
        "naming": "n/a: the texts are compared, not the name of the place",
        "receiver": "n/a: a list has no receiver",
        "arguments": "n/a: the place of the list does not matter",
        "iteration": "n/a: a loop does not change the texts of a list",
        "binding": "n/a: a named list is USE_EXISTING_CONSTANT/near-collection",
        "async": "n/a: await does not change a list",
        "py2": "n/a: a file that does not parse under Python 3 is not checked by the AST checks",
        "js": "n/a: the search reads Python only",
    },
}
