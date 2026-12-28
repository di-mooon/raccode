"""A part of test_rc_test_runs__django.py: the project makes its test databases itself."""
import unittest

from rc_test_projects import has_modules, require_pytest
from test_rc_test_runs__django import AT_IMPORT, START, DjangoCase

setUpModule = require_pytest


class ConftestTest(DjangoCase):
    def test_databases_a_conftest_makes_itself(self):
        """conftest.py starts Django, without pytest-django and manage.py: there too the database is an own one, and the file named in TEST NAME is whole."""
        if not has_modules("django"):
            self.skipTest("no Django")
        moments = {
            "sessionstart": {"conftest.py": START + "made = []\n\n\ndef pytest_sessionstart():\n    made.append(runner.setup_databases())\n\n\n"
                             "def pytest_sessionfinish():\n    runner.teardown_databases(made[0])\n"},
            "import": {"conftest.py": AT_IMPORT},
            "plugin": {"early.py": AT_IMPORT, "pytest.ini": "[pytest]\naddopts = -p no:django -p early\n"},
            "only the step of the server": {"conftest.py": START + "from django.db import connection\ntry:\n    connection.creation._create_test_db(0, True)\n"
                                            "except Exception:\n    pass\nmade = runner.setup_databases()\n\n\ndef pytest_unconfigure():\n    runner.teardown_databases(made)\n"}}
        for moment, files in moments.items():
            with self.subTest(moment):
                self.assert_a_file_stays(files)


if __name__ == "__main__":
    unittest.main()
