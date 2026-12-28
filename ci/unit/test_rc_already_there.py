"""Unit tests of src/raccode/rules/already_there.py: the forms of rc_already_forms.py."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

from load_modules import REPO

sys.path.insert(0, str(REPO / "src"))
from raccode.core import CHECK, FindingList  # noqa: E402
from raccode.flow.project import Engine  # noqa: E402
from raccode.model.api import ProjectModel  # noqa: E402
from raccode.rules.already_there import AlreadyThere  # noqa: E402
from raccode.rules.needless_guard import NeedlessGuards  # noqa: E402
from raccode.rules.validated import Validated  # noqa: E402

import rc_already_forms  # noqa: E402


def project_of(text, folder):
    """Writes the files of a form; {path: (sure lines, near lines)} of the marks."""
    marks = {}
    for part in re.split(r"(?m)^=== ", text)[1:]:
        path, _, body = part.partition("\n")
        full = Path(folder) / path.strip()
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(body, encoding="utf-8")
        lines = body.split("\n")
        marks[path.strip()] = ({number for number, line in enumerate(lines, 1) if line.endswith("# <-")},
                               {number for number, line in enumerate(lines, 1) if line.endswith("# <~")})
    return marks


def knowledge(folder, marks):
    model = ProjectModel(folder, files=sorted(marks), cache_dir=False)
    return AlreadyThere(model, Engine(model))


class OneFindingPerConditionTest(unittest.TestCase):
    def test_a_branch_that_never_runs_is_told_once(self):
        findings = FindingList()
        for code in ("DEAD_CHECK", "ALREADY_CHECKED", "LEFT_BEHIND"):
            findings.add(CHECK, "shop/pay.py", 7, code, "the branch never runs", "delete it")
        findings.add(CHECK, "shop/pay.py", 9, "ALREADY_CHECKED", "decided by the decorator", "delete it")
        findings.remove_superseded()
        self.assertEqual([(one[2], one[3]) for one in findings.findings], [(7, "DEAD_CHECK"), (9, "ALREADY_CHECKED")])


class AlreadyThereFormsTest(unittest.TestCase):
    def test_forms(self):
        for name, text in rc_already_forms.FORMS:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                marks = project_of(text, folder)
                known = knowledge(folder, marks)
                for path, (sure, near) in marks.items():
                    found = known.checks(path)
                    self.assertEqual({one.line for one in found if one.proof == "full"}, sure, [one[:4] for one in found])
                    self.assertEqual({one.line for one in found if one.proof == "near"} - near, set())

    def test_validated_forms(self):
        for name, text in rc_already_forms.VALIDATED_FORMS:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                marks = project_of(text, folder)
                validated = Validated(knowledge(folder, marks))
                for path, (sure, _) in marks.items():
                    found = validated.checks(path)
                    self.assertEqual({one.line for one in found}, sure, [one[:4] for one in found])

    def test_guard_forms(self):
        for name, text in rc_already_forms.GUARD_FORMS:
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                marks = project_of(text, folder)
                guards = NeedlessGuards(Validated(knowledge(folder, marks)))
                found = guards.checks("shop/views.py")      # the marks of the other files are for the fields
                self.assertEqual({one.line for one in found}, marks["shop/views.py"][0], [one[:4] for one in found])


if __name__ == "__main__":
    unittest.main()
