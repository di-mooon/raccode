"""Tests of ci/check_docs.py: a page and its translation fit together, links lead somewhere."""
import tempfile
import unittest
from pathlib import Path

from load_modules import load

check_docs = load("ci/check_docs.py")

HOME = "https://github.com/someone/something"
PAGE = "# Title\n\nEnglish | [Русский](page.ru.md)\n\n## Part one\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- item\n\n```bash\nrun <file>   # a comment\n```\n"
RUSSIAN = "# Название\n\n[English](page.md) | Русский\n\n## Часть один\n\n| а | б |\n|---|---|\n| 1 | 2 |\n\n- пункт\n\n```bash\nrun <файл>  # пояснение\n```\n"


class DocsCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.put("pyproject.toml", '[project.urls]\nHomepage = "{}"\n'.format(HOME))
        self.put("docs/page.md", PAGE)
        self.put("docs/page.ru.md", RUSSIAN)

    def put(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def wrong(self, rule_count=3):
        return check_docs.problems(self.root, rule_count)


class TestPairs(DocsCase):
    def test_a_page_and_its_translation(self):
        self.assertEqual(self.wrong(), [])

    def test_one_language_is_missing(self):
        (self.root / "docs/page.ru.md").unlink()
        self.assertIn("docs/page.md: the page in the other language, docs/page.ru.md, is missing", self.wrong())
        self.put("docs/page.ru.md", RUSSIAN)
        (self.root / "docs/page.md").unlink()
        self.assertIn("docs/page.ru.md: the page in the other language, docs/page.md, is missing", self.wrong())

    def test_no_link_to_the_other_language_at_the_top(self):
        self.put("docs/page.md", PAGE.replace("English | [Русский](page.ru.md)\n", "") + "\nEnglish | [here](page.ru.md)\n")
        self.assertEqual(self.wrong(), ["docs/page.md: no link to docs/page.ru.md in the first 6 lines"])

    def test_something_is_in_one_language_only(self):
        for old, new in (("| 1 | 2 |\n", "| 1 | 2 |\n| 3 | 4 |\n"), ("- пункт\n", "- пункт\n- ещё\n"), ("## Часть один", "### Часть один"),
                         ("- пункт\n", "- пункт\n\n```text\nx\n```\n")):
            with self.subTest(new):
                self.put("docs/page.ru.md", RUSSIAN.replace(old, new))
                self.assertIn('docs/page.ru.md: the section "Часть один" has another level, or other numbers', self.wrong()[0])
        self.put("docs/page.ru.md", RUSSIAN + "\n## Ещё\n")
        self.assertEqual(self.wrong(), ["docs/page.ru.md: 3 sections, docs/page.md has 2"])

    def test_another_command(self):
        self.put("docs/page.ru.md", RUSSIAN.replace("run <", "run --all <"))
        self.assertEqual(self.wrong(), ["docs/page.ru.md: an example differs from docs/page.md: 'run --all <>' and 'run <>'"])

    def test_a_comment_in_a_command_is_no_heading(self):
        self.put("docs/page.md", PAGE.replace("run <file>", "# first this\nrun <file>"))
        self.put("docs/page.ru.md", RUSSIAN.replace("run <файл>", "# сначала это\nrun <файл>"))
        self.assertEqual(self.wrong(), [])

    def test_russian_letters_in_an_english_page(self):
        self.put("docs/page.md", PAGE.replace("- item", "- пункт"))
        self.assertEqual(self.wrong(), ["docs/page.md: Russian letters in an English page"])


class TestLinks(DocsCase):
    def problems_of(self, link):
        self.put("docs/page.md", PAGE.replace("- item", "- [words](" + link + ")"))
        return self.wrong()

    def test_links_that_lead_somewhere(self):
        self.put(".github/ISSUE_TEMPLATE/wrong.md", "x")
        for link in ("page.md#part-one", "#part-one", "../pyproject.toml", "https://example.com/nothing#x", HOME + "/blob/main/docs/page.md#title",
                     HOME + "/issues/new?template=wrong.md", HOME + "/issues"):
            with self.subTest(link):
                self.assertEqual(self.problems_of(link), [])

    def test_links_that_lead_nowhere(self):
        for link in ("gone.md", HOME + "/blob/main/docs/gone.md", HOME + "/issues/new?template=gone.md"):
            with self.subTest(link):
                self.assertEqual(self.problems_of(link), ["docs/page.md: the link {} leads to a file that does not exist".format(link)])
        for link in ("#gone", "page.ru.md#part-one", HOME + "/blob/main/docs/page.md#gone"):
            with self.subTest(link):
                self.assertEqual(self.problems_of(link), ["docs/page.md: the link {} leads to a heading that does not exist".format(link)])

    def test_headings_as_github_writes_them(self):
        self.assertEqual(check_docs.anchors("# The command `tests`\n## What, how?\n## What, how?\n## Строка ATTENTION\n```\n# no heading\n```\n"),
                         {"the-command-tests", "what-how", "what-how-1", "строка-attention"})


class TestReadme(DocsCase):
    def readme(self, count, link):
        self.put("README.md", "# x\n\nEnglish | [Русский]({})\n\nThere are {} rules.\n".format(link, count))
        self.put("README.ru.md", "# x\n\n[English](README.md) | Русский\n\nВсего правил {}.\n".format(count))
        return self.wrong()

    def test_full_addresses_and_the_number_of_rules(self):
        self.assertEqual(self.readme(3, HOME + "/blob/main/README.ru.md"), [])
        self.assertEqual(self.readme(3, "README.ru.md"), ["README.md: README.ru.md is a relative link, PyPI does not follow it: write the full address"])
        self.assertEqual(self.readme(4, HOME + "/blob/main/README.ru.md"),
                         ["{}: the number of rules is not the one of the catalogue: 3".format(name) for name in ("README.md", "README.ru.md")])


if __name__ == "__main__":
    unittest.main()
