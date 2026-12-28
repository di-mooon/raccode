"""A part of test_rc_test_copies.py: repeats that are not named."""
import unittest
from test_rc_test_copies import Branch, IMPORTS, MORE, OLD


class KnownRepeats(Branch):
    def test_fixtures_are_looked_for_from_the_test(self):
        shared = "import pytest\n\n\n@pytest.fixture\ndef shop(kind):\n    return [kind]\n"
        kind = "import pytest\n\n\n@pytest.fixture\ndef kind():\n    return {0!r}\n"
        by_name = IMPORTS + "    def test_{0}(shop):\n        assert total(shop, 1) == 0\n" + MORE
        by_mark = "\n    import pytest\n" + IMPORTS + "    @pytest.mark.usefixtures('kind')\n    def test_{0}():\n        assert total(None, 1) == 0\n" + MORE
        for text in (by_name, by_mark):
            for other, told in (("b", []), ("a", [("tests/two/test_new.py", "test-repeat")])):
                with self.subTest(text=text, other=other):
                    self.assertEqual(self.told({"tests/conftest.py": shared, "tests/one/conftest.py": kind.format("a"), "tests/two/conftest.py": kind.format(other),
                                                "tests/one/test_old.py": text.format("x")}, {"tests/two/test_new.py": text.format("y")}), told)

    def test_another_program_has_tests_of_its_own(self):
        self.assertEqual(self.told({"one/tests/test_a.py": OLD, "one/pyproject.toml": "", "two/pyproject.toml": ""}, {"two/tests/test_a.py": OLD}), [])

    def test_old_and_moved_tests_are_not_told(self):
        twice = {"tests/test_old.py": OLD, "tests/test_other.py": OLD}
        self.assertEqual(self.told(twice, {"tests/test_other.py": OLD.replace("import pytest", "import pytest  # first")}), [])
        self.assertEqual(self.told(twice, {"tests/deep/test_moved.py": OLD}, gone=["tests/test_other.py"]), [])


if __name__ == "__main__":
    unittest.main()
