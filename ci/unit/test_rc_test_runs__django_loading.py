"""A part of test_rc_test_runs__django.py: Django is loaded in an unusual way before the project makes its test databases."""
import unittest

from rc_test_projects import has_modules, require_pytest
from test_rc_test_runs__django import AT_IMPORT, DjangoCase

setUpModule = require_pytest


class LoadingTest(DjangoCase):
    def test_databases_when_django_is_loaded_in_another_way(self):
        """A hook, a replaced step or a module that was unloaded again: the database is an own one all the same."""
        if not has_modules("django"):
            self.skipTest("no Django")
        moments = {
            "the hook of pytest loads Django": {"conftest.py": AT_IMPORT, "pytest.ini": "[pytest]\naddopts = -p no:django\npython_files = *.py\n"},
            "a hook of the project": {"conftest.py": "import importlib.machinery\nimport sys\n\n\nclass First:\n    def find_spec(self, name, path=None, target=None):\n"
                                      "        return importlib.machinery.PathFinder.find_spec(name, path)\n\n\nsys.meta_path.insert(0, First())\n" + AT_IMPORT},
            "a step replaced while Django is loading": {"conftest.py": "import importlib.machinery\nimport sys\n\n\nclass First:\n    def find_spec(self, name, path=None, target=None):\n"
                                                        "        if name != 'django.db.backends.base.creation':\n            return None\n"
                                                        "        spec = importlib.machinery.PathFinder.find_spec(name, path)\n        load = spec.loader.exec_module\n\n"
                                                        "        def then(module):\n            load(module)\n            real = module.BaseDatabaseCreation.create_test_db\n"
                                                        "            module.BaseDatabaseCreation.create_test_db = lambda self, *a, **k: real(self, *a, **k)\n"
                                                        "        spec.loader.exec_module = then\n        return spec\n\n\nsys.meta_path.insert(0, First())\n" + AT_IMPORT},
            "unloaded": {"conftest.py": "import sys\nfrom unittest import mock\nwith mock.patch.dict(sys.modules, {'ujson': None}):\n"
                         "    import django.db.backends.base.creation\n" + AT_IMPORT}}
        for moment, files in moments.items():
            with self.subTest(moment):
                # a hook of others loads the module of the project too, and a fault only goes in by the usual one: named, not judged
                self.assert_a_file_stays(files, faults=0 if "hook" in moment else 2)


if __name__ == "__main__":
    unittest.main()
