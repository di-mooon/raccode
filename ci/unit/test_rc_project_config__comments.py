"""A part of test_rc_project_config.py: a comment at one of the copies."""
import os
import re
import subprocess
import sys
import unittest

from load_modules import ON_ITS_OWN, REPO
from test_rc_project_config import COPY, NAMES, PART, WholeReportTestCase, number


class CommentAtACopyTest(WholeReportTestCase):
    def test_a_comment_at_one_copy_speaks_of_its_own_function_only(self):
        (self.root / "billing/one.py").unlink()
        method = "class {}Box:\n    size = {}\n\n{}\n"
        body = "".join("    " + line + "\n" for line in COPY.format(name="count").replace("(rows)", "(self, rows)").splitlines())
        klass = "".join("    def {}(self, rows, rate):\n{}        return result\n\n".format(
            name, "".join("    " + line + "\n" for line in text.splitlines())) for name, text in (("paid", PART), ("names", NAMES)))
        for folder, texts in (("noted", [COPY.format(name="sum_" + one) for one in "abcd"]), ("boxes", [method.format(one, place, body) for place, one in enumerate("ABCD")]),
                              ("kinds", ["class {}Sums:\n{}".format(one, klass) for one in "ABCD"])):
            for one, text in zip("abcd", texts):
                self.write("{}/{}.py".format(folder, one), text)
            found, left = re.compile(r"  {}/(\w)\.py:(\d+) \[(DUPLICATE_\w+)\] (?!allowed)".format(folder)), "abcd"
            for marked in range(4):    # the finding stands at a copy without a comment, as long as two of them are left
                report = subprocess.run([sys.executable, "-m", "raccode", "--all", "--path", folder, "--no-django"], cwd=self.root, capture_output=True, text=True,
                                        encoding="utf-8", env=dict(os.environ, PYTHONPATH=str(REPO / "src"), **ON_ITS_OWN)).stdout
                told = found.findall(report)
                with self.subTest(folder=folder, marked=marked):
                    self.assertEqual(1 if marked < 3 else 0, len(told), report)
                    if marked < 3:
                        self.assertIn(told[0][0], left)
                    else:
                        self.assertIn("allowed by a comment", report)
                if told:
                    place, line, code = told[0]
                    left = left.replace(place, "")
                    path = self.root / folder / (place + ".py")
                    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
                    lines[int(line) - 1] = lines[int(line) - 1].rstrip("\n") + "  # noqa: {}\n".format(number(code))
                    path.write_text("".join(lines), encoding="utf-8")
            for one in "abcd":
                (self.root / folder / (one + ".py")).unlink()


if __name__ == "__main__":
    unittest.main()
