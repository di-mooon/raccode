"""Forms of CI_PIPELINE sub-rules: data for ci/unit/test_review_checks__forms.py. Workflows, .gitlab-ci.yml, a Makefile and
the scripts of package.json against the files of the repository."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code files", defaults=({},))   # files: the base commit
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
FLOW = ".github/workflows/a.yml"
LAB = ".gitlab-ci.yml"
JOB = "on: {}\njobs:\n  one:\n    runs-on: ubuntu-latest\n    steps:\n{}"
RUN = "      - run: {}\n"
UPLOAD = ("on: push\njobs:\n  make:\n    steps:\n      - uses: actions/upload-artifact@v4\n        with:\n          name: dist\n"
          "  ship:\n    needs: [{}]\n    steps:\n      - uses: actions/download-artifact@v4\n        with:\n          name: {}\n")
OUTPUT = "      - id: v\n        run: echo \"tag=1\" >> \"$GITHUB_OUTPUT\"\n      - run: echo ${{{{ steps.v.outputs.{} }}}}\n"
CACHE = "      - uses: actions/cache@v4\n        with:\n          path: x\n          key: a-${{{{ hashFiles('{}') }}}}\n"
CHANGES = "a:\n  script: [make]\n  rules:\n    - changes: ['{}']{}\n"
INPUT = "on:\n  workflow_call:\n    inputs:\n      tag:{}\n        type: string\njobs:\n  a:\n    steps:\n      - run: {}\n"
GROUP = ("on: [push, pull_request]\nconcurrency:\n  group: ci-${{{{ {} }}}}{}\n  cancel-in-progress: true\n"
         "jobs:\n  a:\n    steps:\n      - run: x\n")
MAKE = {"Makefile": "build:\n\techo\n", "package.json": '{"scripts": {"build": "x"}}'}
DEEP = {"src/a.ts": "", "src/deep/b.ts": "", "src/deep/er/c.ts": ""}

FORMS = [
    Form("CI_PIPELINE/path-missing", "naming: a script that is somewhere else", FLAGGED,
         {FLOW: JOB.format("push", RUN.format("python scripts/a.py  # <-"))}, {"tools/a.py": "x = 1\n"}),
    Form("CI_PIPELINE/path-missing", "naming: a script a Makefile runs", FLAGGED,
         {"Makefile": "clean:\n\t./clean.sh  # <-\n"}, {"tools/clean.sh": "true\n"}),
    Form("CI_PIPELINE/path-missing", "naming: the file is there; after cd", NOT_FLAGGED,
         {FLOW: JOB.format("push", RUN.format("python tools/a.py") + RUN.format("cd tools && python a.py"))}, {"tools/a.py": "x = 1\n"}),
    Form("CI_PIPELINE/path-missing", "binding: a build and an earlier step make it", NOT_FLAGGED,
         {FLOW: JOB.format("push", RUN.format("node dist/index.js") + RUN.format("curl -o get.sh https://example.org/get.sh") + RUN.format("bash get.sh"))},
         {"tools/a.py": "x = 1\n"}),
    Form("CI_PIPELINE/path-missing", "binding: python -c and pip-compile write it, a variable tests it", NOT_FLAGGED,
         {FLOW: JOB.format("push", RUN.format("python -c \"open('made.py', 'w')\"") + RUN.format("python made.py") + RUN.format("pip-compile base.in")
                           + RUN.format("pip install -r base.txt") + "      - run: |\n          F=c.sh\n          if [ -f \"$F\" ]; then bash c.sh; fi\n")},
         {"base.in": "a\n"}),
    Form("CI_PIPELINE/hash-of-nothing", "binding: a lock command and an artifact bring the files", NOT_FLAGGED,
         {FLOW: JOB.format("push", RUN.format("uv lock") + CACHE.format("uv.lock") + "      - uses: actions/download-artifact@v4\n        with:\n"
                           "          name: meta\n          path: meta\n" + CACHE.format("meta/lock.json"))}, {"pyproject.toml": "[project]\n"}),
    Form("CI_PIPELINE/file-missing", "binding: an artifact brings the action", NOT_FLAGGED,
         {FLOW: JOB.format("push", "      - uses: actions/download-artifact@v4\n        with:\n          name: act\n          path: act\n      - uses: ./act\n")}),
    Form("CI_PIPELINE/output-never-set", "binding: a module and a program of a package can write it", NOT_FLAGGED,
         {FLOW: JOB.format("push", "      - id: v\n        run: |\n          echo a=1 >> \"$GITHUB_OUTPUT\"\n          python -m ci.version\n"
                           "      - run: echo ${{ steps.v.outputs.version }}\n      - id: w\n        run: |\n          echo a=1 >> \"$GITHUB_OUTPUT\"\n"
                           "          npx release-info\n      - run: echo ${{ steps.w.outputs.version }}\n")},
         {"ci/version.py": "import os\nopen(os.environ['GITHUB_OUTPUT'], 'a')\n"}),
    Form("CI_PIPELINE/variable-of-other-step", "binding: a script writes GITHUB_ENV, the container has it", NOT_FLAGGED,
         {FLOW: "on: push\njobs:\n  a:\n    container:\n      image: b\n      env:\n        LIMIT: 1\n    steps:\n      - run: WAIT=3; LIMIT=2; bash s.sh\n"
                "      - run: sleep $WAIT; echo $LIMIT\n"}, {"s.sh": "set -e\necho WAIT=3 >> $GITHUB_ENV\n"}),
    Form("CI_PIPELINE/input-not-used", "iteration: a program reads all inputs of the event", NOT_FLAGGED,
         {FLOW: INPUT.format("", "python t.py")}, {"t.py": "import json, os\nevent = json.load(open(os.environ['GITHUB_EVENT_PATH']))\nfor name, value in event['inputs'].items():\n    print(name, value)\n"}),
    Form("CI_PIPELINE/path-missing", "js: the scripts of package.json have a sub-rule of their own", NOT_FLAGGED,
         {"package.json": '{\n  "scripts": {\n    "reset": "node ./scripts/reset.js"\n  }\n}\n'}, {"tools/reset.js": ""}),
    Form("CI_PIPELINE/package-path-missing", "naming: a file that is somewhere else", FLAGGED,
         {"package.json": '{\n  "scripts": {\n    "reset": "node ./scripts/reset.js"  // <-\n  }\n}\n'}, {"tools/reset.js": ""}),
    Form("CI_PIPELINE/package-path-missing", "naming: it is there", NOT_FLAGGED,
         {"package.json": '{\n  "scripts": {\n    "reset": "node ./tools/reset.js"\n  }\n}\n'}, {"tools/reset.js": ""}),
    Form("CI_PIPELINE/path-filter-dead", "naming: a folder that has another name now", FLAGGED,
         {FLOW: "on:\n  push:\n    paths: ['server/**']  # <-\njobs:\n  a:\n    steps:\n      - run: 'true'\n"}, {"backend/a.py": ""}),
    Form("CI_PIPELINE/path-filter-dead", "strings: GitLab reads ** without a / after it as one level", FLAGGED,
         {LAB: CHANGES.format("api/**", "  # <-")}, {"api/a.py": "", "api/deep/b.py": "", "Makefile": "all:\n\ttrue\n"}),
    Form("CI_PIPELINE/path-filter-dead", "naming: the folder is there", NOT_FLAGGED,
         {FLOW: "on:\n  push:\n    paths: ['backend/**']\njobs:\n  a:\n    steps:\n      - run: 'true'\n", LAB: CHANGES.format("backend/**/*", "")},
         {"backend/a.py": "", "Makefile": "all:\n\ttrue\n"}),
    Form("CI_PIPELINE/path-filter-dead", "strings: a pattern with a variable", NOT_FLAGGED, {LAB: CHANGES.format("$DIR/**/*", "")},
         {"api/a.py": "", "Makefile": "all:\n\ttrue\n"}),
    Form("CI_PIPELINE/hash-of-nothing", "naming: the lock file of another manager", FLAGGED,
         {FLOW: JOB.format("push", CACHE.format("**/poetry.lock").rstrip("\n") + "  # <-\n")}, {"uv.lock": ""}),
    Form("CI_PIPELINE/hash-of-nothing", "naming: the lock file is there", NOT_FLAGGED, {FLOW: JOB.format("push", CACHE.format("**/uv.lock"))},
         {"uv.lock": ""}),
    Form("CI_PIPELINE/file-missing", "arguments: a file and a local action that are not there", FLAGGED,
         {FLOW: JOB.format("push", "      - uses: actions/setup-python@v5\n        with:\n          python-version-file: .python-version  # <-\n"
                                   "      - uses: ./.github/actions/node  # <-\n")}, {"pyproject.toml": "[project]\n"}),
    Form("CI_PIPELINE/file-missing", "arguments: both are there", NOT_FLAGGED,
         {FLOW: JOB.format("push", "      - uses: actions/setup-python@v5\n        with:\n          python-version-file: .python-version\n"
                                   "      - uses: ./.github/actions/node\n")},
         {".python-version": "3.13\n", ".github/actions/node/action.yml": "runs:\n  using: composite\n  steps: []\n"}),
    Form("CI_PIPELINE/artifact-unknown", "naming: another name than the upload", FLAGGED, {FLOW: UPLOAD.format("make", "build  # <-")}),
    Form("CI_PIPELINE/artifact-unknown", "naming: the name of the upload", NOT_FLAGGED, {FLOW: UPLOAD.format("make", "dist")}),
    Form("CI_PIPELINE/artifact-unknown", "arguments: an artifact of another run", NOT_FLAGGED,
         {FLOW: UPLOAD.format("make", "build") + "          run-id: 1\n"}),
    Form("CI_PIPELINE/artifact-without-needs", "binding: no needs", FLAGGED, {FLOW: UPLOAD.format("", "dist  # <-")}),
    Form("CI_PIPELINE/artifact-without-needs", "binding: needs names the job", NOT_FLAGGED, {FLOW: UPLOAD.format("make", "dist")}),
    Form("CI_PIPELINE/output-never-set", "naming: the step writes another name", FLAGGED,
         {FLOW: JOB.format("push", OUTPUT.format("version").rstrip("\n") + "  # <-\n")}),
    Form("CI_PIPELINE/output-never-set", "naming: the step writes it", NOT_FLAGGED, {FLOW: JOB.format("push", OUTPUT.format("tag"))}),
    Form("CI_PIPELINE/output-never-set", "binding: a program may write it", NOT_FLAGGED,
         {FLOW: JOB.format("push", "      - id: v\n        run: semantic-release\n      - run: echo ${{ steps.v.outputs.version }}\n")}),
    Form("CI_PIPELINE/variable-of-other-step", "binding: set in an earlier step", FLAGGED,
         {FLOW: JOB.format("push", RUN.format("WAIT=30") + RUN.format("sleep $WAIT  # <-"))}),
    Form("CI_PIPELINE/variable-of-other-step", "binding: GITHUB_ENV, the same step", NOT_FLAGGED,
         {FLOW: JOB.format("push", RUN.format("WAIT=1; echo \"WAIT=$WAIT\" >> $GITHUB_ENV") + RUN.format("sleep $WAIT"))}),
    Form("CI_PIPELINE/input-not-used", "naming: nothing reads the input", FLAGGED, {FLOW: INPUT.format("  # <-", "make")}),
    Form("CI_PIPELINE/input-not-used", "naming: inputs.tag, all inputs at once", NOT_FLAGGED,
         {FLOW: INPUT.format("", "echo ${{ inputs.tag }}"), ".github/workflows/b.yml": INPUT.format("", "echo '${{ toJSON(inputs) }}'")}),
    Form("CI_PIPELINE/make-target-missing", "naming: no such target", FLAGGED, {FLOW: JOB.format("push", RUN.format("make lint  # <-"))}, MAKE),
    Form("CI_PIPELINE/make-target-missing", "naming: the target is there", NOT_FLAGGED, {FLOW: JOB.format("push", RUN.format("make build"))}, MAKE),
    Form("CI_PIPELINE/make-target-missing", "binding: the Makefile includes another one", NOT_FLAGGED,
         {FLOW: JOB.format("push", RUN.format("make lint"))}, {"Makefile": "include common.mk\nbuild:\n\techo\n"}),
    Form("CI_PIPELINE/script-missing", "naming: no such script", FLAGGED, {FLOW: JOB.format("push", RUN.format("npm run lint  # <-"))}, MAKE),
    Form("CI_PIPELINE/script-missing", "naming: the script is there; npm has it itself", NOT_FLAGGED,
         {FLOW: JOB.format("push", RUN.format("npm run build") + RUN.format("npm run env"))}, MAKE),
    Form("CI_PIPELINE/glob-one-level", "strings: ** without quotes", FLAGGED,
         {"package.json": '{\n  "scripts": {\n    "f": "prettier src/**/*.ts"  // <-\n  }\n}\n'}, DEEP),
    Form("CI_PIPELINE/glob-one-level", "strings: in quotes", NOT_FLAGGED,
         {"package.json": '{\n  "scripts": {\n    "f": "prettier \'src/**/*.ts\'"\n  }\n}\n'}, DEEP),
    Form("CI_PIPELINE/context-always-empty", "naming: head_ref on push", FLAGGED,
         {FLOW: JOB.format("push", RUN.format("echo ${{ github.head_ref }}  # <-"))}),
    Form("CI_PIPELINE/context-always-empty", "arguments: another value after ||; a pull request starts it too", NOT_FLAGGED,
         {FLOW: JOB.format("push", RUN.format("echo ${{ github.head_ref || github.ref_name }}")),
          ".github/workflows/b.yml": JOB.format("[push, pull_request]", RUN.format("echo ${{ github.head_ref }}"))}),
    Form("CI_PIPELINE/concurrency-group-empty", "naming: head_ref with pushes", FLAGGED, {FLOW: GROUP.format("github.head_ref", "  # <-")}),
    Form("CI_PIPELINE/concurrency-group-empty", "arguments: another value after ||", NOT_FLAGGED,
         {FLOW: GROUP.format("github.head_ref || github.run_id", "")}),

    Form("CI_PIPELINE/file-missing", "naming: a function has the name of the folder", FLAGGED,
         {FLOW: JOB.format("push", "      - uses: actions/checkout@v4\n      - uses: ./.github/actions/setup  # <-\n"),
          "setup.py": "from setuptools import setup\nsetup(name='a')\n", "build.sh": "set -e\nmkdir -p setup\n"}),
    Form("CI_PIPELINE/output-never-set", "wrapping: a program of a package only prints the value", FLAGGED,
         {FLOW: JOB.format("push", "      - id: v\n        run: |\n          uv sync\n          echo \"version=$(npx semver 1.2.3)\" >> \"$GITHUB_OUTPUT\"\n"
                                   "      - run: echo ${{ steps.v.outputs.tag }}  # <-\n")}),
    Form("CI_PIPELINE/output-never-set", "wrapping: a program of a package can write it", NOT_FLAGGED,
         {FLOW: JOB.format("push", "      - id: v\n        run: |\n          npx semantic-release\n          echo \"version=1\" >> \"$GITHUB_OUTPUT\"\n"
                                   "      - run: echo ${{ steps.v.outputs.tag }}\n")}),
    Form("CI_PIPELINE/variable-of-other-step", "binding: a program the job does not start hands it over", FLAGGED,
         {FLOW: JOB.format("push", "      - run: TAG=1\n      - run: echo $TAG  # <-\n"), "docs/ci.md": "TAG goes through GITHUB_ENV\n",
          "env.sh": "set -e\necho \"TAG=1\" >> \"$GITHUB_ENV\"\n"}),
    Form("CI_PIPELINE/variable-of-other-step", "binding: a script the job starts hands it over", NOT_FLAGGED,
         {FLOW: JOB.format("push", "      - run: |\n          TAG=1\n          bash env.sh\n      - run: echo $TAG\n"),
          "env.sh": "set -e\necho \"TAG=1\" >> \"$GITHUB_ENV\"\n"}),
    Form("CI_PIPELINE/hash-of-nothing", "binding: a copy in another folder, a program that reads it", FLAGGED,
         {FLOW: JOB.format("push", CACHE.format("package-lock.json").rstrip("\n") + "  # <-\n"), "a.sh": "set -e\ncp package.json package-lock.json dist/\n",
          "b.sh": "set -e\npython -c \"print(open('package-lock.json').read())\"\n"}),
    Form("CI_PIPELINE/path-missing", "strings: a test that stops the job, a test of another step", FLAGGED,
         {FLOW: JOB.format("push", "      - if: hashFiles('b.py') != ''\n        run: echo\n      - run: |\n          test -f a.py || exit 1\n"
                                   "          python a.py  # <-\n      - run: python b.py  # <-\n"), "c.py": ""}),
]

# the axes are ways to write one thing in a program; the files here are configuration and shell commands
NO_PROGRAM = {
    "naming": "n/a: the rule compares values, not names", "receiver": "n/a: no objects and methods",
    "arguments": "n/a: the rule reads no options", "iteration": "n/a: nothing is repeated",
    "binding": "n/a: one place gives the value", "strings": "n/a: a value is written in one way only",
    "wrapping": "n/a: no functions around it", "async": "n/a: no async", "py2": "n/a: not Python", "js": "n/a: not JavaScript",
}
AXES = {
    "CI_PIPELINE/path-missing": NO_PROGRAM,
    "CI_PIPELINE/package-path-missing": NO_PROGRAM,
    "CI_PIPELINE/path-filter-dead": NO_PROGRAM,
    "CI_PIPELINE/hash-of-nothing": NO_PROGRAM,
    "CI_PIPELINE/file-missing": NO_PROGRAM,
    "CI_PIPELINE/artifact-unknown": NO_PROGRAM,
    "CI_PIPELINE/artifact-without-needs": NO_PROGRAM,
    "CI_PIPELINE/output-never-set": NO_PROGRAM,
    "CI_PIPELINE/variable-of-other-step": NO_PROGRAM,
    "CI_PIPELINE/input-not-used": NO_PROGRAM,
    "CI_PIPELINE/make-target-missing": NO_PROGRAM,
    "CI_PIPELINE/script-missing": NO_PROGRAM,
    "CI_PIPELINE/glob-one-level": NO_PROGRAM,
    "CI_PIPELINE/context-always-empty": NO_PROGRAM,
    "CI_PIPELINE/concurrency-group-empty": NO_PROGRAM,
}
