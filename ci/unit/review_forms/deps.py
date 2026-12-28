"""Forms of DEPS sub-rules: data for ci/unit/test_review_checks__forms.py. Versions of the image, CI, the manifests and the
lock files against each other."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code files", defaults=({},))   # files: the base commit
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
IMAGE = "FROM python:{}{}\nCOPY . .\nRUN pip install .\n"
PROJECT = {"pyproject.toml": '[project]\nname = "a"\nrequires-python = ">=3.12"\n'}
RUFF = '[project]\nname = "a"\nrequires-python = ">=3.12"\n[tool.ruff]\ntarget-version = "{}"{}\n'
TESTS = ("on: push\njobs:\n  test:\n    strategy:\n      matrix:\n        v: [{}]\n    steps:\n      - uses: actions/setup-python@v5\n"
         "        with:\n          python-version: ${{{{ matrix.v }}}}\n      - run: pytest\n")
PINNED = "".join(f"p{number}==1.{number}\n" for number in range(12))
MANIFEST = '{{\n  "dependencies": {{\n    "a": "{}"{}\n  }}\n}}\n'
LOCK = '{"lockfileVersion": 3, "packages": {"": {"dependencies": {"a": "%s"}}, "node_modules/a": {"version": "%s"}}}'
REACT = '{{\n  "dependencies": {{\n    "react": "^19.0.0",\n    "@types/react": "^{}.0.0"{}\n  }}\n}}\n'
DATES = {"web/a.js": "import dayjs from 'dayjs'\n", "web/b.js": "import dayjs from 'dayjs'\n"}
BOTH = '{\n  "dependencies": {\n    "moment": "^2.0.0",%s\n    "dayjs": "^1.0.0"\n  }\n}\n'

FORMS = [
    Form("DEPS/end-of-support", "naming: an image without fixes", FLAGGED,
         {"compose.yml": "services:\n  db:\n    image: postgres:11  # <-\n"}),
    Form("DEPS/end-of-support", "naming: the base of the image that ships", FLAGGED, {"Dockerfile": IMAGE.format("3.8-slim", "  # <-")}),
    Form("DEPS/end-of-support", "naming: a release with fixes", NOT_FLAGGED, {"compose.yml": "services:\n  db:\n    image: postgres:99\n"}),
    Form("DEPS/end-of-support", "binding: a stage only files are taken from", NOT_FLAGGED,
         {"Dockerfile": "FROM alpine:3.12 AS one\nRUN x\nFROM python:3.99\nCOPY --from=one /a /a\n"}),
    Form("DEPS/runtime-not-allowed", "arguments: a version below requires-python", FLAGGED, {"Dockerfile": IMAGE.format("3.11", "  # <-")}, PROJECT),
    Form("DEPS/runtime-not-allowed", "arguments: an allowed version", NOT_FLAGGED, {"Dockerfile": IMAGE.format("3.13", "")}, PROJECT),
    Form("DEPS/image-version-not-tested", "binding: CI has two other versions", FLAGGED,
         {"Dockerfile": "FROM python:3.14  # <-\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\n"},
         {"requirements.txt": "", ".github/workflows/a.yml": TESTS.format("'3.12', '3.13'")}),
    Form("DEPS/image-version-not-tested", "binding: one of them is the version of the image", NOT_FLAGGED,
         {"Dockerfile": "FROM python:3.14\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\n"},
         {"requirements.txt": "", ".github/workflows/a.yml": TESTS.format("'3.13', '3.14'")}),
    Form("DEPS/tool-version-differs", "arguments: ruff starts later", FLAGGED, {"pyproject.toml": RUFF.format("py313", "  # <-")}),
    Form("DEPS/tool-version-differs", "arguments: the same version", NOT_FLAGGED, {"pyproject.toml": RUFF.format("py312", "")}),
    Form("DEPS/one-version-not-pinned", "arguments: one range among exact versions", FLAGGED, {"requirements.txt": PINNED + "requests>=2  # <-\n"}),
    Form("DEPS/one-version-not-pinned", "arguments: ranges only; a file of constraints", NOT_FLAGGED,
         {"requirements.txt": "a>=1\nb>=2\nc>=3\n", "dev/requirements.txt": "-c constraints.txt\n" + PINNED + "requests\n"}),
    Form("DEPS/vcs-without-revision", "strings: a branch", FLAGGED, {"requirements.txt": "b @ git+https://github.com/o/b@main  # <-\n"}),
    Form("DEPS/vcs-without-revision", "strings: a tag", NOT_FLAGGED, {"requirements.txt": "c @ git+https://github.com/o/c@v1.2\n"}),
    Form("DEPS/lock-out-of-date", "arguments: the lock file has an older version", FLAGGED,
         {"package.json": MANIFEST.format("^2.0.0", "  // <-")}, {"package-lock.json": LOCK % ("^1.0.0", "1.4.2")}),
    Form("DEPS/lock-out-of-date", "arguments: the lock file fits", NOT_FLAGGED,
         {"package.json": MANIFEST.format("^2.0.0", "")}, {"package-lock.json": LOCK % ("^2.0.0", "2.4.2")}),
    Form("DEPS/two-lock-files", "naming: npm and yarn", FLAGGED, {"package.json": "{}  // <-", "yarn.lock": ""}, {"package-lock.json": "{}"}),
    Form("DEPS/two-lock-files", "naming: npm and uv", NOT_FLAGGED, {"package.json": "{}", "uv.lock": ""}, {"package-lock.json": "{}"}),
    Form("DEPS/types-of-other-version", "arguments: another major version", FLAGGED, {"package.json": REACT.format(18, "  // <-")}),
    Form("DEPS/types-of-other-version", "arguments: the same major version", NOT_FLAGGED, {"package.json": REACT.format(19, "")}),
    Form("DEPS/two-libraries-one-job", "binding: the code imports both", FLAGGED,
         {"web/package.json": BOTH % "  // <-", "web/c.ts": "const moment = require('moment')\n"}, DATES),
    Form("DEPS/two-libraries-one-job", "binding: the code imports one of them", NOT_FLAGGED, {"web/package.json": BOTH % ""}, DATES),
]

# the axes are ways to write one thing in a program; the files here are configuration and shell commands
NO_PROGRAM = {
    "naming": "n/a: the rule compares values, not names", "receiver": "n/a: no objects and methods",
    "arguments": "n/a: the rule reads no options", "iteration": "n/a: nothing is repeated",
    "binding": "n/a: one place gives the value", "strings": "n/a: a value is written in one way only",
    "wrapping": "n/a: no functions around it", "async": "n/a: no async", "py2": "n/a: not Python", "js": "n/a: not JavaScript",
}
AXES = {
    "DEPS/end-of-support": NO_PROGRAM,
    "DEPS/runtime-not-allowed": NO_PROGRAM,
    "DEPS/image-version-not-tested": NO_PROGRAM,
    "DEPS/tool-version-differs": NO_PROGRAM,
    "DEPS/one-version-not-pinned": NO_PROGRAM,
    "DEPS/vcs-without-revision": NO_PROGRAM,
    "DEPS/lock-out-of-date": NO_PROGRAM,
    "DEPS/two-lock-files": NO_PROGRAM,
    "DEPS/types-of-other-version": NO_PROGRAM,
    "DEPS/two-libraries-one-job": NO_PROGRAM,
}
