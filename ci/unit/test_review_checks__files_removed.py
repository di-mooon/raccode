"""A part of test_review_checks__files.py: files and lines that the branch touched or removed."""
import unittest
from test_review_checks__files import BranchCase, FLOW


PROXY = {
    "compose.yml": "services:\n  web:\n    build: .\n  proxy:\n    image: nginx:1.29\n    volumes: ['./nginx.conf:/etc/nginx/conf.d/default.conf']\n",
    "nginx.conf": "server {\n  location / { proxy_pass http://web:8000; }\n}\n", "Dockerfile": "FROM python:3.13\nCMD [\"gunicorn\", \"app\"]\n"}


class RemovedByTheBranch(BranchCase):
    def test_related_file_changed(self):
        renamed = {"compose.yml": PROXY["compose.yml"].replace("  web:", "  api:")}
        self.assertEqual(set(), self.review(PROXY, {"nginx.conf": PROXY["nginx.conf"] + "\n"}))
        found = {("COMPOSE/proxy-target-unknown", "nginx.conf", 2)}
        self.assertEqual(found, self.review(PROXY, renamed))
        old = {**PROXY, **renamed}   # the difference was there before: it is shown when the branch edits the file with which the line is compared
        self.assertEqual(found, self.review(old, {"compose.yml": old["compose.yml"] + "# x\n"}))
        self.assertEqual(set(), self.review(old, {"Dockerfile": old["Dockerfile"] + "# x\n"}))

    def test_deleted_file(self):
        base = {"Dockerfile": "FROM b\nCOPY requirements.txt /\n", "requirements.txt": "a==1\n", "ci/a.sh": "echo 1\n",
                FLOW: "on: push\njobs:\n  a:\n    steps:\n      - run: bash ci/a.sh\n"}
        self.assertEqual({("DOCKERFILE/copy-missing", "Dockerfile", 2), ("CI_PIPELINE/path-missing", FLOW, 5)},
                         self.review(base, {"requirements.txt": None, "ci/a.sh": None}))

    def test_deleted_python_file(self):
        base = {FLOW: "on: push\njobs:\n  a:\n    steps:\n      - run: python tools/a.py\n", "tools/a.py": "x = 1\n", "tools/b.py": "y = 1\n"}
        self.assertEqual({("CI_PIPELINE/path-missing", FLOW, 5)}, self.review(base, {"tools/a.py": None}))

    def test_changed_program_a_config_names(self):
        """The branch edits only Python, and this program wrote the output of the step; a program that nobody names is not looked for."""
        step = "on: push\njobs:\n  a:\n    steps:\n      - id: v\n        run: |\n          echo a=1 >> \"$GITHUB_OUTPUT\"\n          python tools/v.py\n" \
               "      - run: echo ${{ steps.v.outputs.version }}\n"
        base = {FLOW: step, "tools/v.py": "import os\nopen(os.environ['GITHUB_OUTPUT'], 'a').write('version=1')\n", "tools/w.py": ""}
        self.assertEqual({("CI_PIPELINE/output-never-set", FLOW, 9)}, self.review(base, {"tools/v.py": "print(1)\n"}))
        self.assertEqual(set(), self.review(base, {"tools/w.py": "print(1)\n"}))

    def test_removed_line_of_gitignore(self):
        base = {"Dockerfile": "FROM b\nCOPY settings.toml /app\n", ".gitignore": "settings.toml\nx\n", "web/.gitignore": "y\n"}
        found = {("DOCKERFILE/copy-missing", "Dockerfile", 2)}
        self.assertEqual(found, self.review(base, {".gitignore": "x\n"}))
        self.assertEqual(set(), self.review(base, {".gitignore": "settings.toml\nz\n"}))
        self.assertEqual(set(), self.review({**base, ".gitignore": "x\n"}, {"web/.gitignore": "z\n"}))   # the finding was there before

    def test_program_stopped_making_the_file(self):
        """Only a document names the program, but compose waits for the file that it made."""
        base = {"compose.yml": "services:\n  web:\n    image: a\n    volumes: ['./site.conf:/site.conf']\n", "gen.py": "open('site.conf', 'w')\n"}
        self.assertEqual({("COMPOSE/mount-missing", "compose.yml", 4)}, self.review(base, {"gen.py": "open('other.conf', 'w')\n"}))

    def test_removed_line(self):
        base = {"Dockerfile": "FROM b\nARG RELEASE\nRUN echo $RELEASE\n"}
        self.assertEqual(set(), self.review(base, {"a.txt": "x\n"}))
        moved = {"Dockerfile": "ARG RELEASE\nFROM b\nRUN echo $RELEASE\n"}
        self.assertEqual({("DOCKERFILE/argument-not-declared", "Dockerfile", 3)}, self.review(base, moved))


if __name__ == "__main__":
    unittest.main()
