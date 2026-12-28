"""Forms of the TEST_SKIPPED sub-rules (data for ci/unit/test_review_checks__forms.py): the line marked # <- (// <- in
JavaScript) is reported with that sub-rule (FLAGGED) or not reported (NOT_FLAGGED). The forms run as a whole-project
review (--base of the empty tree), where every test is new; existing-test-skipped forms give files= with the base."""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path files")
Form.__new__.__defaults__ = ("tests/test_orders.py", None)

FORMS = [
    # new-test-skipped: a whole-project review sees every test as new
    Form("TEST_SKIPPED/skipped-for-good", "naming: @pytest.mark.skip with a failure reason", FLAGGED, '''
import pytest


@pytest.mark.skip(reason="fix later")  # <-
def test_create_order():
    assert 1
'''),
    Form("TEST_SKIPPED/skipped-for-good", "naming: unittest @skip imported by name", FLAGGED, '''
from unittest import TestCase, skip


class OrderTests(TestCase):
    @skip("Functionality is broken!")  # <-
    def test_total(self):
        self.assertEqual(1, 1)
'''),
    Form("TEST_SKIPPED/new-test-skipped", "arguments: skipif with the constant text 'True'", FLAGGED, '''
import pytest


@pytest.mark.skipif("True")  # <-
def test_total():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "arguments: bare xfail without a reason", FLAGGED, '''
import pytest


@pytest.mark.xfail  # <-
def test_total():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "strings: a reason that says a version range ('noble and later') is not a failure", NOT_FLAGGED, '''
import pytest

from tests.releases import CURRENT_RELEASE, NOBLE


@pytest.mark.skipif(CURRENT_RELEASE >= NOBLE, reason="noble and later use dhcpcd")  # <-
def test_old_release_uses_dhclient():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "strings: a reason with a ticket is a tracked gap", NOT_FLAGGED, '''
import pytest


@pytest.mark.skip(reason="HTX-868")  # <-
def test_total():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: skip of an optional dependency in a module-level except ImportError", NOT_FLAGGED, '''
import pytest

pytestmark = []
try:
    from httmock import with_httmock
except ImportError:
    pytestmark.append(pytest.mark.skip("Could not load httmock module required for testing"))  # <-


def test_runner():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "receiver: raise pytest.skip(msg) in a helper the tests call by the libvirt version", NOT_FLAGGED, '''
import pytest


class Command:
    def _check(self, conn, check):
        skip = not conn.support.check_version(check)
        if skip:
            raise pytest.skip("Skipping check due to version < %s" % check)  # <-

    def test_run(self, conn):
        self._check(conn, "1.0")
        assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "py2: skipif sys.platform != 'linux2' in a Python 2 project", NOT_FLAGGED, '''
import pytest


@pytest.mark.skipif("sys.platform != 'linux2'")  # <-
def test_permissions():
    assert 1
''', "tests/test_orders.py", {"setup.py": 'setup(classifiers=["Programming Language :: Python :: 2.7"])\n'}),
    Form("TEST_SKIPPED/new-test-skipped", "py2: skipif sys.platform != 'linux2' in a Python 3 project never runs", FLAGGED, '''
import pytest


@pytest.mark.skipif("sys.platform != 'linux2'")  # <-
def test_permissions():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "py2: a file Python 3 cannot parse, skipif by 'linux2' read from the line", NOT_FLAGGED, '''
import pytest


@pytest.mark.skipif("sys.platform != 'linux2'")  # <-
def test_permissions():
    print "linux only"
'''),
    Form("TEST_SKIPPED/new-test-skipped", "js: it.skip of a test", FLAGGED, '''
import { it, expect } from "vitest";

it.skip("adds elements", () => {  // <-
  expect(1).toBe(1);
});
''', "src/frame.test.ts"),
    Form("TEST_SKIPPED/new-test-skipped", "js: describe.skip of a group", FLAGGED, '''
describe.skip("when frame is in a layer below", () => {  // <-
  it("adds", () => {
    expect(1).toBe(1);
  });
});
''', "src/frame.test.ts"),
    Form("TEST_SKIPPED/new-test-skipped", "js: xit of Jasmine/Jest, a global", FLAGGED, '''
xit("adds elements", () => {  // <-
  expect(1).toBe(1);
});
''', "src/frame.test.js"),
    Form("TEST_SKIPPED/new-test-skipped", "js: xit is a function the file defines itself", NOT_FLAGGED, '''
import { test, expect } from "vitest";

const xit = (value) => value * 2;

test("doubles", () => {
  expect(xit(2)).toBe(4);  // <-
});
''', "src/double.test.ts"),
    Form("TEST_SKIPPED/new-test-skipped", "js: test.skip by the platform", NOT_FLAGGED, '''
import { test } from "@playwright/test";

test.skip(process.platform === "win32", "no symlinks on Windows");  // <-
''', "e2e/files.spec.ts"),
    Form("TEST_SKIPPED/skipped-for-good", "async: an async test skipped", FLAGGED, '''
import pytest


@pytest.mark.skip(reason="flaky")  # <-
async def test_fetch():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "naming: a skip whose reason is neither a machine nor a failure", FLAGGED, '''
import pytest


@pytest.mark.skip(reason="not ready")  # <-
def test_create_order():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "async: an async test, the reason names no failure", FLAGGED, '''
import pytest


@pytest.mark.skip(reason="not ready")  # <-
async def test_fetch():
    assert 1
'''),
    # existing-test-skipped: the test is in the base; the review of the branch sees only the skip line as new
    Form("TEST_SKIPPED/existing-test-skipped", "naming: the forms runner gives the base version in files=; a whole-project review has none", FLAGGED, '''
import pytest


@pytest.mark.skip(reason="not ready")  # <-
def test_create_order():
    assert 1
''', "tests/test_orders.py", {"BASE:tests/test_orders.py": "def test_create_order():\n    assert 1\n"}),
    Form("TEST_SKIPPED/existing-test-skipped", "naming: the same skip with a platform condition", NOT_FLAGGED, '''
import sys

import pytest


@pytest.mark.skipif(sys.platform == "win32", reason="no fork")  # <-
def test_create_order():
    assert 1
''', "tests/test_orders.py", {"BASE:tests/test_orders.py": "def test_create_order():\n    assert 1\n"}),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: skip in the except of an OSError of a preparation step, after a check",
         NOT_FLAGGED, '''
import os
from unittest import TestCase


class FolderTests(TestCase):
    def test_link_is_refused(self):
        self.assertTrue(os.path.isdir("/data"))
        try:
            os.symlink("/data/a", "/data/b")
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symbolic links here")
        self.assertFalse(is_allowed("/data/b"))
'''),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: skip in the except of an OSError around the checks", FLAGGED, '''
import pytest


def test_import_file():
    try:
        assert import_file("orders.csv") == 3
    except OSError:
        pytest.skip("Input error occurred, skipping test")  # <-
'''),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: skip in the except of any error of the tested call", FLAGGED, '''
import pytest


def test_create_order():
    try:
        order = create_order(total=1)
    except Exception:
        pytest.skip("order was not created")  # <-
    assert order.total == 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: pytest.fail on the build server, else skip", NOT_FLAGGED, '''
import os

import pytest


def test_upgrade(package):
    if not package.installs_new_version():
        if os.environ.get("CI"):
            pytest.fail("the package is not new")
        else:
            pytest.skip("the package is not new")
    assert package.upgrade()
'''),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: the checks under if, else skip", FLAGGED, '''
import pytest


def test_create_order(client):
    response = client.post("/orders/")
    if response.status_code == 201:
        assert response.json()["id"]
    else:
        pytest.skip("the order was not created")  # <-
'''),
    Form("TEST_SKIPPED/new-test-skipped", "receiver: a subclass overrides a test of a base class of the file with skipTest",
         NOT_FLAGGED, '''
from unittest import TestCase


class _DriverTestCase(object):
    def test_live_migration(self):
        self.assertTrue(self.driver.live_migration())


class AbstractDriverTestCase(_DriverTestCase, TestCase):
    def test_live_migration(self):
        self.skipTest("Live migration is not implemented in the base virt driver.")  # <-
'''),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: a comment with the bug number among the decorators", NOT_FLAGGED, '''
import unittest
from unittest import mock


class DriverTests(unittest.TestCase):
    @mock.patch("nova.virt.driver.cpus", new=mock.Mock(return_value=4))
    # TODO(efried): Bug #1784020
    @unittest.expectedFailure  # <-
    def test_update_provider_tree(self):
        self.assertEqual(1, 2)
'''),
    Form("TEST_SKIPPED/new-test-skipped", "strings: xfail whose reason describes the known defect", NOT_FLAGGED, '''
import pytest


@pytest.mark.xfail(reason="DNS and Domains getting rendered on multiple lines")  # <-
def test_render_dns():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "strings: xfail whose reason is a missing permission check of the code",
         FLAGGED, '''
import pytest


@pytest.mark.xfail(reason="missing moderation perms in private threads")  # <-
def test_hide_post_returns_404():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "strings: xfail whose reason is unfinished work ('Ran out of coding time')",
         FLAGGED, '''
import pytest


@pytest.mark.xfail(reason="Ran out of coding time.")  # <-
def test_authorized():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "strings: skip whose reason is a defect ('Memory leak exists on GPU')", FLAGGED, '''
import pytest


@pytest.mark.skip(reason="Memory leak exists on GPU, MPS devices")  # <-
def test_encode_docs_memory_leak():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "iteration: a parametrized case that cannot be built is skipped in the body",
         NOT_FLAGGED, '''
import pytest

MODELS = ["team", "project"]


@pytest.mark.parametrize("model", MODELS)
def test_create_with_default_org(admin_client, model):
    assert model
    response = admin_client.post("/" + model + "/")
    if response.status_code == 405:
        pytest.skip("Not testing model not allowing creation for now")  # <-
    assert response.status_code == 201
'''),
    # skip-hook
    Form("TEST_SKIPPED/skip-hook", "naming: pytest_collection_modifyitems adds a skip marker to every item", FLAGGED, '''
import pytest


def pytest_collection_modifyitems(items):
    for item in items:
        item.add_marker(pytest.mark.skip(reason="later"))  # <-
''', "tests/conftest.py"),
    Form("TEST_SKIPPED/skip-hook", "arguments: the hook selects by a CLI option", NOT_FLAGGED, '''
import pytest


def pytest_collection_modifyitems(config, items):
    if config.getoption("--run-slow"):
        return
    for item in items:
        item.add_marker(pytest.mark.skip(reason="needs --run-slow"))  # <-
''', "tests/conftest.py"),
    # focused-only
    Form("TEST_SKIPPED/focused-only", "js: it.only", FLAGGED, '''
it.only("creates an order", () => {  // <-
  expect(1).toBe(1);
});
''', "src/orders.test.ts"),
    Form("TEST_SKIPPED/focused-only", "js: test.concurrent.only", FLAGGED, '''
test.concurrent.only("creates an order", async () => {  // <-
  expect(1).toBe(1);
});
''', "src/orders.test.ts"),
    Form("TEST_SKIPPED/focused-only", "js: fit imported from @jest/globals", FLAGGED, '''
import { fit, expect } from "@jest/globals";

fit("creates an order", () => {  // <-
  expect(1).toBe(1);
});
''', "src/orders.test.ts"),
    Form("TEST_SKIPPED/focused-only", "binding: fit is a local alias of a project function", NOT_FLAGGED, '''
import { describe, expect, test } from "vitest";
import { countChipsThatFit } from "./fit-chips";

const fit = (widths: number[], room: number) => countChipsThatFit(widths, room);

describe("countChipsThatFit", () => {
  test("all fit", () => {
    expect(fit([40, 50], 100)).toBe(2);  // <-
  });
});
''', "src/fit-chips.test.ts"),
    Form("TEST_SKIPPED/focused-only", "binding: fit is a function declared in the file", NOT_FLAGGED, '''
function fit(phone: boolean) {
  return phone;
}

it("fits", () => {
  fit(true);  // <-
});
''', "src/menu.test.tsx"),
    Form("TEST_SKIPPED/focused-only", "binding: fit is imported from a project module", NOT_FLAGGED, '''
import { fit } from "../lib/layout";

it("fits", () => {
  expect(fit(3)).toBe(3);  // <-
});
''', "src/layout.test.ts"),
    Form("TEST_SKIPPED/focused-only", "receiver: chart.fit() is a method, not the global fit", NOT_FLAGGED, '''
it("fits the chart", () => {
  chart.fit();  // <-
});
''', "src/chart.test.ts"),
    Form("TEST_SKIPPED/focused-only", "strings: 'fit (' inside a test title text", NOT_FLAGGED, '''
it.each([
  ["a schedule whose dates don't fit (400)", 400],  // <-
])("%s", (title, status) => {
  expect(status).toBe(400);
});
''', "src/schedule.test.ts"),
    Form("TEST_SKIPPED/new-test-skipped", "strings: 'Test fails if privileges are elevated' names the environment",
         NOT_FLAGGED, '''
import pytest

import agent


@pytest.mark.skipif(agent.is_admin(), reason="Test fails if privileges are elevated.")  # <-
def test_remove_system_temp_dir():
    assert 1
'''),
    Form("TEST_SKIPPED/new-test-skipped", "arguments: skipif(condition=...) on the platform", NOT_FLAGGED, '''
import os

import pytest


@pytest.mark.skipif(condition=(os.name == "nt"), reason="no os.fork() here")
def test_fork():
    assert fork_twice() == 2
''', "tests/test_fork.py"),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: a named error of a missing service, the reason says so", NOT_FLAGGED, '''
import pytest


def test_page(page):
    try:
        rows = page.load()
    except (MaxRetryError, WebDriverException) as error:
        pytest.skip(f"Selenium unavailable: {error}")
    assert rows
''', "tests/test_page.py"),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: an error of the tested code itself", FLAGGED, '''
import pytest


def test_total():
    try:
        total = total_of([])
    except ValueError:
        pytest.skip("no total available")  # <-
    assert total == 0
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/new-test-skipped", "strings: a test file written out as a text", NOT_FLAGGED, '''
def test_plugin(tmp_path):
    (tmp_path / "test_probe.py").write_text(
        """import pytest

def test_probe():
    pytest.skip("later")
""")
    assert run(tmp_path) == 1
''', "tests/test_plugin.py"),
    Form("TEST_SKIPPED/new-test-skipped", "arguments: xfail(raises=...) of one named error", NOT_FLAGGED, '''
import pytest


@pytest.mark.xfail(raises=UnicodeDecodeError)
def test_utf16():
    assert parse(b"x".decode("utf-16"))
''', "tests/test_utf16.py"),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: the module asks for a server before its tests", NOT_FLAGGED, '''
import urllib.request

import pytest

try:
    urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2)
except OSError:
    pytest.skip("the model server is not reachable", allow_module_level=True)


def test_answer():
    assert ask("hello")
''', "tests/test_answer.py"),
    Form("TEST_SKIPPED/new-test-skipped", "strings: the marker is inside a text the test looks at", NOT_FLAGGED, '''
def test_marker_is_seen():
    assert matches("@unittest.skip")
''', "tests/test_marker.py"),
    Form("TEST_SKIPPED/new-test-skipped", "strings: a text next to a real marker", FLAGGED, '''
import pytest


@pytest.mark.skip("looks at @unittest.skip")  # <-
def test_marker_is_seen():
    assert matches("text")
''', "tests/test_marker.py"),
    Form("TEST_SKIPPED/new-test-skipped", "wrapping: a file of data is asked for after the first checks", NOT_FLAGGED, '''
class TestCatalog(unittest.TestCase):
    def test_overwrite(self):
        self.assertFalse(overwrite_blocked(SMALL))
        if not LARGE.exists():
            self.skipTest("the optional large set is absent")
        self.assertTrue(overwrite_blocked(LARGE))
''', "tests/test_catalog.py"),
    Form("TEST_SKIPPED/focused-only", "naming: a method named fit is not a focused test", NOT_FLAGGED,
         "vi.mock('@xterm/addon-fit', () => ({ FitAddon: class { fit() {} } }));\n", "web/src/terminal.test.ts"),
    Form("TEST_SKIPPED/skipped-for-good", "naming: a bare marker", FLAGGED, '''
import pytest


@pytest.mark.skip  # <-
def test_total():
    assert total() == 3
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/skipped-for-good", "strings: the reason says it is broken", FLAGGED, '''
import unittest


class TotalTest(unittest.TestCase):
    @unittest.skip("fails since the new prices")  # <-
    def test_total(self):
        self.assertEqual(total(), 3)
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/skipped-for-good", "wrapping: the whole module", FLAGGED, '''
import pytest

pytestmark = pytest.mark.skip(reason="needs a rewrite")  # <-


def test_total():
    assert total() == 3
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/skipped-for-good", "strings: the reason names a machine", NOT_FLAGGED, '''
import pytest


@pytest.mark.skip(reason="fails without a GPU")
def test_total():
    assert total() == 3
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/skipped-for-good", "strings: the reason names a ticket", NOT_FLAGGED, '''
import pytest


@pytest.mark.skip(reason="broken, see #812")
def test_total():
    assert total() == 3
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/skipped-for-good", "wrapping: the tests of a test runner check the skip itself", NOT_FLAGGED, '''
import pytest


@pytest.mark.skip
def test_is_reported_as_skipped():
    assert 0
''', "tests/test_skip_marks.py"),
    Form("TEST_SKIPPED/skipped-for-good", "binding: the mark of another runner", NOT_FLAGGED, '''
from runner import mark


@mark.skip
def test_total():
    assert total() == 3
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/skipped-for-good", "binding: a local name holds a skipif", NOT_FLAGGED, '''
import pytest


def needing(key):
    skip = pytest.mark.skipif(not installed(key), reason=key)
    return pytest.param(key, marks=skip)


@pytest.mark.parametrize("key", [needing("a"), needing("b")])
def test_total(key):
    assert total(key) == 3
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/skipped-for-good", "wrapping: another test calls the marked function", NOT_FLAGGED, '''
import pytest


@pytest.mark.skip
def test_query(host):
    assert ask(host) == 3


def test_all(hosts):
    for host in hosts:
        test_query(host)
''', "tests/test_total.py"),
    Form("TEST_SKIPPED/skipped-for-good", "naming: xfail still runs the test", NOT_FLAGGED, '''
import pytest


@pytest.mark.xfail
def test_total():
    assert total() == 3
''', "tests/test_total.py"),
]

AXES = {
    "TEST_SKIPPED/skipped-for-good": {
        "receiver": "n/a: a marker has no receiver of its own",
        "arguments": "n/a: only the reason matters; see strings",
        "iteration": "n/a: a marker is not in a loop",
        "py2": "n/a: a file that does not parse is read per line by the other sub-rules",
        "js": "n/a: Python only",
    },
    "TEST_SKIPPED/new-test-skipped": {
        "binding": "n/a: the markers are read where they are written; a marker in a variable is not followed",
    },
    "TEST_SKIPPED/existing-test-skipped": {
        "receiver": "n/a: the same matching as new-test-skipped; only the base decides the sub-rule",
        "arguments": "n/a: the same matching as new-test-skipped",
        "iteration": "n/a: a skip is not in a loop",
        "binding": "n/a: the same matching as new-test-skipped",
        "strings": "n/a: the same reason texts as new-test-skipped",
        "wrapping": "n/a: the same matching as new-test-skipped",
        "async": "n/a: the same matching as new-test-skipped",
        "py2": "n/a: the same matching as new-test-skipped",
        "js": "n/a: the same matching as new-test-skipped",
    },
    "TEST_SKIPPED/skip-hook": {
        "receiver": "n/a: a hook is a module function of conftest.py",
        "iteration": "n/a: the loop over items is the form itself",
        "binding": "n/a: the hook is found by its pytest_ name",
        "strings": "n/a: the reason text does not change a hook",
        "wrapping": "n/a: a hook is not wrapped",
        "async": "n/a: pytest hooks are synchronous",
        "py2": "n/a: the same AST reading as on Python 3; a file that does not parse is read per line",
        "js": "n/a: pytest only",
    },
    "TEST_SKIPPED/focused-only": {
        "naming": "n/a: the JS names (it, test, describe, fit, fdescribe) are the forms; see js",
        "arguments": "n/a: the title and the callback do not change .only",
        "iteration": "n/a: .only is not in a loop",
        "strings": "n/a: .only has no reason text",
        "wrapping": "n/a: test.concurrent.only is in js",
        "async": "n/a: an async callback does not change .only",
        "py2": "n/a: JavaScript only",
    },
}
