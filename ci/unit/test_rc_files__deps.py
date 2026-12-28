"""files/api.py: the rules of dependencies and versions, by forms "flagged / silent"."""
import json
import unittest

from load_modules import load
from test_rc_files import RuleCase, findings

versions = load("src/raccode/files/versions.py")


def package(**sections):
    return json.dumps(sections, indent=1)


class Versions(unittest.TestCase):
    def test_ranges(self):
        for text, inside, outside in ((">=3.10,<3.13", "3.12", "3.13"), ("^3.10", "3.14", "4.0"), ("~=3.10", "3.12", "4"),
                                      ("==3.11.*", "3.11", "3.12"), (">=3.10,!=3.11.*", "3.12", "3.11"), (">=3.10,!=3.11.4", "3.11.9", "3.11.4"),
                                      (">3.12", "3.12.7", "3.12.0"), ("!=3.11", "3.11.9", "3.11.0")):
            self.assertTrue(versions.overlap([versions.interval(inside)], versions.python_range(text)), text)
            self.assertFalse(versions.overlap([versions.interval(outside)], versions.python_range(text)), text)
        for text, inside, outside in ((">=18 <21", "20", "21"), ("^20.1 || 22.x", "22", "21"), ("18 - 20", "20", "22"),
                                      ("~20.3", "20.3", "20.4"), ("^0.2.3", "0.2.9", "0.3.0")):
            self.assertTrue(versions.overlap([versions.interval(inside)], versions.npm_range(text)), text)
            self.assertFalse(versions.overlap([versions.interval(outside)], versions.npm_range(text)), text)

    def test_end_of_support(self):
        self.assertEqual(("3.8", "2024-10-07"), versions.end_of_support("python", "3.8.1", "2026-01-01"))
        self.assertIsNone(versions.end_of_support("python", "3.8.1", "2024-01-01"))
        self.assertIsNone(versions.end_of_support("python", "3", "2026-01-01"))
        self.assertEqual(("debian", "10"), versions.image_release("debian:buster-slim"))
        self.assertEqual(("", ""), versions.image_release("example/python:3.8"))


class DependencyRules(RuleCase):
    def test_lock_of_npm(self):
        manifest = package(dependencies={"a": "^2.0.0"})
        lock = json.dumps({"lockfileVersion": 3, "packages": {"": {"dependencies": {"a": "^1.0.0"}}, "node_modules/a": {"version": "1.4.2"}}})
        self.flagged("lock-out-of-date", {"package.json": manifest, "package-lock.json": lock}, ("package.json", 3))
        self.flagged("lock-out-of-date", {"package.json": manifest, "package-lock.json": lock.replace('"a": "^1.0.0"', "")}, ("package.json", 3))
        self.silent("lock-out-of-date", {"package.json": manifest, "package-lock.json": lock.replace("^1.0.0", "^2.0.0")})
        # npm ci compares the installed version with the range, not the texts
        self.silent("lock-out-of-date", {"package.json": manifest, "package-lock.json": lock.replace("^1.0.0", "^2.0.1").replace("1.4.2", "2.1.3")})
        self.silent("lock-out-of-date", {"web/fixtures/a/package.json": manifest, "web/fixtures/a/package-lock.json": lock})
        both = package(dependencies={"a": "^2.0.0"}, optionalDependencies={"a": "^1.0.0"})
        self.silent("lock-out-of-date", {"package.json": both, "package-lock.json": lock})

    def test_lock_of_pnpm(self):
        manifest = package(dependencies={"a": "^2.0.0"})
        lock = "importers:\n  .:\n    dependencies:\n      a:\n        specifier: {}\n        version: 1.0.0\n"
        own = "importers:\n  .:\n    configDependencies: {}\n---\n"   # the first document is the packages of pnpm itself
        self.flagged("lock-out-of-date", {"package.json": manifest, "pnpm-lock.yaml": lock.format("^1.0.0")}, ("package.json", 3))
        self.silent("lock-out-of-date", {"package.json": manifest, "pnpm-lock.yaml": own + lock.format("^2.0.0")})
        # before version 6 the ranges are in specifiers, and the section has the installed version
        old = "importers:\n  .:\n    specifiers:\n      a: {}\n    dependencies:\n      a: 2.1.3\n"
        self.silent("lock-out-of-date", {"package.json": manifest, "pnpm-lock.yaml": old.format("^2.0.0")})
        self.flagged("lock-out-of-date", {"package.json": manifest, "pnpm-lock.yaml": old.format("^1.0.0")}, ("package.json", 3))
        self.silent("lock-out-of-date", {"package.json": manifest, "pnpm-lock.yaml": "overrides:\n  a: 1\n" + lock.format("1")})

    def test_two_lock_files(self):
        files = {"package.json": "{}", "package-lock.json": "{}"}
        self.flagged("two-lock-files", {**files, "yarn.lock": ""}, ("package.json", 1))
        self.silent("two-lock-files", {**files, "uv.lock": ""})

    def test_types_of_other_version(self):
        self.flagged("types-of-other-version", {"package.json": package(dependencies={"react": "^19.0.0", "@types/react": "^18.3.0"})},
                     ("package.json", 4))
        self.silent("types-of-other-version", {"package.json": package(dependencies={"react": "^19.0.0", "@types/react": "^19.1.0"})})
        # react-redux 9 has its own types, there are no @types for it
        self.silent("types-of-other-version", {"package.json": package(dependencies={"react-redux": "^9.0.0", "@types/react-redux": "^7.1.0"})})
        # the last types can be older than the library itself
        self.silent("types-of-other-version", {"package.json": package(dependencies={"chai": "^6.0.0", "@types/chai": "^5.0.0"})})
        self.silent("types-of-other-version", {"package.json": package(
            peerDependencies={"react": "^18 || ^19"}, devDependencies={"react": "^19.0.0", "@types/react": "^18.0.0"})})

    def test_vcs_without_revision(self):
        self.flagged("vcs-without-revision", {"requirements.txt": "a @ git+https://github.com/o/a\nb @ git+https://github.com/o/b@main\n"
                                                                  "c @ git+https://github.com/o/c@v1.2\n"},
                     ("requirements.txt", 1), ("requirements.txt", 2))
        self.flagged("vcs-without-revision", {"package.json": package(dependencies={"a": "github:o/a"})}, ("package.json", 3))
        self.silent("vcs-without-revision", {"package.json": package(dependencies={"a": "github:o/a"}), "yarn.lock": ""})
        self.silent("vcs-without-revision", {"requirements.in": "a @ git+https://github.com/o/a\n", "requirements.txt":
                                             "a @ git+https://github.com/o/a@0123456789012345678901234567890123456789\n"})

    def test_one_version_not_pinned(self):
        pinned = "".join(f"p{number}==1.{number}\n" for number in range(12))
        self.flagged("one-version-not-pinned", {"requirements.txt": pinned + "requests>=2\n"}, ("requirements.txt", 13))
        self.silent("one-version-not-pinned", {"requirements.txt": pinned + "p1[extra]\n"})
        self.silent("one-version-not-pinned", {"requirements.txt": "-c constraints.txt\n" + pinned + "requests\n"})
        self.silent("one-version-not-pinned", {"requirements.txt": "".join(f"p{number}>=1\n" for number in range(12))})

    def test_runtime_not_allowed(self):
        dockerfile = "FROM python:{}\nCOPY . .\nRUN pip install .\n"
        manifest = '[project]\nrequires-python = ">=3.12"\n'
        self.flagged("runtime-not-allowed", {"Dockerfile": dockerfile.format("3.11"), "pyproject.toml": manifest}, ("Dockerfile", 1))
        self.silent("runtime-not-allowed", {"Dockerfile": dockerfile.format("3.13"), "pyproject.toml": manifest})
        nested = dockerfile.replace("COPY . .", "COPY backend/ ./")   # the manifest of the image is backend/pyproject.toml
        self.silent("runtime-not-allowed", {"Dockerfile": nested.format("3.11"), "pyproject.toml": manifest, "backend/a.py": ""})
        self.silent("runtime-not-allowed", {"tools/Dockerfile": dockerfile.format("3.11"), "pyproject.toml": manifest})

    def test_image_version_not_tested(self):
        flow = ("on: push\njobs:\n  a:\n    strategy:\n      matrix:\n        v: [{}]\n    steps:\n      - uses: actions/setup-python@v5\n"
                "        with:\n          python-version: ${{{{ matrix.v }}}}\n      - run: pytest\n")
        files = {"Dockerfile": "FROM python:3.14\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\n", "requirements.txt": ""}
        self.flagged("image-version-not-tested", {**files, ".github/workflows/a.yml": flow.format("'3.12', '3.13'")}, ("Dockerfile", 1))
        self.silent("image-version-not-tested", {**files, ".github/workflows/a.yml": flow.format("'3.13', '3.14'")})
        jobs = ("on: push\njobs:\n  lint:\n    steps:\n      - uses: actions/setup-python@v5\n        with: {{python-version: '3.12'}}\n"
                "      - run: ruff check\n  test:\n    steps:\n{}      - run: pytest\n")
        by_file = "      - uses: actions/setup-python@v5\n        with: {python-version-file: .python-version}\n"
        for setup, version in ((by_file, "3.14"), ("", "3.12")):   # in the second one the version of the job with tests is not known
            self.silent("image-version-not-tested", {**files, ".python-version": version, ".github/workflows/a.yml": jobs.format(setup)})
        self.flagged("image-version-not-tested", {**files, ".python-version": "3.12", ".github/workflows/a.yml": jobs.format(by_file)},
                     ("Dockerfile", 1))

    def test_two_libraries_one_job(self):
        files = {"web/package.json": package(dependencies={"moment": "^2.0.0", "dayjs": "^1.0.0"}), "web/a.js": "import dayjs from 'dayjs'\n",
                 "web/b.js": "import dayjs from 'dayjs'\n"}
        self.flagged("two-libraries-one-job", {**files, "web/c.ts": "const moment = require('moment')\n"}, ("web/package.json", 3))
        self.silent("two-libraries-one-job", {**files, "other/c.ts": "const moment = require('moment')\n"})
        for path in ("web/src/__stories__/c.ts", "web/c.stories.ts", "web/tests/c.ts"):   # they only show or check
            self.silent("two-libraries-one-job", {**files, path: "const moment = require('moment')\n"})

    def test_end_of_support(self):
        self.flagged("end-of-support", {"compose.yml": "services:\n  db:\n    image: postgres:11\n"}, ("compose.yml", 3))
        self.silent("end-of-support", {"compose.yml": "services:\n  db:\n    image: postgres:99\n"})
        # a stage from which only files are taken: its system does not get into the image, but an old language builds the product
        part = "FROM {} AS one\nRUN x\nFROM python:3.99\nCOPY --from=one /a /a\n"
        self.silent("end-of-support", {"Dockerfile": part.format("alpine:3.12")})
        self.flagged("end-of-support", {"Dockerfile": part.format("node:12")}, ("Dockerfile", 1))
        self.flagged("end-of-support", {"Dockerfile": part.format("alpine:3.12") + "FROM one\n"}, ("Dockerfile", 1))
        for source, is_found in (("/", True), ("/usr", True), ("/fonts", False)):   # the whole system or only files
            text = f"FROM alpine:3.12 AS root\nRUN x\nFROM scratch\nCOPY --from=root {source} /\n"
            self.assertEqual([("end-of-support", "Dockerfile", 1)] if is_found else [], findings({"Dockerfile": text}, "end-of-support"), source)
        # the build can give the version
        build = {"Dockerfile": "ARG V=11\nFROM postgres:$V\n"}
        self.flagged("end-of-support", build, ("Dockerfile", 2))
        compose = "services:\n  db:\n    build:\n      context: .\n      args: {}\n"
        # compose gives the version, but the default value stayed old: the place is the ARG line
        self.flagged("end-of-support", {**build, "compose.yml": compose.format("{V: 18}")}, ("Dockerfile", 1))
        self.silent("end-of-support", {"Dockerfile": "ARG V=18\nFROM postgres:$V\n", "compose.yml": compose.format("{V: 18}")})
        for given in ("{V: 12}", "[V=12]"):   # the build itself gives the old version
            self.flagged("end-of-support", {"Dockerfile": "ARG V=18\nFROM postgres:$V\n", "compose.yml": compose.format(given)}, ("compose.yml", 5))
        self.silent("end-of-support", {"tests/compose.yml": "services:\n  db:\n    image: postgres:11\n"})

    def test_tool_version_differs(self):
        text = '[project]\nrequires-python = ">=3.12"\n[tool.ruff]\ntarget-version = "{}"\n'
        self.flagged("tool-version-differs", {"pyproject.toml": text.format("py313")}, ("pyproject.toml", 4))
        self.silent("tool-version-differs", {"pyproject.toml": text.format("py312")})


if __name__ == "__main__":
    unittest.main()
