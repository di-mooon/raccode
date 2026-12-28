"""Unit tests of src/raccode/slots: a literal that has a name, constants defined twice, values without a name.
The forms are in review_forms/_constant_slots.py.

One form by hand: python ci/unit/test_rc_slots.py --forms lookup"""
import contextlib
import gc
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
import unittest
import weakref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from load_modules import REPO, load

rc_model = load("src/raccode/model/api.py")
from raccode import core    # noqa: E402 - load_modules puts the package on the path
from raccode.rules import constants    # noqa: E402
from raccode.slots import memory    # noqa: E402
from raccode.slots.api import ConstantSlots      # noqa: E402 - load_modules puts the package on the path
from raccode.slots.memory import Allowance, Budget, collected_by_budget, light_model          # noqa: E402
from raccode.slots.rules import ConstantRules    # noqa: E402

FORMS_FILE = REPO / "ci" / "unit" / "review_forms" / "_constant_slots.py"
MARK = re.compile(r"[ \t]*# <- (\S+)$")


def data_of(file):
    spec = importlib.util.spec_from_file_location("forms" + file.stem, str(file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_forms():
    module = data_of(FORMS_FILE)
    projects = {name: {"shop/views.py": text} for name, text in module.FORMS.items()}
    projects.update(module.PROJECTS)
    return module.MODELS, projects


MODELS, PROJECTS = load_forms()


def rules_of(folder, files, budget=None):
    for name, text in files.items():
        path = Path(folder, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(MARK.sub("", line) for line in text.split("\n")), encoding="utf-8")
    return ConstantRules(ConstantSlots(rc_model.ProjectModel(folder, cache_dir=False), budget), with_waiting=True)


def expected_of(files):
    return {(name, number, mark.group(1)) for name, text in files.items() for number, line in enumerate(text.split("\n"), 1) for mark in [MARK.search(line)] if mark}


def reported(rules, files, lines=None):
    """named: a constant is known for the value of the line, but the place does not prove that it is meant."""
    found = {(name, item.line, "{}/{}".format(item.code, item.sub_rule)) for name in files if name.endswith(".py") for item in rules.of_file(name, lines)}
    told = {(name, line) for name, line, rule_id in found if rule_id.startswith("USE_EXISTING_CONSTANT/")}
    return found | {(name, line, "named") for name, line in rules.named_lines - told if name in files}


class AfterEveryFile(Budget):
    def is_spent(self):
        return True

    def start_again(self):
        """Without the collector: it would take a tenth of a second a file."""


class Gate(unittest.TestCase):
    """DUPLICATES_GATE and the sub-rules of a repeated constant: exact copies block, what is off by default stays off."""

    def levels(self, gate):
        found = {}
        with mock.patch.dict(os.environ, DUPLICATES_GATE=gate, REVIEW_ALL_CODES="off"):
            core.duplicates_block.cache_clear()
            self.addCleanup(core.duplicates_block.cache_clear)
            for rule_id in ("USE_EXISTING_CONSTANT/declared-field", "USE_EXISTING_CONSTANT/enum-member",
                            "USE_EXISTING_CONSTANT/string-literal", "UNNAMED_VALUE/list", "DUPLICATE_BLOCK/block-copy", "DUPLICATE_BLOCK/existing-helper",
                            "DUPLICATE_FUNCTION/override"):
                code, sub_rule = rule_id.split("/")
                findings = core.FindingList()
                findings.add(core.CHECK, "shop/a.py", 1, code, "message", "fix", sub_rule=sub_rule)
                core.hide_default_off(findings, None, [])
                found[rule_id] = findings.findings[0][0] if findings.findings else "hidden"
        return found

    def test_levels(self):
        on_check = {"USE_EXISTING_CONSTANT/declared-field": "CHECK", "USE_EXISTING_CONSTANT/enum-member": "hidden",
                    "USE_EXISTING_CONSTANT/string-literal": "hidden", "UNNAMED_VALUE/list": "hidden", "DUPLICATE_BLOCK/block-copy": "CHECK", "DUPLICATE_BLOCK/existing-helper": "CHECK",
                    "DUPLICATE_FUNCTION/override": "CHECK"}
        self.assertEqual(on_check, self.levels("report"))
        self.assertEqual(dict(on_check, **{"DUPLICATE_BLOCK/block-copy": "BLOCKING",
                                            "DUPLICATE_BLOCK/existing-helper": "BLOCKING"}), self.levels("block"))


class LettingGo(unittest.TestCase):
    FILES = {"shop/models.py": """from django.db import models


class Order(models.Model):
    class Status(models.TextChoices):
        PAID = "paid", "Paid"

    status = models.CharField(max_length=10, choices=Status.choices)
    carrier = models.CharField(max_length=10)
""", "shop/a.py": """from shop.models import Order


def first(order: Order):
    return order.status == Order.Status.PAID and order.carrier == "pigeon_post"
""", "shop/b.py": """from shop.models import Order


def second(order: Order):
    return order.carrier == "pigeon_post" or order.status == Order.Status.PAID
"""}

    def test_nothing_of_the_old_model_stays(self):
        """With the garbage collector on a budget too: a model that was frozen together with the facts would stay until the end of the search."""
        for way in (contextlib.nullcontext, collected_by_budget):
            with self.subTest(way.__name__), tempfile.TemporaryDirectory() as folder, way():
                Path(folder, "shop").mkdir()
                for name, text in self.FILES.items():
                    Path(folder, name).write_text(text, encoding="utf-8")
                slots = ConstantSlots(light_model(folder), budget=Budget(blocks=-10 ** 9))   # lets go after every file
                old, alive = [], []

                def watched(slots=slots, relax=slots.relax, old=old, alive=alive):
                    old.append(weakref.ref(slots.model))
                    relax()
                    alive.append(old[-1]() is not None)
                slots.relax = watched
                rules = ConstantRules(slots)
                rules.survey(None)
                for _ in rules.of_files({name: None for name in self.FILES}):
                    pass
                self.assertGreater(len(alive), 6)
                self.assertNotIn(True, alive)
            self.assertTrue(gc.isenabled())

    def test_swallowers_stay_with_the_search(self):
        """Names of context managers go from model to model of the search, but not into the common model: models of the search do not read the largest files, the common one does."""
        text = "from contextlib import contextmanager\n\n\n@contextmanager\ndef quiet():\n    try:\n        yield\n    except ValueError:\n        pass\n"
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "small.py").write_text(text.replace("quiet", "calm"), encoding="utf-8")
            Path(folder, "big.py").write_text(text + "# a table\n" * 50, encoding="utf-8")
            with mock.patch.object(memory, "LARGEST_TEXT", 300):
                whole = rc_model.ProjectModel(folder, cache_dir=False)
                slots = ConstantSlots(whole, budget=Budget(blocks=-10 ** 9))
                found = slots.model._swallowing_managers()
                before = slots.model
                slots.relax()
                self.assertIsNot(before, slots.model)
                self.assertIs(found, slots.model._swallowers)   # not read again
                self.assertEqual(({"calm"}, {"calm", "quiet"}), (found, whole._swallowing_managers()))

    def test_answers_stay_with_the_search(self):
        """The known types of fields and functions go to the new model of the search: they name places, and that model is asked about them. They do not hold the tree of the old model."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop.py").write_text("class Card:\n    limits: tuple[int, ...] = ()\n\n\nclass Order:\n    def __init__(self):\n        self.card = Card()\n        self.total = 0\n\n\n"
                                               "def made():\n    return Order()\n\n\nCARD, TOTAL, LIMITS = made().card, made().total, made().card.limits\n", encoding="utf-8")
            slots = ConstantSlots(rc_model.ProjectModel(folder, cache_dir=False), budget=Budget(blocks=-10 ** 9))

            def types():
                values = slots.model.tree("shop.py").body[-1].value.elts
                return [slots.model.type_of(value, "shop.py") for value in values]
            before, old = types(), weakref.ref(slots.model)
            self.assertEqual("shop.Card", before[0].name)
            slots.relax()
            del before
            gc.collect()
            self.assertIsNone(old())
            kept = [found for known in (slots.model.types._attributes, slots.model.types._returns) for found in known.values()]
            self.assertEqual(["builtins.int", "builtins.tuple", "shop.Card", "shop.Order"], sorted(found.name for found in kept if found is not None))
            self.assertEqual({slots.model}, {found.definition._model for found in kept if found is not None and found.definition is not None})
            with mock.patch.object(type(slots.model.types), "_attribute_value", side_effect=AssertionError):
                self.assertEqual(["shop.Card", "builtins.int", "builtins.tuple"], [found.name for found in types()])

    def test_part_that_is_off_is_not_searched(self):
        """Parts of the search that are switched off do not run, the other findings are the same."""
        files = dict(self.FILES, **{"shop/c.py": self.FILES["shop/a.py"].replace("Order.Status.PAID", '"paid"') + '\n\nBILLING_RUN_LOCK_KEY = "billing:run_lock"\n\n\ndef drop(store):\n    return store.delete(BILLING_RUN_LOCK_KEY)\n',
                                    "shop/d.py": 'BILLING_LOCK = "billing:run_lock"\n\n\ndef take(store):\n    return store.add(BILLING_LOCK)\n'})
        off = {"UNNAMED_VALUE/field", "UNNAMED_VALUE/list", "UNNAMED_VALUE/field-set-and-asked", "UNNAMED_VALUE/list-in-order", "UNNAMED_VALUE/list-asked",
               "USE_EXISTING_CONSTANT/near-collection", "DUPLICATE_CONSTANT/one-fact"}
        found, looked = {}, {}
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop").mkdir()
            for name, text in files.items():
                Path(folder, name).write_text(text, encoding="utf-8")
            for is_silent in (lambda rule_id: False, off.__contains__):
                rules = ConstantRules(ConstantSlots(light_model(folder)), is_silent=is_silent)
                with mock.patch.object(rules.twins, "of_file", wraps=rules.twins.of_file) as twins, \
                        mock.patch.object(rules.unnamed, "of_file", wraps=rules.unnamed.of_file) as unnamed:
                    asked = {name: None for name in files}
                    rules.survey(asked)
                    found[is_silent("UNNAMED_VALUE/list")] = {(item.file, item.line, item.code + "/" + item.sub_rule) for _, items in rules.of_files(asked) for item in items}
                    looked[is_silent("UNNAMED_VALUE/list")] = twins.called, unnamed.called
        self.assertEqual({False: (True, True), True: (False, False)}, looked)
        self.assertEqual({"UNNAMED_VALUE/field", "DUPLICATE_CONSTANT/one-fact", "USE_EXISTING_CONSTANT/declared-field"}, {item[2] for item in found[False]})
        self.assertEqual({item for item in found[False] if item[2] not in off}, found[True])

    def test_places_are_told_in_the_order_of_the_files(self):
        """The order in which the values are asked does not change the text of a finding."""
        text = "from shop.models import Order\n\n\ndef is_{0}(pk):\n    return Order.objects.get(pk=pk).status == \"{0}\"\n"
        files = {"shop/__init__.py": "", "shop/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    status = models.CharField(max_length=9)\n",
                 "shop/a.py": text.format("closed"), "shop/b.py": text.format("waiting"), "shop/c.py": text.format("closed"),
                 "shop/d.py": text.format("closed") + text.format("waiting") * 2}
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop").mkdir()
            for name, content in files.items():
                Path(folder, name).write_text(content, encoding="utf-8")
            told = []
            for values in (["closed", "waiting"], ["waiting", "closed"]):
                unnamed = ConstantRules(ConstantSlots(light_model(folder))).unnamed
                unnamed.survey(values)
                told.append([[file for file, _line in item.places] for name in ("shop/a.py", "shop/b.py") for item in unnamed.of_file(name)])
        self.assertEqual([["shop/a.py", "shop/c.py", "shop/d.py"], ["shop/b.py", "shop/d.py", "shop/d.py"]], told[0])
        self.assertEqual(told[0], told[1])


class HowMuchIsRead(unittest.TestCase):
    TEXTS = {"lib/far.py": "x" * 10, "shop/api/near.py": "x" * 10, "shop/big.py": "x" * 90, "shop/orders.py": "x" * 10, "shop/pay.py": "x" * 10}
    CHANGE = {"shop/orders.py": {1}, "shop/pay.py": {1, 2, 3}, "shop/big.py": {1, 2}}

    def read(self, limit, seconds=None):
        allowance = Allowance({"uses": limit}, self.CHANGE, seconds)
        return list(allowance.within(self.TEXTS, "uses", self.TEXTS.get)), allowance

    def test_the_nearest_files_in_the_given_order(self):
        for limit, left_out in ((130, []), (129, ["lib/far.py"]), (30, ["lib/far.py", "shop/big.py"]), (10, ["lib/far.py", "shop/api/near.py", "shop/big.py", "shop/orders.py"])):
            with self.subTest(limit=limit):
                files, allowance = self.read(limit)
                self.assertEqual([file for file in self.TEXTS if file not in left_out], files)
                self.assertEqual({"uses": left_out} if left_out else {}, allowance.missed)
                self.assertFalse(allowance.is_stopped)

    def test_a_step_without_a_limit(self):
        self.assertEqual(list(self.TEXTS), list(Allowance({"files": 1}).within(self.TEXTS, "uses", self.TEXTS.get)))

    def test_the_brake(self):
        files, allowance = self.read(1000, -1)
        self.assertEqual(([], {"uses": list(self.TEXTS)}, True), (files, allowance.missed, allowance.is_stopped))

    def test_the_report_says_what_was_not_read(self):
        files = PROJECTS["lookup"]
        with tempfile.TemporaryDirectory() as folder:
            rules = rules_of(folder, files)
            self.assertEqual("", rules.missed())
            rules.slots.allowance = Allowance({"files": 1}, dict.fromkeys(files))
            self.assertEqual([], list(rules.of_files(dict.fromkeys(["shop/views.py"]))))
            self.assertEqual("repeated constants: too much text for one search, the files nearest to the change were read: 1 files were not compared "
                             "(the first one: shop/views.py)", rules.missed())


class WhereAValueIsGiven(unittest.TestCase):
    def test_behind_a_name(self):
        text = """PAID = "paid"
state: Literal["open"] = "new"
first, second = "one", "two"
def f(kind="default"):
    if kind == "asked":
        return dict(key="word")
    late = (
        "below")
    LONG = \'\'\'top
bottom\'\'\' + "top\\nbottom"
"""
        with tempfile.TemporaryDirectory() as folder:
            vocabularies = rules_of(folder, {"shop/a.py": text}).slots.vocabularies
            given = [value for value in ("paid", "open", "new", "one", "two", "default", "asked", "word", "below", "\n", "top\nbottom") if vocabularies._defines("shop/a.py", value)]
        self.assertEqual(["paid", "new", "one", "two", "top\nbottom"], given)


class Crash(unittest.TestCase):
    def test_a_crash_leaves_the_findings_of_the_other_check(self):
        findings = core.FindingList()
        findings.add(core.CHECK, "shop/views.py", 1, "DUPLICATE_CONSTANT", "message", "fix", sub_rule="same-folder")
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "shop").mkdir()
            Path(folder, "shop/views.py").write_text("x = y == 'paid_twice'\n", encoding="utf-8")
            model = light_model(folder)
            with mock.patch.object(constants, "project_model", return_value=model), mock.patch.object(constants, "texts_written_by_name", side_effect=MemoryError):
                with self.assertRaises(MemoryError):
                    constants.check_repeated_constants(["shop/views.py"], {"shop/views.py": {1}}, mock.Mock(whole_project=False), findings, [])
        self.assertEqual(["DUPLICATE_CONSTANT/same-folder"], [finding.rule_id for finding in findings.findings])


class Forms(unittest.TestCase):
    def test_forms(self):
        for name, files in PROJECTS.items():
            with self.subTest(form=name), tempfile.TemporaryDirectory() as folder:
                self.assertEqual(expected_of(files), reported(rules_of(folder, dict(MODELS, **files)), files))


    def test_the_same_answers_when_the_trees_are_let_go_after_every_file(self):
        for name, files in PROJECTS.items():
            for asked in (None, {file: None for file in files if file.endswith(".py")}):
                with self.subTest(form=name, asked=asked), tempfile.TemporaryDirectory() as folder:
                    rules = rules_of(folder, dict(MODELS, **files), AfterEveryFile())
                    rules.survey(asked)
                    self.assertEqual(expected_of(files), reported(rules, files))


class ByValue(unittest.TestCase):
    """The texts whose place says nothing: what the value alone leads to, before Habit decides (rules/constants.py: texts_written_by_name)."""
    RUN = ("import sys; sys.path.insert(0, {!r}); from raccode.rules import constants; constants.text_by_name = lambda *of_place: 'a candidate'; "
           "from raccode.__main__ import start; sys.argv = ['raccode', '--all', '--no-django', '--only', 'USE_EXISTING_CONSTANT']; sys.exit(start())")

    def lines_of(self, form):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in {**(form.files or {}), form.path: form.code.replace("  # <-", "")}.items():
                Path(folder, name).parent.mkdir(parents=True, exist_ok=True)
                Path(folder, name).write_text(text, encoding="utf-8")
            env = dict({name: value for name, value in os.environ.items() if not name.startswith("GIT_")}, REVIEW_ALL_CODES="on")
            for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qm", "base"]):
                subprocess.run(["git", *command], cwd=folder, check=True, capture_output=True, env=env)
            done = subprocess.run([sys.executable, "-B", "-c", self.RUN.format(str(REPO / "src"))], cwd=folder, capture_output=True, text=True, encoding="utf-8", env=env)
        self.assertEqual((0, False), (done.returncode, "Traceback" in done.stderr), done.stdout + done.stderr)
        return {int(line) for line in re.findall(re.escape(form.path) + r":(\d+) \[USE_EXISTING_CONSTANT\] value a candidate", done.stdout)}

    def test_forms(self):
        forms = data_of(FORMS_FILE.with_name("_texts_by_value.py")).FORMS
        with ThreadPoolExecutor(8) as pool:
            for form, lines in zip(forms, pool.map(self.lines_of, forms)):
                with self.subTest(form=form.axis_variant):
                    marked = {number for number, line in enumerate(form.code.split("\n"), 1) if line.endswith("# <-")}
                    self.assertEqual(form.kind == "FLAGGED", bool(marked))
                    self.assertEqual(marked, lines)

    def test_a_text_only_a_literal_type_names_is_left_out(self):
        name = "parameters, variables and the members themselves"
        with tempfile.TemporaryDirectory() as folder:
            slots = rules_of(folder, dict(MODELS, **PROJECTS[name])).slots
            answers = [constants.is_open_text(slots, "shop/tags.py", line, "tool") for line in (6, 7, 8, 12, 13)]
        self.assertEqual([False, False, False, True, True], answers)


class Report(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def rules(self, name):
        return rules_of(self.folder.name, dict(MODELS, **PROJECTS[name]))

    def test_message_names_the_constant_and_the_reason(self):
        finding, = self.rules("lookup").of_file("shop/views.py")
        self.assertEqual("'new' is Order.Status.NEW (shop/models.py:8): field status takes its values from Status.", finding.message)

    def test_a_member_of_a_plain_enum_is_written_as_the_place_takes_it(self):
        code = {
            "shop/typed.py": ("""from shop.models import DeliveryKind


def is_locker(kind: DeliveryKind):
    return kind == "locker"
""", "DeliveryKind.LOCKER"),
            "shop/column.py": ("""from django.db import models
from shop.models import DeliveryKind


class Trip(models.Model):
    way = models.CharField(max_length=9, choices=[(kind.value, kind.name) for kind in DeliveryKind])


def make():
    return Trip(way="pickup")
""", "DeliveryKind.PICKUP.value"),
            "shop/used.py": ("""from shop.models import DeliveryKind


def send(parcel):
    parcel.apply_kind(DeliveryKind.LOCKER)


def mark(kind=None):
    return kind


def both():
    return mark(DeliveryKind.LOCKER), mark("locker")
""", "DeliveryKind.LOCKER")}
        rules = rules_of(self.folder.name, dict(MODELS, **{name: text for name, (text, _name) in code.items()}))
        for name, (_text, expected) in code.items():
            with self.subTest(file=name):
                finding, = rules.of_file(name)
                self.assertIn(" is {} (".format(expected), finding.message)

    def test_one_finding_for_a_line_with_two_values(self):
        first = self.rules("lookup in a list and in Q").of_file("shop/views.py")[0]
        self.assertIn("'new' is Order.Status.NEW", first.message)
        self.assertIn("'closed' is Order.Status.CLOSED", first.message)

    def test_a_module_of_data_is_not_read(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "codes.py").write_text("CODES = [\n" + "    'AAAA',\n" * 200_000 + "]\n", encoding="utf-8")
            Path(folder, "jobs.py").write_text("LIMIT = 1\n", encoding="utf-8")
            model = light_model(folder)
            self.assertEqual([False, True], [model.tree(name) is not None for name in ("codes.py", "jobs.py")])

    def test_message_names_the_group_of_constants(self):
        finding, = self.rules("other callers pass the names").of_file("shop/views.py")
        self.assertRegex(finding.message, r"^'lost' is STATE_LOST .*: value of mark\(\) gets another one of STATE_ACTIVE and the 2 constants next to it in shop/views.py:\d+; the project writes the names in 2 places, the texts in 1\.$")

    def test_what_is_not_proven_is_off(self):
        rules = self.rules("an enum defined twice")
        self.assertEqual(["DUPLICATE_CONSTANT"], [item.code for item in rules.of_file("shop/one.py")])
        self.assertEqual([], ConstantRules(rules.slots).of_file("shop/one.py"))

    def test_only_the_changed_lines(self):
        rules = self.rules("create, update and assignment")
        self.assertEqual({("shop/views.py", 6, "USE_EXISTING_CONSTANT/declared-field")}, reported(rules, ["shop/views.py"], {6}))

    def test_new_copy_is_compared_with_the_whole_project(self):
        finding, = self.rules("an enum defined twice").of_file("shop/one.py", {4})
        self.assertIn("Mode (shop/two.py:4)", finding.message)


def main(name):
    """Prints what the search says about the forms whose name holds the text."""
    for form, files in PROJECTS.items():
        if name in form:
            with tempfile.TemporaryDirectory() as folder:
                rules = rules_of(folder, dict(MODELS, **files))
                print(form, "expected", sorted(expected_of(files)))
                for path in files:
                    for item in rules.of_file(path):
                        print("  {}:{} [{}/{}] {} Fix: {}".format(path, item.line, item.code, item.sub_rule, item.message, item.fix))


if __name__ == "__main__":
    if "--forms" in sys.argv:
        main(sys.argv[sys.argv.index("--forms") + 1])
    else:
        unittest.main()
