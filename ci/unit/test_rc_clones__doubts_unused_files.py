"""A part of test_rc_clones__doubts.py: a copy in a file that nobody loads."""
import unittest
from pathlib import Path

from test_rc_clones import SAME_EXPORT, rc_clones
from test_rc_clones__doubts import UnusedCopiesCase


class UnusedFiles(UnusedCopiesCase):
    def test_a_file_that_may_be_loaded(self):
        body = SAME_EXPORT.format("fields")
        for name, files in (("a text names it", {"app/b.py": body, "app/conf.py": "JOBS = ['app.b.export_fields']\n"}),
                            ("a settings file names it", {"app/b.py": body, "run.yaml": "module: app.b\n"}),
                            ("the package loads its modules", {"app/b.py": body, "app/__init__.py": "import pkgutil\n\nMODULES = list(pkgutil.iter_modules(__path__))\n"}),
                            ("a loader in another folder begins its path", {"app/b.py": body, "tools/load.py": "from importlib import import_module\n\n\ndef load(name):\n    return import_module('app.' + name)\n"}),
                            ("a program started by its file name", {"app/b.py": body, "Dockerfile": "WORKDIR /srv/app\nCMD [\"python\", \"b.py\"]\n"}),
                            ("a guide starts it", {"app/b.py": body, "README.md": "python -m app.b\n"}),
                            ("a notebook imports it", {"app/b.py": body, "day.ipynb": "from app import b\n"}),
                            ("a program", {"app/b.py": body + "\n\nif __name__ == '__main__':\n    export_fields(1, 2)\n"}),
                            ("a framework finds it", {"app/tasks.py": body}),
                            ("a library reads the package from the settings", {"app/kinds/__init__.py": "", "app/kinds/b.py": body, "app/settings.py": "SPIDER_MODULES = ['app.kinds']\n"}),
                            ("the settings name the module, a loader the rest", {"app/b.py": body, "app/settings.py": "EXTRA = ['b']\n", "tools/load.py": "from importlib import import_module\n\n\ndef load(app, name):\n    return import_module(f'{app}.{name}')\n"}),
                            ("a class of it is registered", {"app/b.py": "from menus import pool\n\n\n@pool.register\nclass Menu:\n    pass\n\n\n" + body}),
                            ("the cloud calls a function of it", {"app/b.py": body, "template.yaml": "Handler: b.export_fields\n"}),
                            ("a stack in Python names a function of it", {"app/b.py": body, "infra/stack.py": "HANDLER = dict(code='app', handler='b.export_fields')\n"}),
                            ("a list of words starts it", {"app/b.py": body, "compose.yml": "command:\n  - arq\n  - b.export_fields\n"}),
                            ("the settings name the package above", {"app/kinds/__init__.py": "", "app/kinds/shops/__init__.py": "", "app/kinds/shops/b.py": body, "app/settings.py": "SPIDER_MODULES = ['app.kinds']\n"}),
                            ("the settings name a package at the root", {"kinds/__init__.py": "", "kinds/b.py": body, "app/settings.py": "SPIDER_MODULES = ['kinds']\n"}),
                            ("somebody imports it", {"app/b.py": body, "app/more.py": "from . import b\n\nb.export_fields(1, 2)\n"})):
            with self.subTest(name):
                self.assertNotIn("delete the file", " ".join(self.fixes({"app/a.py": body, **files})))
                for path in files:
                    Path(path).unlink()

    def test_the_same_actions_on_two_kinds_of_rows(self):
        def files(second, below=""):
            return {"app/kinds.py": "class Row:\n    user = 3\n\n\nclass Plain:\n    note = 1\n\n\nclass Shop(Row, Plain):\n    a = 1\n\n\nclass Stock{}:\n    b = 2\n".format(below),
                    "app/a.py": "from app.kinds import Shop\n" + SAME_EXPORT.format("fields").replace("(request,", "(request: Shop,"),
                    "app/b.py": "from app.kinds import {}\n".format(second) + SAME_EXPORT.format("awards").replace("(request,", "(request: {},".format(second)),
                    "app/more.py": "from app.b import export_awards\n\nexport_awards(1, 2)\n"}
        for second, below, is_doubted in (("Stock", "", True), ("Shop", "", False), ("Stock", "(Shop)", False), ("Stock", "(Row)", False), ("Stock", "(Plain)", True)):
            with self.subTest(second + below):
                self.fixes(files(second, below))
                found, = [finding for finding in self.find({}) if finding.level > rc_clones.LIKELY]
                self.assertEqual(found.doubt, "one works on a Stock, the other on a Shop" if is_doubted else "")
                self.assertEqual(found.fix.startswith("when one rule is to hold for both"), is_doubted)

    def test_unused_files_that_import_each_other(self):
        names = ["part_{}".format(number) for number in range(12)]
        ring = {"app/{}.py".format(name): "from app import b, {}\n\n\ndef show():\n    return b\n".format(", ".join(other for other in names if other != name)) for name in names}
        body = SAME_EXPORT.format("fields")
        self.assertIn("only files that nothing loads import it", self.only_fix({"app/a.py": body, "app/b.py": body, **ring}))
        self.assertNotIn("delete", self.only_fix({"app/a.py": body, "app/b.py": body, **ring, "app/part_3.py": ring["app/part_3.py"] + "\n\nfor day in range(3):\n    show()\n"}))


if __name__ == "__main__":
    unittest.main()
