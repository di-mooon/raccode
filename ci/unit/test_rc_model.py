"""Unit tests of src/raccode/model/api.py and model/index.py: names through imports, classes, calls, the cache."""
import gc
import json
import os
import subprocess
import tempfile
import unittest
import weakref
from pathlib import Path
from unittest import mock

from load_modules import load

rc_model = load("src/raccode/model/api.py")
index = load("src/raccode/model/index.py")
growth = load("src/raccode/model/growth.py")
rows = load("src/raccode/model/rows.py")


def project(case, files, **options):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    for name, text in files.items():
        path = Path(folder.name, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    options.setdefault("cache_dir", False)
    return rc_model.ProjectModel(folder.name, **options)


SHOP = {
    "shop/__init__.py": "from .models import Order as Purchase\nfrom .tools import *\n",
    "shop/models.py": "class Base:\n    def save(self):\n        return 1\n\n\nclass Order(Base):\n    size = 3\n\n"
                      "    def save(self):\n        return super().save()\n\n\nAlias = Order\n",
    "shop/tools.py": "__all__ = ['shown']\n\n\ndef shown():\n    return 1\n\n\ndef hidden():\n    return 2\n",
    "shop/views.py": "from __future__ import annotations\nfrom typing import TYPE_CHECKING\nimport shop.models as m\nimport shop\n"
                     "from shop import Purchase, shown, hidden\nfrom .models import Alias\nimport json\n"
                     "if TYPE_CHECKING:\n    from .models import Base\n\n\ndef view(request):\n    from .models import Order\n"
                     "    order = Order()\n    order.save()\n    return json.dumps(m.Order)\n",
}


class AddedFolders(unittest.TestCase):
    """A folder on sys.path by a line of the project: its modules are imported by their short names."""
    PAY = {"lib/core/pay.py": "def pay(order):\n    return order\n", "lib/core/__init__.py": ""}

    def seen(self, script, **files):
        model = project(self, {**self.PAY, "tools/run.py": script + "\n\ndef run():\n    return pay(1)\n", **files})
        found = model.resolve("pay", "tools/run.py")
        return found.file if found is not None else None

    def test_folder_from_the_place_of_the_file(self):
        for line in ("import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib' / 'core'))",
                     "import sys\nfrom pathlib import Path\nROOT = Path(__file__).parent.parent\nsys.path.append(str(ROOT.joinpath('lib', 'core')))",
                     "import os, sys\nHERE = os.path.dirname(os.path.abspath(__file__))\nsys.path.insert(0, os.path.join(HERE, '..', 'lib', 'core'))",
                     "import os, sys\nsys.path.insert(1, os.path.join(os.path.dirname(__file__), os.pardir, 'lib/core'))",
                     "import sys as system\nfrom pathlib import Path\nROOT = Path(__file__).parents[1]\nfor place in (ROOT, ROOT / 'lib/core'):\n    system.path.insert(0, str(place))",
                     "import sys\nsys.path[0:0] = ['lib/core']", "import sys\nsys.path += ['lib/core']", "from sys import path\npath.append('lib/core')",
                     "import site\nsite.addsitedir('lib/core')"):
            with self.subTest(line):
                self.assertEqual(self.seen(line + "\nfrom pay import pay"), "lib/core/pay.py")

    def test_folder_of_another_file_or_of_the_settings(self):
        self.assertEqual(self.seen("from pay import pay", **{"conftest.py": "import sys\nsys.path.insert(0, 'lib/core')\n"}), "lib/core/pay.py")
        self.assertEqual(self.seen("from pay import pay", **{"pyproject.toml": "[tool.pytest.ini_options]\npythonpath = [\n  'lib/core',\n]\n"}), "lib/core/pay.py")
        self.assertEqual(self.seen("from pay import pay", **{"tox.ini": "[testenv]\nsetenv =\n    PYTHONPATH = {toxinidir}/lib/core\n"}), "lib/core/pay.py")

    def test_nobody_adds_the_folder(self):
        for line in ("", "import sys\nsys.path.insert(0, 'other')\n", "import sys\nsys.path.insert(0, sys.argv[1])\n", "import sys\nsys.path.insert(0, '/lib/core')\n"):
            with self.subTest(line):
                self.assertIsNone(self.seen(line + "from pay import pay"))

    def test_two_modules_of_the_name_and_a_library(self):
        two = "import sys\nsys.path += ['lib/core', 'lib/old']\nfrom pay import pay"
        self.assertIsNone(self.seen(two, **{"lib/old/pay.py": "def pay(order):\n    return 0\n", "lib/old/__init__.py": ""}))
        model = project(self, {"lib/core/redis.py": "def get():\n    return 1\n", "lib/core/__init__.py": "", "run.py": "import sys\nsys.path.append('lib/core')\nfrom redis import get\n"})
        self.assertIsNone(model.resolve("get", "run.py").file)

    def test_conf_of_sphinx_adds_from_its_own_folder(self):
        core = {"lib/core/run.py": "from pay import pay\n", **self.PAY}
        line = "import os, sys\nsys.path.insert(0, os.path.abspath('{}'))\nextensions = ['sphinx.ext.autodoc']\n"
        for place, found in (("lib/core/", None), ("../lib/core", "lib/core/pay.py"), ("../lib", None)):
            with self.subTest(place):
                self.assertEqual(getattr(project(self, {**core, "docs/conf.py": line.format(place)}).resolve("pay", "lib/core/run.py"), "file", None), found)
        near = {"plugins/dns/client.py": "import dns.resolver\nimport dns.name\n", "docs/conf.py": line.format("../plugins")}
        self.assertIsNone(project(self, near).resolve("dns", "plugins/dns/client.py").file)
        plain = {"lib/pay.py": self.PAY["lib/core/pay.py"], "tools/run.py": "from pay import pay\n", "docs/conf.py": line.format("../lib")}
        self.assertEqual(project(self, plain).resolve("pay", "tools/run.py").file, "lib/pay.py")
        own = {"lib/__init__.py": "", "lib/pay.py": self.PAY["lib/core/pay.py"], "app/__init__.py": "", "app/conf.py": "import sys\nsys.path.append('lib')\nfrom pay import pay\n"}
        self.assertEqual(project(self, own).resolve("pay", "app/conf.py").file, "lib/pay.py")   # a file with settings of its own, not of Sphinx


class OwnRoots(unittest.TestCase):
    """from engine import X inside shop/engine/: absolute, so it is the library engine unless the folder shop/ is on sys.path."""
    SHOP = {"shop/__init__.py": "", "shop/engine/__init__.py": "from .core import Step\n", "shop/engine/core.py": "from engine import Step as _Step\n\n\nclass Step(_Step):\n    pass\n",
            "shop/run.py": "from shop.engine.core import Step\nfrom engine.parts import Wheel\nfrom engine.tools import Saw\n"}

    def base(self, **files):
        model = project(self, {**self.SHOP, **files})
        return model, model.resolve("_Step", "shop/engine/core.py")

    def test_library_with_the_name_of_an_own_folder(self):
        for name, files in {"nothing added": {}, "docs": {"docs/conf.py": "import sys\nsys.path.insert(0, 'shop')\nsys.path.insert(0, '../shop')\n"},
                            "a script": {"tools/make.py": "import sys\nsys.path.insert(0, 'shop')\n"}, "src": None}.items():
            with self.subTest(name):
                if files is None:
                    model = project(self, {"src/" + path: text for path, text in self.SHOP.items()})
                    found = model.resolve("_Step", "src/shop/engine/core.py")
                else:
                    model, found = self.base(**files)
                self.assertEqual((found.name, found.file), ("engine.Step", None))
                self.assertTrue(model.lookup("shop.engine.core.Step") and model.class_of_definition(model.lookup("shop.engine.core.Step")).unknown_base)

    def test_script_imports_its_neighbour(self):
        for start in ("", "import json\n"):
            model = project(self, {"tools/helper.py": "def cut():\n    return 1\n", "tools/run.py": start + "from helper import cut\n\nif __name__ == '__main__':\n    cut()\n"})
            self.assertEqual(model.resolve("cut", "tools/run.py").file, "tools/helper.py")
        for line in ("sys.path.insert(0, os.path.dirname(__file__))", "sys.path.append('app')"):
            model = project(self, {"app/__init__.py": "", "app/helper.py": "def cut():\n    return 1\n", "app/run.py": "import os, sys\n" + line + "\nfrom helper import cut\n"})
            self.assertEqual(model.resolve("cut", "app/run.py").file, "app/helper.py")

    def test_own_folder_has_none_of_the_names_asked_for(self):
        files = {"app/__init__.py": "", "app/infra/__init__.py": "", "app/infra/mailer/__init__.py": "", "app/infra/mailer/client.py": "from mailer import Client, connect\n",
                 "app/infra/box/__init__.py": "", "app/infra/box/a.py": "X = 1\n", "app/infra/run.py": "from box.a import X\nfrom mailer.client import connect\n"}
        self.assertEqual(project(self, files).resolve("connect", "app/infra/mailer/client.py").name, "mailer.connect")
        files["app/infra/mailer/__init__.py"] = "class Client:\n    pass\n\n\ndef connect():\n    return Client()\n"
        self.assertEqual(project(self, files).resolve("connect", "app/infra/mailer/client.py").file, "app/infra/mailer/__init__.py")

    def test_names_of_the_own_module_are_not_known(self):
        for text in ("print 1\n", "from .client import *\n", "def __getattr__(name):\n    return name\n", "fill(globals())\n"):
            with self.subTest(text):
                model = project(self, {"app/__init__.py": "", "app/mailer.py": text, "app/client.py": "", "app/box/__init__.py": "", "app/box/a.py": "X = 1\n",
                                       "app/run.py": "from box.a import X\nfrom mailer import connect\n"})
                self.assertEqual(model.modules.find("mailer", "app/run.py")[0], "app/mailer.py")

    def test_folders_of_tests_named_as_the_code(self):
        files = {"server/shop/__init__.py": "", "server/shop/orders.py": "def pay():\n    return 1\n", "tests/__init__.py": "", "tests/shop/__init__.py": "", "tests/shop/orders/__init__.py": "",
                 "tests/shop/orders/test_pay.py": "from shop.orders import pay\n"}
        self.assertEqual(project(self, files).resolve("pay", "tests/shop/orders/test_pay.py").file, "server/shop/orders.py")
        del files["server/shop/orders.py"]   # nobody has the name: the import stays one of the project, and the missing name can be told
        self.assertEqual(project(self, files).modules.find("shop.orders", "tests/shop/orders/test_pay.py")[0], "tests/shop/orders/__init__.py")

    def test_services_with_modules_of_one_name(self):
        """No service takes a module of its neighbour, whatever names the others ask for: a name that is missing is missing."""
        files = {"mail/app/__init__.py": "", "mail/app/models.py": "class Mail:\n    pass\n", "mail/app/run.py": "from app.models import Mail, Gone\n"}
        for name in ("auth", "news", "shop"):
            files.update({name + "/app/__init__.py": "", name + "/app/models.py": "class User:\n    pass\n\n\nclass Gone:\n    pass\n",
                          name + "/app/run.py": "from app.models import User, Gone\n"})
        model = project(self, files)
        for name in ("mail", "auth", "news", "shop"):
            self.assertEqual(model.modules.find("app.models", name + "/app/run.py")[0], name + "/app/models.py")
        files.update({"mail/app/models/__init__.py": "", "mail/app/models/mail.py": files.pop("mail/app/models.py"), "mail/app/run.py": "from app.models import Gone\n"})
        self.assertEqual(project(self, files).modules.find("app.models", "mail/app/run.py")[0], "mail/app/models/__init__.py")

    def test_class_that_would_be_its_own_base(self):
        """a.py takes B from b.py and b.py takes A from a.py: none of them is seen whole."""
        model = project(self, {"p/__init__.py": "", "p/a.py": "from p.b import B\n\n\nclass A(B):\n    pass\n", "p/b.py": "from p.a import A\n\n\nclass B(A):\n    pass\n",
                               "p/c.py": "from p.c import C as D\n\n\nclass C(D):\n    pass\n\n\nclass E(C):\n    pass\n"})
        for name in ("p.a.A", "p.b.B", "p.c.C", "p.c.E"):
            with self.subTest(name):
                self.assertTrue(model.class_of_definition(model.lookup(name)).unknown_base)
        files = {"q/__init__.py": "", **{"q/{}.py".format(one): "from q.{0} import {1}\n\n\nclass {2}({1}):\n    pass\n".format(two, two.upper(), one.upper()) for one, two in ("ab", "bc", "ca")}}
        for order in ("abc", "bca", "cab", "cba"):   # whichever is asked for first
            model = project(self, files)
            self.assertEqual([model.class_of_definition(model.lookup("q.{}.{}".format(name, name.upper()))).bases for name in order], [[None]] * 3)

    def test_base_inside_a_class_that_stands_on_this_one(self):
        files = {"p/__init__.py": "", "p/a.py": "from p.b import B\n\n\nclass A(B.Inner):\n    pass\n", "p/b.py": "from p.a import A\n\n\nclass B(A):\n    class Inner:\n        pass\n"}
        for order in ("ab", "ba"):
            model = project(self, files)
            found = {name: [base.name for base in model.class_of_definition(model.lookup("p.{}.{}".format(name, name.upper()))).bases] for name in order}
            self.assertEqual(found, {"a": ["p.b.B.Inner"], "b": ["p.a.A"]})

    def test_long_line_of_classes(self):
        model = project(self, {"line.py": "class C0:\n    pass\n\n\n" + "".join("class C{}(C{}):\n    pass\n\n\n".format(number, number - 1) for number in range(1, 350))})
        self.assertEqual(len(model.class_of_definition(model.lookup("line.C349")).mro), 350)


class Names(unittest.TestCase):
    def setUp(self):
        self.model = project(self, SHOP)

    def name(self, text, file="shop/views.py", **extra):
        found = self.model.resolve(text, file, **extra)
        return found.name if found is not None else None

    def test_reexport_alias_and_star(self):
        self.assertEqual(self.name("Purchase"), "shop.models.Order")
        self.assertEqual(self.name("Alias"), "shop.models.Order")
        self.assertEqual(self.name("m.Order"), "shop.models.Order")
        self.assertEqual(self.name("shown"), "shop.tools.shown")
        self.assertEqual(self.name("shop.models.Order.save"), "shop.models.Order.save")

    def test_name_left_out_of_all_is_not_exported(self):
        self.assertIsNone(self.name("hidden"))

    def test_type_checking_block(self):
        self.assertEqual(self.name("Base"), "shop.models.Base")

    def test_external_and_builtin(self):
        found = self.model.resolve("json.dumps", "shop/views.py")
        self.assertEqual((found.name, found.external, found.kind, found.file), ("json.dumps", "json", "function", None))
        self.assertEqual(self.name("ValueError"), "builtins.ValueError")

    def test_local_import_is_seen_in_its_function_only(self):
        self.assertIsNone(self.name("Order"))
        view = self.model.function_info("shop.views.view")
        self.assertEqual(self.name("Order", function=view), "shop.models.Order")
        self.assertIsNone(self.name("order", function=view))   # a local variable is not a definition

    def test_lookup(self):
        found = self.model.lookup("shop.models.Order")
        self.assertEqual((found.kind, found.file, found.line), ("class", "shop/models.py", 6))
        self.assertIsNone(self.model.lookup("shop.models.Missing"))


class Modules(unittest.TestCase):
    def test_source_folder_is_read_from_the_imports(self):
        model = project(self, {"server/app/__init__.py": "", "server/app/core.py": "X = 1\n", "server/app/util/__init__.py": "",
                               "server/app/util/text.py": "def f():\n    pass\n",
                               "server/app/main.py": "from app.util.text import f\nfrom app.core import X\nimport core\n"})
        self.assertEqual(model.module_of("server/app/util/text.py"), "app.util.text")
        self.assertEqual(model.resolve("f", "server/app/main.py").file, "server/app/util/text.py")

    def test_file_named_as_a_library_does_not_hide_it(self):
        model = project(self, {"proj/__init__.py": "", "proj/celery.py": "from celery import Celery\napp = Celery()\n",
                               "proj/core/logging.py": "import logging\nlog = logging.getLogger()\n",
                               "proj/core/a.py": "import logging\nimport redis\n", "proj/core/redis.py": "import redis\nY = redis.Redis()\n",
                               "proj/b.py": "from proj.core.a import redis\n"})
        self.assertEqual(model.resolve("Celery", "proj/celery.py").external, "celery")
        self.assertEqual(model.resolve("logging", "proj/core/logging.py").external, "logging")
        self.assertEqual(model.resolve("redis", "proj/core/a.py").external, "redis")

    def test_two_services_with_one_module_name(self):
        model = project(self, {"a/app/x.py": "A = 1\n", "a/app/main.py": "from app.x import A\n",
                               "b/app/x.py": "B = 1\n", "b/app/main.py": "from app.x import B\n"})
        self.assertEqual(model.resolve("A", "a/app/main.py").file, "a/app/x.py")
        self.assertEqual(model.resolve("B", "b/app/main.py").file, "b/app/x.py")

    def test_branches_of_an_if_are_ambiguous(self):
        model = project(self, {"p/__init__.py": "", "p/a.py": "def f():\n    return 1\n", "p/b.py": "def f():\n    return 'x'\n",
                               "p/c.py": "import os\nif os.name == 'nt':\n    from p.a import f\nelse:\n    from p.b import f\nx = f()\n"})
        self.assertTrue(model.resolve("f", "p/c.py").ambiguous)
        self.assertIsNone(model.type_of(model.tree("p/c.py").body[-1].value, "p/c.py"))

    def test_broken_file_and_import_cycle(self):
        model = project(self, {"p/__init__.py": "", "p/bad.py": "print 'x'\n", "p/a.py": "from p.b import X\n", "p/b.py": "from p.a import X\n"})
        self.assertIsNone(model.tree("p/bad.py"))
        self.assertIsNone(model.resolve("X", "p/a.py"))


class Classes(unittest.TestCase):
    def test_mro_members_and_overrides(self):
        model = project(self, SHOP)
        order = model.class_info("shop.models.Order")
        self.assertEqual([item.name for item in order.mro], ["shop.models.Order", "shop.models.Base"])
        self.assertFalse(order.unknown_base)
        self.assertEqual(set(order.attributes), {"size"})
        save = order.methods["save"]
        self.assertEqual([item.cls.short_name for item in model.overrides(save)], ["Base"])
        self.assertEqual([item.name for item in model.subclasses("shop.models.Base")], ["shop.models.Order"])
        self.assertTrue(model.is_subclass(order, "shop.models.Base"))

    def test_diamond(self):
        model = project(self, {"d.py": "class A: pass\nclass B(A): pass\nclass C(A): pass\nclass D(B, C): pass\n"})
        self.assertEqual([item.short_name for item in model.class_info("d.D").mro], ["D", "B", "C", "A"])

    def test_unknown_base_leaves_the_answer_open(self):
        model = project(self, {"d.py": "from somewhere import Thing\nclass A(Thing): pass\nclass B(dict): pass\n"})
        info = model.class_info("d.A")
        self.assertTrue(info.unknown_base)
        self.assertFalse(model.is_subclass(info, "builtins.dict"))
        self.assertTrue(model.may_be_subclass(info, "builtins.dict"))
        self.assertFalse(model.class_info("d.B").unknown_base)

    def test_property_with_setter_keeps_the_getter(self):
        model = project(self, {"d.py": "class A:\n    @property\n    def x(self) -> int:\n        return 1\n\n"
                                       "    @x.setter\n    def x(self, value):\n        pass\n"})
        method = model.class_info("d.A").methods["x"]
        self.assertTrue(method.is_property)
        self.assertEqual(method.line, 3)


class Calls(unittest.TestCase):
    def test_callers_and_super(self):
        model = project(self, SHOP)
        base_save = model.function_info("shop.models.Base.save")
        order_save = model.function_info("shop.models.Order.save")
        self.assertEqual([(site.file, site.line) for site in model.callers(base_save)], [("shop/models.py", 10)])
        with mock.patch.object(model.types, "resolve_call", side_effect=AssertionError("each call site is resolved once")):
            self.assertEqual([(site.file, site.line) for site in model.callers(order_save)], [("shop/views.py", 15)])
            self.assertEqual([(site.file, site.line) for site in model.callers(base_save)], [("shop/models.py", 10)])

    def test_call_on_a_base_runs_the_overrides_too(self):
        model = project(self, {"d.py": "class A:\n    def go(self):\n        pass\n\n\nclass B(A):\n    def go(self):\n        pass\n\n\n"
                                       "def run(a: A):\n    a.go()\n"})
        call = model.function_info("d.run").node.body[0].value
        self.assertEqual({item.qualname for item in model.resolve_call(call, "d.py")}, {"A.go", "B.go"})

    def test_unknown_receiver_is_a_possible_caller_only(self):
        model = project(self, {"d.py": "class A:\n    def go(self):\n        pass\n\n\ndef run(a):\n    a.go()\n"})
        go = model.function_info("d.A.go")
        self.assertEqual(model.callers(go), [])
        self.assertEqual([site.line for site in model.possible_callers(go)], [7])


    def test_calls_by_name_in_every_notation(self):
        lines = ("save(1)", "a.save (1)", "(a.save)(1)", "a.save \\\n    (1)", "(a.save  # why\n (1))", "kept(1)")
        model = project(self, {"m%d.py" % number: "from b import save as kept\n" + line + "\n" for number, line in enumerate(lines)} | {
            "no.py": "def save(a):\n    return a.save\n\n\nclass Save:\n    save = 1\n"})
        for file in [file for file in model.files if model.project.summary(file)]:
            model.forget(file)
        self.assertEqual(len(model.calls_named("save")), len(lines))
        self.assertNotIn("no.py", model.project.loaded)   # nothing to read there


class Cache(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.cache = Path(folder.name, "project"), Path(folder.name, "cache")
        self.root.mkdir()
        Path(self.root, "a.py").write_text("class A: pass\n", encoding="utf-8")

    def model(self, **options):
        return rc_model.ProjectModel(self.root, cache_dir=self.cache, **options)

    def parsed(self, model):
        model.project.summaries
        return sorted(model.project._trees)

    def test_unchanged_file_is_not_parsed_again(self):
        self.assertEqual(self.parsed(self.model()), ["a.py"])
        self.assertEqual(self.parsed(self.model()), [])

    def test_new_time_with_the_same_text(self):
        self.parsed(self.model())
        os.utime(self.root / "a.py", (1, 1))
        self.assertEqual(self.parsed(self.model()), [])

    def test_changed_and_deleted_files(self):
        self.parsed(self.model())
        Path(self.root, "a.py").write_text("class Other: pass\n", encoding="utf-8")
        self.assertIsNotNone(self.model().class_info("a.Other"))
        os.remove(self.root / "a.py")
        self.assertEqual(self.model().classes, [])

    def test_broken_cache_is_made_again(self):
        self.parsed(self.model())
        for path in self.cache.iterdir():
            path.write_text("{", encoding="utf-8")
        self.assertIsNotNone(self.model().class_info("a.A"))
        self.assertEqual([json.loads(path.read_text(encoding="utf-8"))["files"]["a.py"][1] != "" for path in self.cache.iterdir()], [True])

    def test_cache_of_a_repository_is_in_its_git_folder(self):
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        rc_model.ProjectModel(self.root).project.summaries
        self.assertTrue(list(Path(self.root, ".git", "rc-model").glob("summaries-*.json")))
        status = subprocess.run(["git", "status", "--short"], cwd=self.root, capture_output=True, text=True, check=True).stdout
        self.assertEqual(status, "?? a.py\n")

    def test_shared_trees(self):
        trees = {}

        def parse(path):
            trees[path] = rc_model.ast.parse("class Shared: pass\n")
            return trees[path]

        model = rc_model.ProjectModel(self.root, files=["a.py"], parse=parse, cache_dir=False)
        self.assertIsNotNone(model.class_info("a.Shared"))
        self.assertIs(model.tree("a.py"), trees["a.py"])


class Memory(unittest.TestCase):
    """The trees of a big project do not fit: a tree that was let go must really be gone, and no answer may hang on it."""
    ROWS = {
        "app/__init__.py": "",
        "app/settings.py": "INSTALLED_APPS = ['app']\nROOT_URLCONF = 'app.urls'\nMIDDLEWARE = []\nDATABASES = {}\n",
        "app/models.py": "from django.db import models\n\n\nclass Order(models.Model):\n    note = models.TextField()\n    size = models.IntegerField()\n\n"
                         "    def close(self):\n        self.size = 1\n        self.save()\n",
        "app/views.py": "from app.models import Order\n\n\ndef add(request):\n    order = Order(note=request.POST['note'], size=2)\n    order.save()\n    order.close()\n"
                        "    other = Order.objects.get(pk=1)\n    other.note = request.POST['other']\n    other.save()\n    return [order.size for order in Order.objects.all()[:5]]\n",
        "app/urls.py": "from django.urls import path\nfrom app import views\n\nurlpatterns = [path('add/', views.add)]\n",
    }

    def answers(self, model, after):
        """The answers to one list of questions; after(): runs between two of them. The nodes are held while their trees go."""
        found = []
        asked = [(node, file) for file in sorted(self.ROWS) for node in rc_model.ast.walk(model.tree(file)) if hasattr(node, "lineno")]
        for node, file in asked:
            for ask in (model.type_of, model.resolve, model.enclosing_function, rows.row_bound if isinstance(node, rc_model.ast.expr) else None):
                if ask is not None:
                    answer = ask(model, node, file) if ask is rows.row_bound else ask(node, file)
                    found.append(getattr(answer, "limit", getattr(answer, "name", answer)))
                    after()
        found.append([(place.how, place.file, place.line) for place in growth.table_growth(model, "app.models.Order").places])
        after()
        found += [[(site.file, site.line, rc_model.ast.unparse(site.node)) for site in model.calls_named("save")],
                  [(file, rc_model.ast.unparse(statement)) for _receiver, _value, statement, file in model.stores_of("note")]]
        return found

    def test_same_answers_when_every_tree_goes_after_a_question(self):
        kept = self.answers(project(self, self.ROWS), lambda: None)
        self.assertIn([("constructor", "app/views.py", 5)], kept)
        with mock.patch.multiple(index, KEPT_TEXT=0, VISITED_TEXT=0):
            model = project(self, self.ROWS)
            self.assertEqual(self.answers(model, lambda: [model.forget(file) for file in list(model.project.loaded)]), kept)

    def test_forgotten_tree_is_gone(self):
        model = project(self, self.ROWS)
        self.answers(model, lambda: None)
        info, function = model.class_info("app.models.Order"), model.function_info("app.views.add")
        self.assertIn("close", info.methods)
        trees = [weakref.ref(model.tree(file)) for file in self.ROWS]
        gc.disable()   # gone at once, not when Python looks for circles
        self.addCleanup(gc.enable)
        for file in self.ROWS:
            model.forget(file)
        self.assertEqual([tree() for tree in trees], [None] * len(trees))
        self.assertEqual((len(function.node.body), sorted(info.methods), info.node.name), (7, ["close"], "Order"))   # read again

    def test_node_of_a_forgotten_tree(self):
        model = project(self, {"a.py": "x = f'{a}{a}' + str(b)\n"})
        old = model.tree("a.py").body[0].value
        model.forget("a.py")
        self.assertIs(model.current(old, "a.py"), model.tree("a.py").body[0].value)
        self.assertIsNot(model.current(old, "a.py"), old)
        self.assertEqual(model.type_of(old, "a.py").name, "builtins.str")

    def test_index_and_searches_leave_no_trees(self):
        with mock.patch.multiple(index, KEPT_TEXT=0, VISITED_TEXT=0):
            model = project(self, self.ROWS)
            self.assertEqual(len(model.project.summaries), len(self.ROWS))
            self.assertEqual(len(model.calls_named("save")), 3)
            self.assertEqual(list(model.project.loaded), [])
            model.tree("app/models.py")
            model.calls_named("get")
            self.assertEqual(list(model.project.loaded), ["app/models.py"])   # somebody needs it
        model = project(self, self.ROWS)
        self.assertEqual(sorted(model.project.loaded), [])
        model.project.summaries
        self.assertEqual(sorted(model.project.loaded), sorted(self.ROWS))   # a small project keeps them: nothing is parsed twice

    def test_relax_keeps_what_was_asked_for_last(self):
        model = project(self, {name + ".py": "x = 1\n" * 2000 for name in "abcd"})
        for name in "abcd":
            model.tree(name + ".py")
        model.relax(100)
        self.assertEqual(len(model.project.loaded), 4)   # they fit
        model.tree("c.py")
        model.relax(2)
        self.assertEqual(list(model.project.loaded), ["c.py"])
        model.relax(0, keep=("c.py",))
        self.assertEqual(list(model.project.loaded), ["c.py"])


class FilesWithAWord(unittest.TestCase):
    """A word is searched for alone or in the table of all words: the files are the same."""
    TEXTS = {"a.py": "order = 1\n", "b.py": "preorder = order_id = 1\n", "c.py": "x.order\n", "d.py": "заказorder = 1; order", "e.py": "", "f.py": "orders = border\n"}

    def test_both_ways(self):
        for limit in (0, 10):
            with self.subTest(limit), mock.patch.object(index, "WORDS_ONE_BY_ONE", limit):
                model = project(self, self.TEXTS)
                self.assertEqual({word: list(model.files_with(word)) for word in ("order", "orders", "заказorder", "absent", "x.order", "")},
                                 {"order": ["a.py", "c.py", "d.py"], "orders": ["f.py"], "заказorder": ["d.py"], "absent": [], "x.order": [], "": []})

    def test_table_after_many_words(self):
        with mock.patch.object(index, "WORDS_ONE_BY_ONE", 1):
            model = project(self, self.TEXTS)
            self.assertEqual([list(model.files_with(word)) for word in ("order", "orders", "order")], [["a.py", "c.py", "d.py"], ["f.py"], ["a.py", "c.py", "d.py"]])


if __name__ == "__main__":
    unittest.main()
