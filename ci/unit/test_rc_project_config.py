"""Unit tests: # noqa with numbers and names of codes, the settings of pyproject.toml and raccode.toml."""
import contextlib
import io
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import ON_ITS_OWN, PASSED, passed_file

from raccode import cli, core, false_findings, former_names, project_config
from raccode.rules.script_constants import script_files_with
from raccode.script_modules import script_modules

PART = '''    result = 0
    lost = []
    for row in rows:
        if row["paid"] and row["price"] > 0:
            result += row["price"] * rate
        elif row["discount"]:
            result -= row["discount"] / 100
        elif row["late"] and not row["closed"]:
            result += row["fine"] * 2
        else:
            lost.append(row["id"])
    if lost:
        raise ValueError(", ".join(lost))
'''
NAMES = '''    result = {}
    for row in rows:
        name = row["name"].strip().lower()
        if name in result and result[name] != row["id"]:
            raise KeyError(name + " twice")
        if len(name) > rate:
            name = name[:rate] + "..."
        result[name] = row["id"]
'''
COPY = '''def {name}(rows):
    total = 0
    for row in rows:
        if row.is_paid and row.amount > 10:
            total += row.amount * row.rate
            row.state = "counted"
        else:
            total -= row.fee
    return round(total / 100, 2)
'''


def number(code):
    return core.read_rules_catalog()[code]["number"]


class PassedDecisionsTest(unittest.TestCase):
    """What the program that starts the checks passes beside the settings of the project (DECISIONS_FILE_VARIABLE)."""
    VARIABLE = "RACCODE_DECISIONS"

    def rules(self, value):
        notes = []
        with passed_file(self.VARIABLE, value):
            return [(rule["code"], rule["as"], rule["paths"]) for rule in core.rules_of_decisions(notes, None)], notes

    def test_every_key(self):
        value = {"source": "own/decisions.json", "ignore": ["N_PLUS_ONE"], "check": ["COUNTER_RACE"], "per-file-ignores": {"old/*": ["COUNTER_RACE"]}, "enable": ["COUNTER_RACE"],
                 "rules": [{"code": "UNUSED_NEW_CODE", "paths": "cli/*", "as": "off", "reason": "called by hand from the shell", "decision": "docs/cli.md"},
                           {"code": "XSS", "as": "off", "reason": "every text is ours, no person writes it", "decision": "docs/texts.md"}]}
        rules, notes = self.rules(value)
        self.assertEqual(rules, [("UNUSED_NEW_CODE", "off", ["cli/*"]), ("XSS", "check", ["*"]), ("COUNTER_RACE", "off", ["old/*"]), ("N_PLUS_ONE", "off", ["*"]), ("COUNTER_RACE", "check", ["*"])])
        self.assertEqual(notes, ["own/decisions.json rule 2: XSS is a security check, it is made CHECK, not turned off"])

    def test_what_cannot_be_applied_is_told(self):
        for value, told in (({"ignore": [], "ignor": []}, "RACCODE_DECISIONS: unknown keys not applied: ignor "), ({"rules": {}}, '"rules" not applied: it is a list'),
                            ({"rules": [{"code": "RACE", "as": "off"}]}, 'rule 1 not applied: no "reason"'), ({"ignore": "RACE"}, '"ignore" not applied: it is a list of codes')):
            with self.subTest(value=value):
                rules, notes = self.rules(value)
                self.assertEqual((rules, len(notes)), ([], 1))
                self.assertIn(told, notes[0])

    def test_a_file_that_cannot_be_read_is_told(self):
        for variable, text, told in ((self.VARIABLE, "{not json", "the file with the decisions ({name}) is not valid JSON: Expecting"),
                                     (self.VARIABLE, "[1]", "the file with the decisions ({name}): expected an object"),
                                     ("RACCODE_DEFAULTS", "{not json", "{path} of {name} is not valid JSON: Expecting")):
            with self.subTest(variable=variable, text=text), passed_file(variable, text) as path:
                notes = []
                self.assertEqual(core.read_project_rules(notes, None), [])
                self.assertIn("not applied, " + told.format(path=path, name=variable), notes[0])
                self.assertEqual(path in notes[0], variable != self.VARIABLE)
        for name, value, told in ((self.VARIABLE, "/nowhere/a.json", "/nowhere/a.json of RACCODE_DECISIONS: No such file"),
                                  ("RACCODE_EXCEPTIONS", "bsae", 'RACCODE_EXCEPTIONS=bsae is not known, only "base" is')):
            with self.subTest(value=value), mock.patch.dict(os.environ, {name: value}):
                notes = []
                core.read_project_rules(notes, None)
                self.assertIn(told, "\n".join(notes))

    def test_the_report_names_their_place(self):
        with mock.patch.dict(os.environ, ON_ITS_OWN):
            self.assertEqual(core.decision_text("ignore", "RACE"), 'ignore = ["RACE"] in [tool.raccode] of pyproject.toml')
            self.assertEqual(core.written_decision("per-file-ignores", "RACE", "a/*"), 'per-file-ignores = {"a/*" = ["RACE"]}')
            with passed_file(self.VARIABLE, {"source": "own/decisions.json"}):
                self.assertEqual(core.decision_text("ignore", "RACE"), '{"ignore": ["RACE"]} in own/decisions.json')
                self.assertEqual(core.written_decision("per-file-ignores", "RACE", "a/*"), '{"per-file-ignores": {"a/*": ["RACE"]}}')


class FalseFindingsTest(unittest.TestCase):
    VARIABLE = "RACCODE_FALSE_FINDINGS"
    LINES = ["def index(rows):", "    for row in rows:", "        # each has one", "        row.owner", "def other(rows):", "    row.owner"]
    MARK = {"rule": "N_PLUS_ONE", "file": "shop/a.py", "line": "row.owner", "under": "for row in rows:", "reason": "two rows"}

    def reason(self, line=4, sub_rule="certain", **changes):
        mark = {key: value for key, value in dict(self.MARK, **changes).items() if value is not None}
        with passed_file(self.VARIABLE, [mark]):
            finding = core.Finding((core.CHECK, "shop/a.py", line, "N_PLUS_ONE", "", ""), sub_rule)
            return core.mark_allows(finding, false_findings.false_findings(), self.LINES)

    def test_the_place_is_the_text_of_the_line_and_of_the_one_it_is_under(self):
        self.assertEqual([self.reason(line=line) for line in (2, 4, 6)], ["", "two rows", ""])
        self.assertEqual(self.reason(line=6, under="def other(rows):"), "two rows")
        self.assertEqual(self.reason(under=None), "")   # "" is a line at the top

    def test_a_mark_without_a_line_is_for_the_file(self):
        with passed_file(self.VARIABLE, [{key: self.MARK[key] for key in ("rule", "file", "reason")}]):
            marks = false_findings.false_findings()
        for path, expected in (("shop/a.py", "two rows"), ("shop/b.py", "")):
            finding = core.Finding((core.CHECK, path, 2, "N_PLUS_ONE", "", ""), "certain")
            self.assertEqual(core.mark_allows(finding, marks, self.LINES), expected)

    def test_one_form_of_a_code(self):
        self.assertEqual([self.reason(rule="N_PLUS_ONE/" + form) for form in ("certain", "relation-not-prefetched")], ["two rows", ""])
        self.assertEqual(self.reason(rule="RACE"), "")

    def test_a_mark_that_is_not_applied_is_told(self):
        """A misspelled "line" would be a mark for the whole file."""
        wrong = [dict(self.MARK, lines="row.owner"), {"rule": "RACE", "file": "a.py"}, "RACE", dict(self.MARK, line=3), dict(self.MARK, reason=" ")]
        with passed_file(self.VARIABLE, [self.MARK, *wrong]):
            self.assertEqual(len(false_findings.false_findings()), 1)
            self.assertEqual([text.partition("not applied: ")[2] for text in false_findings.problems_of_marks()],
                             ["unknown keys: lines", "no reason", "a mark is an object", "every value is a text", "no reason"])


class FormerCodesTest(unittest.TestCase):
    """A project that names a code by its former name: settings, passed decisions, marks and comments."""
    PAIRS = (("KB_RULE", "PROJECT_RULE"), ("KB_RULE/knowledge-base-check", "PROJECT_RULE/project-check"), ("KIT_ALLOW_COMMENT", "ALLOW_COMMENT"), ("N_PLUS_ONE", "N_PLUS_ONE"))

    def test_settings_of_the_project(self):
        for former, present in self.PAIRS:
            with self.subTest(former):
                notes = []
                rule, = core.simple_project_rules({"ignore": [former], "reasons": {former: "ours"}}, notes, "settings.toml")
                self.assertEqual((rule["code"], rule["reason"], notes), (present, "ours", []))

    def test_decisions_marks_and_comments(self):
        for former, present in self.PAIRS:
            with self.subTest(former):
                notes, decision = [], {"code": former, "paths": "*", "as": "off", "reason": "the project decided so", "decision": "#1"}
                with passed_file(PassedDecisionsTest.VARIABLE, {"rules": [decision]}):
                    self.assertEqual(([rule["code"] for rule in core.rules_of_decisions(notes, "")], notes), ([present], []))
                with passed_file(FalseFindingsTest.VARIABLE, [dict(FalseFindingsTest.MARK, rule=former)]):
                    self.assertEqual([mark["rule"] for mark in false_findings.false_findings()], [present])
                self.assertEqual(core.allow_comment_codes(["a = 1  # review-check: allow " + former + " ours", "b = 2  # noqa: " + former], 2), {present})


class NoqaTest(unittest.TestCase):
    def codes(self, lines, line_number, **more):
        return core.allow_comment_codes(lines, line_number, **more)

    def test_number_name_and_sub_rule(self):
        n_plus_one = number("N_PLUS_ONE")
        for comment, wanted in (("# noqa: " + n_plus_one, {"N_PLUS_ONE"}), ("# noqa: N_PLUS_ONE few rows", {"N_PLUS_ONE"}),
                                ("# noqa: E501, " + n_plus_one + "/certain", {"E501", "N_PLUS_ONE/certain"}),
                                ("// noqa: XSS", {"XSS"}), ("<!-- noqa: XSS -->", {"XSS"}), ("/* noqa: XSS */", {"XSS"}),
                                ("# noqa", set()), ("# noqa: because", set()), ("# noqa: RVC999", {"RVC999"})):
            with self.subTest(comment=comment):
                self.assertEqual(self.codes(["x = 1  " + comment], 1), wanted)

    def test_it_counts_in_new_code_where_the_base_decides(self):
        with mock.patch.dict(os.environ, RACCODE_EXCEPTIONS="base"):
            self.assertEqual(self.codes(["x = 1  # noqa: XSS"], 1, new_lines={1}), {"XSS"})
            self.assertEqual(self.codes(["x = 1  # review-check: allow XSS reason"], 1, new_lines={1}), set())

    def test_the_line_above_keeps_its_own_noqa(self):
        self.assertEqual(self.codes(["x = 1  # noqa: XSS, S105", "y = 2"], 2), {"S105"})
        self.assertEqual(self.codes(["    # noqa: XSS", "    y = 2"], 2), {"XSS"})

    def test_a_name_of_a_code_is_no_reason(self):
        self.assertTrue(core.noqa_lacks_reason("get(url)  # noqa: S113, HTTP_WITHOUT_TIMEOUT", "S113"))
        self.assertFalse(core.noqa_lacks_reason("get(url)  # noqa: S113, HTTP_WITHOUT_TIMEOUT the caller sets it", "S113"))

    def test_the_reviewer_sees_it_in_every_language(self):
        for line in ("x()  # noqa: RVC001", "x();  // noqa: RVC001", "<a>  <!-- noqa: RVC001 -->"):
            with self.subTest(line=line):
                self.assertTrue(core.CHECK_SWITCH_PATTERN.search(line))


class ReadConfigTest(unittest.TestCase):
    def read(self, **files):
        return project_config.read_config({name.replace("__", "."): text for name, text in files.items()}.get)

    def test_own_file_first(self):
        files = {"raccode.toml": "ignore = ['XSS']", "pyproject.toml": "[tool.raccode]\nignore = ['RACE']"}
        self.assertEqual(project_config.read_config(files.get), ("raccode.toml", {"ignore": ["XSS"]}, ""))
        del files["raccode.toml"]
        self.assertEqual(project_config.read_config(files.get), ("pyproject.toml", {"ignore": ["RACE"]}, ""))
        self.assertEqual(project_config.read_config({"pyproject.toml": "[tool.ruff]\nline-length = 100  # raccode"}.get), ("", {}, ""))

    def test_the_former_places_come_last(self):
        """After a change of the name a project keeps its file: it is read when nothing stands under the new name."""
        (file, _), _hidden, (_, table) = former_names.FORMER_PLACES
        former, now = "[tool.{}]\nignore = ['RACE']".format(table), "[tool.other-name]\nignore = ['XSS']"
        places = (("other-name.toml", ""), ("pyproject.toml", "other-name"), *former_names.FORMER_PLACES)
        with mock.patch.object(project_config, "CONFIG_PLACES", places):
            for files, expected in (({"pyproject.toml": former}, ["RACE"]), ({file: "ignore = ['RACE']"}, ["RACE"]), ({"pyproject.toml": former + "\n" + now}, ["XSS"]),
                                    ({"pyproject.toml": now, file: "ignore = ['RACE']"}, ["XSS"]),
                                    ({"other-name.toml": "ignore = ['XSS']", "pyproject.toml": former}, ["XSS"])):
                with self.subTest(files=files):
                    self.assertEqual(project_config.read_config(files.get)[1]["ignore"], expected)

    def test_values(self):
        text = "max_output_lines = 5\nall-codes = true\nexclude = ['a', \"b/*\"]\n[per-file-ignores]\n'tests/*' = ['XSS']\n"
        self.assertEqual(self.read(**{"raccode__toml": text})[1], {
            "max-output-lines": 5, "all-codes": True, "exclude": ["a", "b/*"], "per-file-ignores": {"tests/*": ["XSS"]}})

    def test_broken_file_is_told(self):
        name, table, problem = self.read(**{"raccode__toml": "ignore = [\n"})
        self.assertEqual((name, table), ("raccode.toml", {}))
        self.assertIn("not valid TOML", problem)

    def test_the_base_branch_is_no_setting_of_the_branch(self):
        table = {"base-branch": "HEAD", "django-dir": "back", "all-codes": False}
        self.assertEqual([project_config.setting_of(name, table, is_base) for name in ("BASE_BRANCH", "REVIEW_DJANGO_DIR", "REVIEW_ALL_CODES")
                          for is_base in (False, True)], ["HEAD", "", "back", "back", "off", "off"])


class WholeReportTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)
        change = mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, **ON_ITS_OWN})
        change.start()
        self.addCleanup(change.stop)
        self.git("init", "-q", "-b", "main")
        self.write("billing/one.py", COPY.format(name="count_paid"))
        self.commit()

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *arguments], cwd=self.root, check=True, capture_output=True)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")

    def report(self, *arguments):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main([*arguments, "--no-django"]), 0)
        return out.getvalue()

    def change_with_a_copy(self, tail=""):
        self.write("shop/two.py", COPY.format(name="sum_of_paid").replace("(rows):", "(rows):" + tail, 1))

    def assert_moves(self, folder, texts):
        """The finding of a group stands at one copy; the settings turn it off there, and it goes to a copy in another file.
        folder: one of its own for each test, a process remembers what it read by the path."""
        for one, text in zip("abcd", texts):
            self.write("{}/{}.py".format(folder, one), text)
        self.assertEqual(4, len(texts))
        found = re.compile(r"  {}/(\w)\.py:\d+ \[DUPLICATE_\w+\] .*".format(folder))
        first = [match.group(1) for match in found.finditer(self.report("--all"))]
        self.assertTrue(first)
        self.write("raccode.toml", "[per-file-ignores]\n'{}/{}.py' = ['DUPLICATE_FUNCTION', 'DUPLICATE_BLOCK', 'DUPLICATE_CLASS']\n".format(folder, first[0]))
        moved = {match.group(1): match.group() for match in found.finditer(self.report("--all"))}
        self.assertTrue(moved)
        self.assertNotIn(first[0], moved)
        self.assertIn("{}/{}.py".format(folder, first[0]), "".join(moved.values()))    # the quiet copy is still one of the places
        return "".join(moved.values())


class WholeReportTest(WholeReportTestCase):
    """A real run in git: the base is main, the changes are in the working copy."""

    def test_noqa_with_the_number_in_new_code(self):
        self.change_with_a_copy()
        self.assertRegex(self.report("--base", "main"), r"two\.py:1 \[DUPLICATE_FUNCTION\](.|\n)*noqa: <number>(.|\n)*DUPLICATE_FUNCTION RVC\d{3}")
        self.change_with_a_copy("  # noqa: " + number("DUPLICATE_FUNCTION"))
        report = self.report("--base", "main")
        self.assertNotIn("two.py:1 [DUPLICATE_FUNCTION] ", report.partition("Checks turned off")[0])
        self.assertIn("two.py:1 [DUPLICATE_FUNCTION] allowed by a comment", report)

    def test_settings_of_the_project(self):
        self.change_with_a_copy()
        for name, text in (("pyproject.toml", "[tool.raccode]\nignore = ['{}']\n".format(number("DUPLICATE_FUNCTION"))),
                           ("raccode.toml", "exclude = ['shop']\n"), ("raccode.toml", "[per-file-ignores]\n'shop/*' = ['DUPLICATE_FUNCTION']\n")):
            with self.subTest(text=text):
                self.write(name, text)
                report = self.report("--base", "main")
                self.assertNotIn("two.py:1 [DUPLICATE_FUNCTION]", report)
                self.assertRegex(report, r"off on [^\n]*: [12] finding\(s\)|1 excluded by the settings of the project")
                self.assertIn("[PROJECT_RULES_CHANGED]", report)
                (self.root / name).unlink()

    def test_the_file_stands_in_a_folder(self):
        self.write("backend/shop/two.py", COPY.format(name="sum_of_paid"))
        self.write("web/three.py", COPY.format(name="sum_of_all"))
        for name, text in (("backend/pyproject.toml", "[tool.raccode]\nignore = ['UNUSED_NEW_CODE']\n"),
                           ("backend/pyproject.toml", "[tool.raccode]\nexclude = ['shop/']\n"),
                           ("backend/raccode.toml", "[per-file-ignores]\n'*/two.py' = ['UNUSED_NEW_CODE']\n")):
            with self.subTest(text=text):
                self.write(name, text)
                project_config.folders_with_settings.cache_clear()
                report = self.report("--base", "main")
                self.assertNotIn("two.py:1 [UNUSED_NEW_CODE]", report)
                self.assertIn("web/three.py:1 [UNUSED_NEW_CODE]", report)   # the settings of backend do not speak of it
                self.assertRegex(report, r"of backend/[\w.-]+ \[.*off on [^\n]*: 1 finding\(s\)|1 excluded by the settings of the project")
                (self.root / name).unlink()

    def test_an_excluded_folder_is_no_other_copy(self):
        self.git("mv", "billing", ".tools")
        self.write("backend/two.py", COPY.format(name="sum_of_paid"))
        self.write(".tools/three.py", COPY.format(name="sum_of_paid"))
        self.write("backend/other.py", "def helper(rows):\n    return [row for row in rows if row.is_paid]\n")
        self.write(".tools/uses.py", "from backend.other import helper\n\nprint(helper([]))\n")
        for name, text in (("raccode.toml", "exclude = ['.tools']\n"), ("raccode.toml", "exclude = ['./.tools/']\n"),
                           ("backend/pyproject.toml", "[tool.raccode]\nexclude = ['.tools/']\n"),
                           ("raccode.toml", "ignore = ['.tools']\n")):
            with self.subTest(name=name, text=text):
                self.write(name, text)
                project_config.folders_with_settings.cache_clear()
                report = self.report("--all")
                self.assertNotIn("DUPLICATE_FUNCTION", report)
                self.assertNotIn("  .tools/", report)
                self.assertNotIn("function helper", report)   # an excluded file calls it
                self.assertIn("function sum_of_paid is not used", report)
                self.assertEqual('taken as "exclude"' in report, text.startswith("ignore"))
                (self.root / name).unlink()
        self.assertIn("[DUPLICATE_FUNCTION]", self.report("--all"))

    def test_a_group_of_functions_moves_out_of_a_quiet_file(self):
        self.assertIn(" is the same code as ", self.assert_moves("sums", [COPY.format(name="sum_" + one) for one in "abcd"]))

    def test_a_group_of_parts_moves_out_of_a_quiet_file(self):
        around = (("def bill(rows, rate, client):\n    client.open('bill')\n    for name in client.names():\n        client.send(name)\n", "    client.close()\n    return round(result, 2)\n"),
                  ("def report(rows, rate, path):\n    lines = path.read_text().splitlines()\n    header = lines[0].split(';')\n", "    path.write_text(str(result))\n    return header\n"),
                  ("def mail(rows, rate, user):\n    if user.is_blocked:\n        return None\n    address = user.email.lower()\n", "    return address, result\n"),
                  ("def chart(rows, rate, colors):\n    axis = dict(zip(colors, range(10)))\n", "    axis['total'] = result\n    return axis\n"))
        self.assertIn(" the same code as ", self.assert_moves("parts", [head + PART + tail for head, tail in around]))

    def test_a_group_of_classes_moves_out_of_a_quiet_file(self):
        methods = "".join("    def {}(self, rows, rate):\n{}        return result\n\n".format(name, "".join("    " + line + "\n" for line in text.splitlines()))
                          for name, text in (("paid", PART), ("names", NAMES)))
        self.assertIn(" repeats class ", self.assert_moves("classes", ["class {}Sums:\n{}".format(one.upper(), methods) for one in "abcd"]))

    def test_the_settings_of_a_folder_and_a_sub_rule_move_a_group_too(self):
        script = "export function sum%s(rows, rate) {\n  let total = 0;\n  const lost = [];\n  for (const row of rows) {\n    if (row.paid && row.price > 0) {\n" \
                 "      total += row.price * rate;\n    } else if (row.discount) {\n      total -= row.discount / 100;\n    } else {\n      lost.push(row.id);\n    }\n  }\n" \
                 "  if (lost.length) {\n    throw new Error(lost.join(', '));\n  }\n  return Math.round(total);\n}\n"
        for ending, texts, settings in (
                ("py", [COPY.format(name="sum_" + one) for one in "abcd"], "ignore = ['DUPLICATE_FUNCTION']\n"),
                ("js", [script % one.upper() for one in "abcd"], "[per-file-ignores]\n'*' = ['{}']\n")):
            for one, text in zip("abcd", texts):
                self.write("{}/{}/sums.{}".format(ending, one, ending), text)
            found = re.compile(r"  {0}/(\w)/sums\.{0}:\d+ \[DUPLICATE_\w+\] .* Rule: (\S+)\.".format(ending))
            with self.subTest(ending=ending):
                (quiet, rule), = found.findall(self.report("--all", "--path", ending))
                self.write("{}/{}/raccode.toml".format(ending, quiet), settings.format(rule))
                project_config.folders_with_settings.cache_clear()
                (moved, _rule), = found.findall(self.report("--all", "--path", ending))
                self.assertNotEqual(quiet, moved)

    def test_a_comment_at_the_only_other_copy_ends_the_matter(self):
        self.write("alone/a.py", COPY.format(name="sum_a").replace("(rows):", "(rows):  # noqa: " + number("DUPLICATE_FUNCTION"), 1))
        self.commit()
        self.git("rm", "-q", "billing/one.py")
        self.write("alone/b.py", COPY.format(name="sum_b"))
        for scope in (("--all",), ("--base", "HEAD")):
            self.assertNotRegex(self.report(*scope), r"\[DUPLICATE_FUNCTION\] (?!allowed)")

    def test_two_copies_of_one_name_in_a_file_are_two(self):
        (self.root / "billing/one.py").unlink()
        both = "".join(line and "    " + line for line in COPY.format(name="same").splitlines(keepends=True))
        self.write("twice/a.py", "import sys\n\nif sys.argv:\n{0}else:\n{0}".format(both))
        self.write("twice/b.py", COPY.format(name="same").replace("(rows):", "(rows):  # noqa: " + number("DUPLICATE_FUNCTION"), 1))
        self.assertRegex(self.report("--all"), r"twice/a\.py:\d+ \[DUPLICATE_FUNCTION\] (?!allowed)")

    def test_a_new_copy_of_the_branch_moves_out_of_a_quiet_file(self):
        """The old copy is not told of: the finding goes to the other new one."""
        for one in "ab":
            self.write("news/{}.py".format(one), COPY.format(name="sum_" + one))
        first = re.search(r"  news/(\w)\.py:\d+ \[DUPLICATE_", self.report("--base", "main")).group(1)
        self.write("raccode.toml", "[per-file-ignores]\n'news/{}.py' = ['DUPLICATE_FUNCTION']\n".format(first))
        self.assertRegex(self.report("--base", "main"), r"  news/{}\.py:1 \[DUPLICATE_FUNCTION\]".format("b" if first == "a" else "a"))
        self.write("raccode.toml", "[per-file-ignores]\n'news/*' = ['DUPLICATE_FUNCTION']\n")
        self.assertNotRegex(self.report("--base", "main"), r"  \w+/\w+\.py:1 \[DUPLICATE_FUNCTION\]")

    def test_script_constants_of_an_excluded_folder_are_not_compared(self):
        self.write("web/package.json", "{}")
        self.write("web/old/states.ts", "export enum OrderState {\n  Open = 'open',\n  Paid = 'paid',\n  Closed = 'closed',\n}\n"
                                        "export function closeOrder(state: OrderState) { return state; }\n")
        self.write("web/src/orders.ts", "import { closeOrder } from '../old/states';\n\nexport const orderStates = ['open', 'paid', 'closed'];\n"
                                        "closeOrder('paid');\n")
        with mock.patch.dict(os.environ, {"REVIEW_ALL_CODES": "on"}):
            report = self.report("--all")
            self.assertIn("same-script-values", report)
            self.assertIn("declared-script-place", report)
            self.write("raccode.toml", "exclude = ['web/old']\n")
            project_config.folders_with_settings.cache_clear()
            report = self.report("--all")
            self.assertNotIn("-script-values", report)
            self.assertNotIn("-script-place", report)
            self.write("web/src/states.ts", "export type OrderState = 'open' | 'paid' | 'closed';\n")   # the excluded one comes first
            script_modules.cache_clear()
            script_files_with.cache_clear()
            report = self.report("--all")
        self.assertRegex(report, r"orderStates repeats the 3 texts of OrderState \(web/src/states\.ts:1\)")

    def test_the_base_decides_in_a_folder_too(self):
        self.write("backend/pyproject.toml", "[tool.raccode]\nignore = ['DUPLICATE_FUNCTION']\n")
        self.commit()
        self.write("backend/two.py", COPY.format(name="sum_of_paid"))
        with mock.patch.dict(os.environ, PASSED):
            self.assertNotIn("two.py:1 [DUPLICATE_FUNCTION]", self.report("--base", "main"))
            self.write("backend/pyproject.toml", "[tool.other]\n")
            report = self.report("--base", "main")
        self.assertNotIn("two.py:1 [DUPLICATE_FUNCTION]", report)
        self.assertIn("backend/pyproject.toml: the settings that turn findings off are read from the base", report)

    def test_settings_above_a_folder_without_git(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.addCleanup(os.chdir, self.root)
        self.root = Path(place.name, "shop")
        for name in ("one", "two"):
            self.write("backend/api/{}.py".format(name), COPY.format(name="sum_of_" + name))
        for text, is_told in (("[tool.other]\n", True), ("[tool.raccode]\nignore = ['DUPLICATE_FUNCTION']\n", False),
                              ("[tool.raccode]\n[tool.raccode.per-file-ignores]\n'api/*' = ['DUPLICATE_FUNCTION']\n", False)):
            with self.subTest(text=text):
                self.write("backend/pyproject.toml", text)
                with mock.patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": place.name}):
                    os.chdir(self.root)
                    self.assertEqual(".py:1 [DUPLICATE_FUNCTION]" in self.report("--path", "backend/api"), is_told)

    def test_folders_are_paths_from_the_file(self):
        config = project_config.Config("back/pyproject.toml", {"django-dir": "src", "max-output-lines": 5}, "", "back")
        self.assertEqual([project_config.setting_in(name, [config], False) for name in ("REVIEW_DJANGO_DIR", "REVIEW_MAX_OUTPUT_LINES", "BASE_BRANCH")],
                         ["back/src", "5", ""])

    def test_a_program_lets_the_base_decide(self):
        self.change_with_a_copy()
        self.write("raccode.toml", "exclude = ['shop']\n")
        with mock.patch.dict(os.environ, PASSED):
            report = self.report("--base", "main")
        self.assertIn("two.py:1 [DUPLICATE_FUNCTION]", report)
        self.assertIn("raccode.toml: the settings that turn findings off are read from the base", report)

    def test_a_typo_is_told(self):
        self.change_with_a_copy()
        self.write("raccode.toml", "ignor = []\nignore = ['DUPLICATE_FUNCTON']\n")
        report = self.report("--base", "main")
        self.assertIn("unknown keys not applied: ignor ", report)
        self.assertIn("did you mean DUPLICATE_FUNCTION?", report)
        self.assertIn("two.py:1 [DUPLICATE_FUNCTION]", report)


if __name__ == "__main__":
    unittest.main()
