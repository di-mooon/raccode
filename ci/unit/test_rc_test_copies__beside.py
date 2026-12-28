"""A part of test_rc_test_copies.py: what a test finds beside itself, and short tests of another folder."""
import re
import unittest
from test_rc_test_copies import Branch, IMPORTS, MORE


class RepeatsBeside(Branch):
    def test_each_folder_of_tests_has_a_sample_of_its_own(self):
        sample = "KIND = {0!r}\n"
        for other, told in (("b", []), ("a", [("tests/test_two/test_rows.py", "test-repeat")])):
            with self.subTest(other=other):
                self.assertEqual(self.told({"tests/conftest.py": "import pytest\n\n\n@pytest.fixture\ndef user(request):\n    return request.path.parent\n", "tests/test_one/models.py": sample.format("a"),
                                            "tests/test_one/test_rows.py": IMPORTS + "    def test_empty(user):\n        assert total(user, None) == 0\n" + MORE},
                                           {"tests/test_two/models.py": sample.format(other),
                                            "tests/test_two/test_rows.py": IMPORTS + "    def test_empty(user):\n        assert total(user, None) == 0\n" + MORE}), told)

    def test_self_is_no_fixture_of_a_package(self):
        text = "\n    import pytest\n" + IMPORTS + "    @pytest.fixture\n    def buyer():\n        return {0}\n\n\n    class TestRows:\n        def test_rows(self):\n            assert total(None, 1) == 0\n" + MORE.replace("        assert", "            assert")
        old, new = ({"tests/test_{}/test_rows.py".format(folder): text.format(number), "tests/test_{}/rows.py".format(folder): "A = {}\n".format(number)} for number, folder in enumerate(("one", "two")))
        self.assertEqual(self.told(old, new), [("tests/test_two/test_rows.py", "test-repeat")])

    def test_files_beside_that_are_no_samples(self):
        """Neighbour tests and a module that somebody in the folder imports are no samples; without a fixture that looks for files there are no samples at all."""
        rows = IMPORTS + "    def test_empty({0}):\n        assert total(1, None) == 0\n" + MORE
        for name, asks, beside, told in (("a sample", "page", {"rows.py": "A = {}\n"}, 0), ("another test", "page", {"test_views.py": "A = {}\n"}, 1),
                                         ("helpers", "page", {"helpers.py": "A = {}\n", "test_views.py": "from . import (\n    helpers,\n)\n"}, 1),
                                         ("nothing looks for it", "client, mocker", {"rows.py": "A = {}\n"}, 1), ("frame of a package", "page", {"__init__.py": "A = {}\n"}, 1)):
            with self.subTest(name):
                old, new = ({"tests/test_{}/{}".format(folder, file): text.format(folder == "one") for file, text in {**beside, "test_rows.py": rows.replace("{0}", asks)}.items()} for folder in ("one", "two"))
                self.assertEqual([found for found in self.told(old, new) if found[0].endswith("test_rows.py")], [("tests/test_two/test_rows.py", "test-repeat")] * told)

    @staticmethod
    def rows(count, name):
        """A test of one statement in count + 4 lines."""
        return "\n    import pytest\n" + IMPORTS + "    @pytest.mark.parametrize('day', [\n" + "".join("        {},\n".format(number) for number in range(count)) + "    ])\n    def test_{}(day):\n        assert total(None, day) == 0\n".format(name)

    def test_what_a_test_finds_beside_itself(self):
        """The text is equal, but every folder has its own code or its own data; a common root and equal files stay common."""
        start = "\n    import os\n    import sys\n    from pathlib import Path\n" + IMPORTS
        body = "\n\n    def test_rows():\n        assert total(None, {}) == 0\n" + MORE
        scripts = "\n    import os\n    import sys\n\n    sys.path.insert(0, os.path.join(os.path.dirname(__file__), {}))\n    import scope\n\n\n    def test_rows():\n        assert scope.total(None, 1) == 0\n" + MORE.replace("total(", "scope.total(")
        for name, text, told in (
                ("a folder", start + "    MODULE = Path(__file__).parent.parent" + body.format("(MODULE / 'api').exists()"), 0),
                ("a file", start + "    HERE = Path(__file__).resolve().parent" + body.format("(HERE / 'rows.txt').read_text()"), 0),
                ("os.path in the test", start + body.format("open(os.path.join(os.path.dirname(__file__), 'rows.txt'))"), 0),
                ("equal files", start + "    HERE = Path(__file__).parent" + body.format("(HERE / 'same.txt').read_text()"), 1),
                ("the common root", start + "    HERE = Path(__file__).parent\n    ROOT = HERE.parents[1]" + body.format("(ROOT / 'shop').exists()"), 1),
                ("the common root by local names", start + body.format("root.exists()").replace("        assert", "        here = Path(__file__).parent\n        root = here.parents[1] / 'shop'\n        assert", 1), 1),
                ("equal files by local names", start + body.format("open(name)").replace("        assert", "        here = os.path.dirname(__file__)\n        name = os.path.join(here, 'same.txt')\n        assert", 1), 1),
                ("a file by local names", start + body.format("open(name)").replace("        assert", "        here = os.path.dirname(__file__)\n        name = os.path.join(here, 'rows.txt')\n        assert", 1), 0),
                ("a helper that reads from the common root", start + "    HERE = Path(__file__).parent\n\n\n    def load():\n        return (HERE.parents[1] / 'shop').exists()" + body.format("load()"), 1),
                ("above the project", start + "    ROOT = Path(__file__).parents[9] / 'rows.txt'" + body.format("ROOT"), 1),
                ("a name that is made twice", start + body.format("here").replace("        assert", "        here = Path(__file__).parent.parent.parent\n        here /= name\n        assert", 1), 1),
                ("a place that is not known", start + "    HERE = find(__file__)" + body.format("HERE"), 1),
                ("scripts of each", scripts.format("'..', 'scripts'"), 0), ("the root of both", scripts.format("'..', '..'"), 1)):
            with self.subTest(name):
                old, new = ({"{}/tests/test_rows.py".format(folder): text, "{}/scripts/scope.py".format(folder): "A = 1\n", "scope.py": "A = 1\n",
                             "{}/tests/rows.txt".format(folder): folder, "{}/tests/same.txt".format(folder): "1"} for folder in ("one", "two"))
                self.assertEqual(len(self.told(old, new)), told)

    def test_a_folder_of_data(self):
        """Folders of data are compared by their content; a folder with code, a large folder and the folder above the test stay a place."""
        text = "\n    from pathlib import Path\n" + IMPORTS + "    DATA = Path(__file__).parent{}\n\n\n    def test_rows():\n        for name in ('a.txt', 'b.txt'):\n            total(None, (DATA / name).read_text())\n        assert total(None, 5) == 0\n" + MORE
        same = {"data/a.txt": "1", "data/deep/b.txt": "2"}
        for name, one, two, place, told in (
                ("equal", same, same, " / 'data'", 1), ("another text", same, {**same, "data/a.txt": "3"}, " / 'data'", 0), ("another name", same, {"data/a.txt": "1", "data/deep/c.txt": "2"}, " / 'data'", 0),
                ("one file more", same, {**same, "data/c.txt": ""}, " / 'data'", 0), ("no folder", {}, {}, " / 'data'", 0), ("code", *[{**same, "data/run.py": "import shop\n"}] * 2, " / 'data'", 0),
                ("only in one", same, {}, " / 'data'", 0), ("too many files", *[{"data/{}.txt".format(number): "" for number in range(201)}] * 2, " / 'data'", 0), ("the folder of the test", same, same, "", 0)):
            with self.subTest(name):
                self.assertEqual(len(self.told({"one/tests/test_rows.py": text.format(place), **{"one/tests/" + path: held for path, held in one.items()}},
                                               {"two/tests/test_rows.py": text.format(place), **{"two/tests/" + path: held for path, held in two.items()}})), told)

    def test_a_name_that_is_a_place_in_one_file_only(self):
        text = "\n    import os\n    from pathlib import Path\n" + IMPORTS + "    HERE = {}\n\n\n    def test_rows():\n        assert total(None, (HERE / 'same.txt').read_text()) == 0\n" + MORE
        for other in ("Path('/srv/data')", "Path(os.environ['DATA'])"):
            for places in ((other, "Path(__file__).parent"), ("Path(__file__).parent", other)):
                with self.subTest(places=places):
                    old, new = ({"tests/test_{}.py".format(name): text.format(place), "tests/same.txt": "1"} for name, place in zip(("old", "new"), places))
                    self.assertEqual(self.told(old, new), [])

    def test_two_places_in_another_order(self):
        text = "\n    from pathlib import Path\n" + IMPORTS + "    HERE = Path(__file__).parent\n\n\n    def test_rows():\n        rows = [1]\n        rows.append(2)\n" + "".join("        assert total({}, 1) == 0\n".format(place) for place in ("{}", "{}", "3"))
        places = "HERE / 'rows.txt'", "HERE.parent / 'shop'"
        self.assertEqual(self.told({"tests/test_old.py": text.format(*places)}, {"tests/test_new.py": text.format(*reversed(places))}), [("tests/test_new.py", "test-repeat")])

    def test_a_place_named_twice(self):
        """A check written twice is the same check: the place it names is the same too."""
        text = "\n    from pathlib import Path\n" + IMPORTS + "    HERE = Path(__file__).parent\n\n\n    def test_rows():\n{}" + MORE
        check = "        assert total(None, HERE / 'rows.txt') == 0\n"
        self.assertEqual(self.told({"tests/test_old.py": text.format(check)}, {"tests/test_new.py": text.format(check * 2)}), [("tests/test_new.py", "test-repeat")])

    def test_a_test_that_names_its_own_file(self):
        rows = IMPORTS + "    def test_{}():\n        assert total(__file__, None) == 0\n" + MORE
        for name, told in (("test_rows.py", 0), ("test_new.py", 1)):   # under another name the folder is no pair of the old one
            with self.subTest(name):
                self.assertEqual(len(self.told({"tests/test_one/test_rows.py": rows.format("a"), "tests/test_one/rows.py": "A = 1\n"},
                                               {"tests/test_two/" + name: rows.format("b"), "tests/test_two/rows.py": "A = 2\n"})), told)

    def test_long_tests_of_few_statements(self):
        """Three statements in thirty lines are no short test; a file of two tests copied in full is none either."""
        rows = "\n    import pytest\n" + IMPORTS + "    @pytest.mark.parametrize('day', [\n" + "".join("        {},\n".format(number) for number in range(12)) + "    ])\n    def test_{0}(day):\n        assert total(None, day) == 0\n"
        two = IMPORTS + "    def test_none():\n        assert total(None, 1) == 0\n\n\n    def test_one():\n        assert total(1, 2) == 1\n"
        extra = "\n\n    def test_{0}():\n        assert total({0!r}, 1) == 7\n"
        for name, old, new, told in (("rows", rows.format("a"), rows.format("b"), 1), ("the whole file", two, two, 2), ("a test without an assert beside", two + "\n\n    def test_runs():\n        total(1, 1)\n", two + "\n\n    def test_runs():\n        total(1, 2)\n", 2),
                                     ("12 lines", self.rows(8, "a"), self.rows(8, "b"), 0), ("13 lines", self.rows(9, "a"), self.rows(9, "b"), 1),
                                     ("two of three tests", two + extra.format("a"), two + extra.format("b"), 0)):
            with self.subTest(name):
                self.assertEqual(len(self.told({"one/tests/test_rows.py": old}, {"two/tests/test_rows.py": new})), told)

    def test_what_stands_beside_and_changes_nothing(self):
        """A fixture that nobody asks for, and factories.py of a neighbour folder of the application: a copy of a file stays a copy."""
        dead = "\n    import pytest\n" + IMPORTS + "    @pytest.fixture{1}\n    def buyer():\n        return {0}\n" + "".join(
            "\n\n    def test_{0}():\n        rows = [{0}]\n        rows.append(2)\n        rows.append(3)\n        assert total({0}, rows) == 0\n".replace("{0}", str(number)) for number in range(3))
        for runs, asks, name, told in (("", "", "buyer", 1), ("", "mocker, db", "buyer", 1), ("", "page", "buyer", 0), ("(autouse=True)", "", "buyer", 0), ("", "db", "django_db_setup", 0)):
            with self.subTest(runs=runs, asks=asks, name=name):
                old, new = (re.sub(r"(def test_\d)\(\)", r"\1({})".format(asks), dead.format(number, runs).replace("buyer", name)) for number in (1, 2))
                self.assertEqual(len(self.told({"one/tests/test_rows.py": old, "one/tests/factories.py": "A = 1\n"},
                                               {"two/tests/test_rows.py": new, "two/tests/factories.py": "A = 2\n"})), told)

    def test_a_place_kept_free_is_no_test(self):
        for body, told in (("self.assertTrue(True)", 0), ("pass\n            assert True", 0), ("self.assertTrue(total(None, 1))", 1), ("self.assert_page('/home', 200)", 1)):
            with self.subTest(body):
                text = IMPORTS + "    class {0}(Base):\n        def test_{0}(self):\n            " + body + "\n"
                self.assertEqual(len(self.told({"tests/test_old.py": text.format("A")}, {"tests/test_new.py": text.format("B")})), told)

    def test_a_file_of_copies_from_two_files(self):
        one, two = (IMPORTS + "    def test_{0}():\n        assert total({0!r}, 1) == 0\n".format(name) for name in ("a", "b"))
        self.assertEqual(len(self.told({"one/tests/test_a.py": one, "one/tests/test_b.py": two}, {"two/tests/test_both.py": one + two.partition(IMPORTS)[2].join(("\n\n", ""))})), 2)

    def test_true_repeats_that_stay(self):
        short = IMPORTS + "    def test_{}():\n        assert total(1, None) == 0\n"
        helped = IMPORTS + "    from shop.checks import assert_page\n\n\n    def test_{}():\n        assert_page('/home', 200)\n        assert_page('/about', 200)\n        assert_page('/shop', 200)\n        assert_page('/user', 200)\n"
        named = "\n    import pytest\n" + IMPORTS + "    @pytest.fixture(name=\"client\")\n    def client_fixture():\n        return total(1, [{0}])\n\n\n    def test_client(client):\n        assert client == {0}\n\n\n    def test_{1}(page):\n        rows = [1]\n        rows.append(2)\n        rows.append(3)\n        assert total(1, rows) == 0\n"
        for name, old, new in (
                ("a short test has a twin in its own folder too", {"tests/a/test_1.py": short.format("x"), "tests/b/test_2.py": short.format("x")}, {"tests/b/test_3.py": short.format("y")}),
                ("a helper of the project gets only values", {"tests/test_1.py": helped.format("x")}, {"tests/test_2.py": helped.format("y")}),
                ("a fixture is asked for by its given name", {"tests/test_1.py": named.format(1, "x")}, {"tests/test_2.py": named.format(2, "y")})):
            with self.subTest(name):
                self.assertEqual(self.told(old, new), [(next(iter(new)), "test-repeat")])


if __name__ == "__main__":
    unittest.main()
