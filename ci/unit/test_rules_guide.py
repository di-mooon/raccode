"""Tests of ci/rules_guide.py: each rule has a text in both languages, its state comes from the catalogue."""
import unittest

import load_modules  # noqa: F401

import rules_guide

TEXT = """= Copies | Копии

ONE
en | First | What it finds. | Remove it.
ru | Первое | Что находит. | Удалить.

TWO
en | Second | What it finds. | Repair it.
ru | Второе | Что находит. | Исправить.
"""
CATALOG = {"ONE": {"code": "ONE", "number": "RVC001", "severity": "CHECK", "what_ru": "что | где",
                   "sub_rules": [{"id": "a", "what_ru": "вид"}, {"id": "b", "what_ru": "другой", "default_off": {}}]}}
WORDS = {"on": "включено", "off": "выключено", "some kinds": "включено частично: {} из {}", "of kinds": "{} из {}", "yes": "да", "no": "нет",
         "CHECK": "решает ревьюер", "BLOCKING": "исправить до слияния", "advice": "Что делать:"}


class TestTexts(unittest.TestCase):
    def wrong(self, text, codes=("ONE", "TWO")):
        return rules_guide.problems(rules_guide.read_texts(text), set(codes))

    def test_every_rule_is_described_once(self):
        self.assertEqual(self.wrong(TEXT), [])
        self.assertEqual(self.wrong(TEXT, ("ONE", "THREE")), ["THREE: no description", "TWO: the catalogue has no such rule"])
        self.assertEqual(self.wrong(TEXT + TEXT.partition("\n")[2].partition("TWO")[0]), ["ONE: described twice"])

    def test_every_rule_needs_both_languages(self):
        lines = TEXT.splitlines()
        for number, language in ((3, "en"), (4, "ru")):
            with self.subTest(language):
                self.assertEqual(self.wrong("\n".join(lines[:number] + lines[number + 1:])), ["ONE: no text in the language " + language])
        self.assertEqual(self.wrong(TEXT.replace("= Copies | Копии", "= Copies")), ["section Copies: a name in every language is needed"])

    def test_a_text_has_three_parts(self):
        for broken in ("en | First | What it finds.", "en | First |  | Remove it.", "en | First | What | it finds. | Remove it."):
            with self.subTest(broken):
                self.assertEqual(self.wrong(TEXT.replace("en | First | What it finds. | Remove it.", broken)),
                                 ['ONE: the line "en" needs 3 parts with " | " between them'])

    def test_russian_letters_in_the_english_text(self):
        self.assertEqual(self.wrong(TEXT.replace("Remove it.", "Удалить.")), ["ONE: the English text has Russian letters"])


class TestState(unittest.TestCase):
    def test_state_is_the_one_of_the_kinds_that_work(self):
        on, off = {"id": "a"}, {"id": "b", "default_off": "noise"}
        rule = {"code": "ONE", "severity": "CHECK"}
        for kinds, state in (([], "on"), ([on], "on"), ([on, off], (1, 2)), ([off], "off")):
            with self.subTest(kinds):
                self.assertEqual(rules_guide.state_of({**rule, "sub_rules": kinds}, {})[0], state)
        self.assertEqual(rules_guide.state_of({**rule, "default_off": "noise", "sub_rules": [on]}, {})[0], "off")

    def test_level_is_the_one_of_the_kinds_that_work(self):
        on, off, other = {"id": "a"}, {"id": "b", "default_off": "noise"}, {"id": "c"}
        rule, levels = {"code": "ONE", "severity": "CHECK"}, {"ONE/a": "CHECK", "ONE/b": "BLOCKING", "ONE/c": "BLOCKING"}
        for kinds, level in (([on, off], "CHECK"), ([other], "BLOCKING"), ([on, other], "both levels"), ([off], "BLOCKING")):
            with self.subTest(kinds):
                self.assertEqual(rules_guide.state_of({**rule, "sub_rules": kinds}, levels)[1], level)


class TestRussianReference(unittest.TestCase):
    ROWS = ("| `ONE` | RVC001 | python | CHECK | 1 of 2 | yes | ruff A1 | what |\n"
            "| `ONE/a` | CHECK | on | a kind |\n| `ONE/b` | BLOCKING | off | another |\n")

    def test_rows_with_the_words_and_texts_in_russian(self):
        page = rules_guide.reference_in_russian(load_modules.REPO, self.ROWS, CATALOG, WORDS)
        for row in ("| `ONE` | RVC001 | python | CHECK | 1 из 2 | да | ruff A1 | что \\| где |", "| `ONE/a` | CHECK | включено | вид |",
                    "| `ONE/b` | BLOCKING | выключено | другой |"):
            self.assertIn(row, page.splitlines())

    def test_a_row_that_is_not_read_is_told(self):
        with self.assertRaisesRegex(ValueError, "1 rules and 1 kinds read"):
            rules_guide.reference_in_russian(load_modules.REPO, self.ROWS.replace("| `ONE/b` |", "| ONE/b |"), CATALOG, WORDS)


if __name__ == "__main__":
    unittest.main()
