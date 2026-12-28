"""Small projects for the tests of `raccode tests` and the Python that has pytest, pytest-cov, pytest-django and Django (ci/unit_tests.py takes .venv-tests)."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

PYTHON = os.environ.get("RACCODE_TEST_PYTHON") or sys.executable
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", "-c", "core.hooksPath="]

BASE = {"shop/__init__.py": "", "shop/price.py": "def total(items):\n    return sum(items)\n",
        "tests/test_price.py": "from shop.price import total\n\n\ndef test_total():\n    assert total([1, 2]) == 3\n"}
PRICE = BASE["shop/price.py"] + '''

def discount(amount, percent):
    if percent > 50:
        raise ValueError("too much")
    if amount >= 100:
        return amount - amount * percent // 100
    return amount


def label(amount):
    return "ё" + str(amount)


def unused(amount):
    return amount + 1
'''
TESTS = BASE["tests/test_price.py"].replace("import total", "import discount, label, total\nimport pytest") + '''

def test_big():
    assert discount(200, 10) == 180


def test_small():
    assert discount(50, 10) == 50


def test_label():
    label(5)


@pytest.mark.parametrize("amount, expected", [(300, 270), (500, 450), (0, 0)])
def test_rows(amount, expected):
    assert discount(amount, 10) == expected
'''


def has_modules(*names):
    code = "import importlib.util, sys; sys.exit(not all(importlib.util.find_spec(name) for name in sys.argv[1:]))"
    return subprocess.run([PYTHON, "-c", code, *names], check=False).returncode == 0


def require_pytest():
    """Without pytest these tests check nothing: they fail and are not skipped in silence."""
    if not has_modules("pytest", "pytest_cov"):
        raise AssertionError("no pytest and pytest-cov in {}. Install: python -m venv .venv-tests, then .venv-tests/bin/python -m pip install -r ci/requirements-ci.txt, or RACCODE_TEST_PYTHON=<a python that has them>".format(PYTHON))


def write(folder, files):
    for name, text in files.items():
        path = Path(folder, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


@contextlib.contextmanager
def project(before, now, name="проект с пробелом"):
    """A repository: before is the base of the branch (main), now the files of the branch, not committed. The current folder is its root."""
    old = os.getcwd()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as place:
        folder = Path(place, name)
        folder.mkdir()
        write(folder, before)
        subprocess.run([*GIT, "init", "-q", "-b", "main"], cwd=folder, check=True)
        subprocess.run([*GIT, "add", "-A"], cwd=folder, check=True)
        subprocess.run([*GIT, "commit", "-q", "--allow-empty", "-m", "base"], cwd=folder, check=True)
        write(folder, now)
        os.chdir(folder)
        try:
            yield folder
        finally:
            os.chdir(old)


ROWS_ON = {"pyproject.toml": "[tool.raccode]\nenable = ['SAME_PATH_ROWS']\n"}   # the comparison of parametrize rows is off by default


def run_tests_command(*arguments, python=PYTHON, **settings):
    """(exit code, the --json answer) of the command `raccode tests` in the current folder."""
    from raccode.test_runs import command, project as checked
    output = io.StringIO()
    environment = {"REVIEW_TESTS_WORKERS": "2", **{name: str(value) for name, value in settings.items()}}
    with mock.patch.object(checked, "project_python", lambda: python), mock.patch.dict(os.environ, environment), contextlib.redirect_stdout(output):
        code = command.main([*arguments, "--json"])
    return code, json.loads(output.getvalue())


def found(answer, code):
    return [(finding["file"], finding["line"], finding["message"]) for finding in answer["findings"] if finding["code"] == code]
