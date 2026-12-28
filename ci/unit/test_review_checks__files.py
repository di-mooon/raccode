"""Unit tests of ci/launch/review_checks.py: the rules about files (Dockerfile, compose, CI, versions, scripts, Ansible) in the
review of a branch: which findings of the whole repository belong to the branch, what is off, what is said when a file was
not read or a rule failed. What every subrule catches is in the forms of ci/unit/review_forms/."""
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from load_modules import REPO, TOOLS

sys.path.insert(0, str(REPO / "src"))
from raccode import core, runtime
from raccode.files import review as files_review
from raccode.standards import script_standard

SCRIPT = Path(os.environ.get("RACCODE_SCRIPT", str(TOOLS / "review_checks.py")))
FLOW = ".github/workflows/a.yml"


class BranchCase(unittest.TestCase):
    """base: the committed files; change: the files of the branch (None: deleted), not committed."""

    def repository(self, base, change):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.environment = {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "VIRTUAL_ENV", "REVIEW_"))}
        self.environment.update(REVIEW_MAX_OUTPUT_LINES="100000", PATH=os.defpath)

        def git(*arguments):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *arguments], cwd=self.root,
                           check=True, capture_output=True, env=self.environment)

        git("init", "-q", "-b", "main")
        self.write(base)
        git("add", "-A")
        git("commit", "-q", "-m", "base")
        self.write(change)

    def write(self, files):
        for name, text in files.items():
            path = self.root / name
            if text is None:
                path.unlink()
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def review(self, base, change, *arguments, **settings):
        """{(subrule, file, line)} of the report; the whole output is self.output."""
        self.repository(base, change)
        done = subprocess.run([sys.executable, "-B", str(SCRIPT), *(arguments or ("--base", "HEAD"))], cwd=self.root, capture_output=True, text=True,
                              encoding="utf-8", timeout=120, env={**self.environment, **settings})
        self.output, self.exit_code = done.stdout + done.stderr, done.returncode
        found = set()
        for line in done.stdout.splitlines():
            place, _, rest = line.strip().partition(" [")
            if " Rule: " in rest:
                path, _, number = place.rpartition(":")
                found.add((rest.rpartition(" Rule: ")[2].rstrip("."), path, int(number)))
        return found


class FindingsOfTheBranch(BranchCase):
    def test_old_finding_is_not_shown(self):
        old = {"Dockerfile": "FROM b\nCOPY requirements.txt /\nRUN x\n", "a.py": "", "README.md": "a\n"}
        self.assertEqual(set(), self.review(old, {"README.md": "b\n"}))
        self.assertEqual(set(), self.review(old, {"Dockerfile": old["Dockerfile"].replace("RUN x", "RUN y")}))   # another line of the file
        self.assertEqual({("DOCKERFILE/copy-missing", "Dockerfile", 2)}, self.review(old, {"Dockerfile": "FROM b\nCOPY requirements.txt /a\nRUN x\n"}))

    def test_module_and_html_template_of_a_role(self):
        step = "on: push\njobs:\n  a:\n    steps:\n      - id: v\n        run: |\n          echo a=1 >> \"$GITHUB_OUTPUT\"\n          python -m ci.meta\n" \
               "      - run: echo ${{ steps.v.outputs.version }}\n"
        base = {FLOW: step, "src/ci/meta.py": "import os\nopen(os.environ['GITHUB_OUTPUT'], 'a').write('version=1')\n"}
        self.assertEqual({("CI_PIPELINE/output-never-set", FLOW, 9)}, self.review(base, {"src/ci/meta.py": "print(1)\n"}))
        role = {"site.yml": "- hosts: all\n  roles: [web]\n", "roles/web/defaults/main.yml": "web_title: a\n", "roles/web/templates/a.html": "{{ web_title }}\n",
                "roles/web/tasks/main.yml": "- ansible.builtin.template:\n    src: a.html\n    dest: /a\n"}
        self.assertIn(("ANSIBLE/variable-undefined", "roles/web/templates/a.html", 1),   # the subrule is off by default
                      self.review(role, {"roles/web/templates/a.html": "{{ web_name }}\n"}, REVIEW_ALL_CODES="on", RACCODE_OPS="on"))

    def test_repository_without_commits(self):
        files = {"Dockerfile": "FROM b\nCOPY requirements.txt /\n"}
        self.repository({"a.txt": ""}, files)
        with in_folder(self.root):
            found = files_review.findings_of_branch(str(self.root), {"compose.yml": {1}}, "", False, [])
        self.assertEqual([("copy-missing", 2)], [(finding.sub_rule, finding.line) for finding in found])

    def test_added_line_beside_the_finding(self):
        base = {"web/Dockerfile": "FROM b\nRUN x\n", ".dockerignore": "a\n", "web/docs/a.md": "x\n"}
        self.assertEqual(set(), self.review({**base, "web/Dockerfile": "FROM b\nCOPY docs /d\n"}, {"web/.dockerignore": "*.log\n"}))
        self.assertEqual({("DOCKERFILE/copy-ignored", "web/Dockerfile", 2)},
                         self.review({**base, "web/Dockerfile": "FROM b\nCOPY docs /d\n", "compose.yml": "services:\n  web:\n    build: web\n"},
                                     {"web/.dockerignore": "docs\n"}))

    def test_words_of_the_base_are_read_from_the_base(self):
        """The rule searches for a name with git grep: the base commit still has the line of .env.example."""
        base = {"compose.yml": "services:\n  web:\n    image: a\n    environment:\n      KEY: ${WEB_KEY}\n", ".env.example": "WEB_KEY=\nB=1\n"}
        self.assertEqual({("COMPOSE/variable-not-documented", "compose.yml", 5)},
                         self.review(base, {".env.example": "B=1\n"}, REVIEW_ALL_CODES="on"))
        self.assertEqual(set(), self.review(base, {".env.example": "WEB_KEY=\nB=2\n"}, REVIEW_ALL_CODES="on"))


@contextlib.contextmanager
def in_folder(folder):
    before = os.getcwd()
    os.chdir(folder)
    try:
        yield
    finally:
        os.chdir(before)


class PassedSettings(unittest.TestCase):
    """The order of the places read_setting() asks."""
    def test_the_stronger_one_wins(self):
        places = ("the environment", "the machine", "the project", "the defaults")
        with tempfile.TemporaryDirectory() as folder:
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(folder)
            for left_out in range(5):
                files = {name: Path(folder, name + ".json") for name in ("machine", "defaults")}
                files["machine"].write_text(json.dumps({"REVIEW_DJANGO_DIR": places[1]} if left_out < 2 else {}), encoding="utf-8")
                files["defaults"].write_text(json.dumps({"REVIEW_DJANGO_DIR": places[3]} if left_out < 4 else {}), encoding="utf-8")
                Path(folder, "raccode.toml").write_text('django-dir = "{}"\n'.format(places[2]) if left_out < 3 else "", encoding="utf-8")
                environment = {"REVIEW_DJANGO_DIR": places[0] if left_out < 1 else "", runtime.SETTINGS_FILE_VARIABLE: str(files["machine"]), runtime.DEFAULTS_FILE_VARIABLE: str(files["defaults"])}
                with self.subTest(left_out=left_out), mock.patch.dict(os.environ, environment):
                    self.assertEqual(core.read_setting("REVIEW_DJANGO_DIR", "nothing"), (*places, "nothing")[left_out])
                    is_asked = left_out in (0, 1, 3, 4)   # the script standard runs without a project
                    self.assertEqual(script_standard.read_setting("REVIEW_DJANGO_DIR", "nothing"), (*places, "nothing")[left_out] if is_asked else places[3])

    def test_a_file_that_was_changed_is_read_again(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "a.json")
            with mock.patch.dict(os.environ, {runtime.SETTINGS_FILE_VARIABLE: str(path)}):
                for text, expected in (("{}", {}), ('{"A": "b"}', {"A": "b"}), ("[1, 2]", {}), ('\ufeff{"A": "cc"}', {"A": "cc"})):
                    path.write_text(text, encoding="utf-8")
                    with self.subTest(text=text):
                        self.assertEqual(runtime.passed_file(runtime.SETTINGS_FILE_VARIABLE)[0], expected)


if __name__ == "__main__":
    unittest.main()
