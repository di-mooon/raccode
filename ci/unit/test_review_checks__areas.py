"""The rules of src/raccode/data/ops-rules.json: without RACCODE_OPS=on nothing the package prints and no page names them, and their files are read
like files of a language the package does not know. Their numbers are taken for good."""
import contextlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import load_modules
from load_modules import REPO, ops_rules, package_source
from raccode import core

WORDS = re.compile(r"(?i:powershell|pwsh|ansible|playbook|\.ps1)|\bPS_|RACCODE_OPS")
CATALOG = REPO / "src" / "raccode" / "data" / "review-rules-catalog.json"
SCRIPT = """param($Name)
. $PSScriptRoot/shared.ps1
$items = @()
foreach ($one in 1..5) { $items += $one }
$password = 'Kq8-vv21-Zx'
Invoke-WebRequest http://shop.example/a.exe -OutFile a.exe
Remove-Item -Recurse "$Name\\cache"
function Get-FreeSpace {
    param([string]$ComputerName, [string]$Drive = 'C:')
    $disk = Get-CimInstance Win32_LogicalDisk -ComputerName $ComputerName -Filter "DeviceID='$Drive'"
    if (-not $disk) { throw "no disk $Drive on $ComputerName" }
    $free = [math]::Round($disk.FreeSpace / 1GB, 1)
    [pscustomobject]@{ Computer = $ComputerName; Drive = $Drive; FreeGB = $free }
}
Get-FreeSpace $Name
"""
PLAY = """- hosts: all
  tasks:
    - name: a
      ansible.builtin.uri:
        url: https://shop.example/a
        validate_certs: false
        url_password: Kq8-vv21-Zx
      notify: restart shop
    - ansible.builtin.template:
        src: shop.conf.j2
        dest: /etc/shop.conf
"""
FILES = {"tools/one.ps1": SCRIPT, "tools/two.ps1": SCRIPT.replace("$Name", "$Folder"), "playbooks/site.yml": PLAY,
         "roles/web/tasks/main.yml": "- ansible.builtin.reboot:\n  when: {{ now }}\n b: 1\n", "roles/web/handlers/main.yml": "- name: \xe9\n".encode("latin-1"),
         "requirements.yml": "collections:\n  - community.general\n"}
BASE = {"shop/__init__.py": "", "shop/prices.py": "def add_tax(price):\n    return price * 1.2\n\n\nprint(add_tax(1))\n"}
LINTER = "#!/bin/sh\necho \"$@\" >> \"$LINTER_CALLS\"\necho 'playbooks/site.yml:2: fqcn[action]: use the full name'\n"


class Repository:
    """A branch with these files on top of BASE; path_of names a file of the branch in this repository."""

    def __init__(self, folder, files, path_of=str):
        self.folder, self.root = Path(folder), Path(folder, "shop")
        self.write(BASE)
        self.git("init", "-q", "-b", "main")
        self.commit()
        self.git("checkout", "-q", "-b", "work")
        self.write({path_of(name): text for name, text in files.items()})
        self.commit()
        linter = self.folder / "bin" / "ansible-lint"
        linter.parent.mkdir()
        linter.write_text(LINTER, encoding="utf-8")
        linter.chmod(0o755)

    def write(self, files):
        for name, text in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@b.c", "-c", "commit.gpgsign=false", *arguments], cwd=self.root, check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "a")

    def linter_calls(self):
        calls = self.folder / "calls"
        return calls.read_text(encoding="utf-8") if calls.is_file() else ""

    def run(self, *arguments, module="raccode", **settings):
        """(exit code, output) of the package as a person starts it."""
        environment = {name: value for name, value in package_source.package_environment(REPO).items() if not name.startswith(("REVIEW_", "RACCODE_", "GIT_"))}
        environment.update(REVIEW_MAX_OUTPUT_LINES="1000", REVIEW_ALL_CODES="on", LINTER_CALLS=str(self.folder / "calls"),
                           PATH=os.pathsep.join([str(self.folder / "bin"), environment.get("PATH", os.defpath)]))
        environment.update(settings)
        done = subprocess.run([sys.executable, "-m", module, *arguments], cwd=self.root, capture_output=True, text=True, encoding="utf-8", timeout=120, env=environment)
        return done.returncode, done.stdout + done.stderr


@contextlib.contextmanager
def repository(files, path_of=str):
    with tempfile.TemporaryDirectory() as folder:
        yield Repository(folder, files, path_of)


def in_go(name):
    return re.sub(r"\.\w+\Z", ".go", name)


REPORTS = (("--base", "main", "--no-django"), ("--base", "main", "--no-django", "--all-lines"), ("--all", "--no-django"), ("--path", ".", "--no-django"),
           ("--path", "tools", "--no-django"), ("clones", "."), ("clones", ".", "--weak"))


class LikeAnUnknownLanguage(unittest.TestCase):
    def test_every_report_is_the_one_of_unknown_files(self):
        with repository(FILES) as ours, repository(FILES, in_go) as unknown:
            for arguments in REPORTS:
                with self.subTest(arguments):
                    code, text = ours.run(*arguments)
                    self.assertEqual(unknown.run(*arguments), (code, text))
                    self.assertNotRegex(text, WORDS)
            for name in FILES:
                with self.subTest(name):
                    self.assertEqual((0, ""), ours.run("--file", name))
                    code, text = ours.run("script-standard", name)
                    self.assertEqual(unknown.run("script-standard", in_go(name)), (code, text.replace(name, in_go(name))))
            self.assertEqual("", ours.linter_calls())

    def test_files_git_does_not_know_yet(self):
        with repository({}) as ours, repository({}) as unknown:
            ours.write(FILES)
            unknown.write({in_go(name): text for name, text in FILES.items()})
            (code, text), told = ours.run(*REPORTS[0]), unknown.run(*REPORTS[0])
            for name in FILES:
                text = text.replace(name, in_go(name))
            self.assertEqual((told[0], sorted(re.split(r"[ ,\n]+", told[1]))), (code, sorted(re.split(r"[ ,\n]+", text))))

    def test_the_same_files_with_these_rules(self):
        """Else the tests above would say nothing."""
        with repository(FILES) as ours:
            text = ours.run(*REPORTS[0], RACCODE_OPS="on")[1]
            for code in ("PS_ARRAY_PLUS_EQUALS", "PS_SECRET_LITERAL", "PS_UNNEEDED_FUNCTION", "ANSIBLE_NO_CERT_CHECK", "ANSIBLE_UNPINNED_COLLECTION", "ANSIBLE", "ansible-lint fqcn[action]"):
                self.assertIn("[{}]".format(code), text)
            self.assertIn("not checked: roles/web/", text)
            self.assertNotEqual("", ours.linter_calls())
            self.assertEqual(3, ours.run("--file", "tools/one.ps1", RACCODE_OPS="on", REVIEW_ON_EDIT="on")[0])
            self.assertIn("[PS_SECRET_LITERAL]", ours.run("script-standard", "tools/one.ps1", RACCODE_OPS="on")[1])

    def test_a_function_only_such_a_file_names_is_used(self):
        reader = {"shop/rates.py": "def read_rates(text):\n    return text.split()\n"}
        call = "python -c 'from shop.rates import read_rates; read_rates(1)'\n"
        for files, is_told in (({}, True), ({"tools/run.ps1": call}, False), ({"playbooks/site.yml": "- hosts: all\n  tasks:\n    - shell: " + call}, False)):
            with self.subTest(files), repository({**reader, **files}) as ours:
                self.assertEqual(is_told, "function read_rates is not used" in ours.run(*REPORTS[0])[1])


class NothingNamesThem(unittest.TestCase):
    def test_what_the_package_prints(self):
        with repository({}) as ours:
            for arguments in (["--help"], ["--list-rules"], ["--list-rules", "--markdown"], ["--catalog"], ["script-standard"], ["script-standard", "--help"],
                              ["script-standard", "shop/prices.py"], ["project-rules", "--help"], ["clones", "--help"], ["graph", "--help"], ["tests", "--help"]):
                with self.subTest(arguments):
                    text = ours.run(*arguments)[1]
                    self.assertTrue(text)
                    self.assertNotRegex(text, WORDS)
            self.assertNotRegex(ours.run("--help", module="raccode.files")[1], WORDS)

    def test_the_pages_and_their_sources(self):
        pages = [path for pattern in ("*.md", "docs/*.md", "ci/docs_templates/*", ".github/**/*.*") for path in REPO.glob(pattern)]
        self.assertGreater(len(pages), 20)
        for path in [*pages, CATALOG, REPO / "ci" / "rules_about.txt", REPO / "pyproject.toml"]:
            with self.subTest(path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), WORDS)


class TakenNumbers(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads(CATALOG.read_text(encoding="utf-8"))

    def test_no_rule_takes_a_number_or_a_code_again(self):
        for field in ("number", "code"):
            values = [rule[field] for rule in self.catalog + ops_rules()]
            self.assertEqual([], sorted({value for value in values if values.count(value) > 1}))

    def test_every_rule_and_text_has_its_place(self):
        """A code of the catalogue that is renamed would lose the rules after it."""
        with load_modules.with_ops_areas():
            self.assertEqual({rule["code"] for rule in self.catalog + ops_rules()}, set(core.read_rules_catalog()))

    def test_they_are_no_codes(self):
        """In the settings, in --only and in --explain as any word that is no code."""
        for rule in ops_rules():
            self.assertIn("is not a code of the report", core.unknown_code_problem(rule["code"]))
            self.assertEqual(rule["number"], core.code_of_number(rule["number"]))
            self.assertEqual(rule["code"], core.number_of_code(rule["code"]))
        with repository({}) as ours:
            for name, unknown in ((ops_rules()[0]["code"], "NO_SUCH_CODE"), (ops_rules()[0]["number"], "RVC999")):
                for option in ("--only", "--explain"):
                    code, text = ours.run(option, name)
                    self.assertEqual(ours.run(option, unknown), (code, text.replace(name, unknown)))

    def test_a_setting_that_names_one(self):
        """The report says of it what it says of any word that is no code, in the words of the settings."""
        with repository(FILES) as ours:
            for key in ("ignore", "check", "enable"):
                told = []
                for name in ("ansible-lint fqcn[action]", "zzz-zzz zzzz[zzzzzz]"):
                    ours.write({"pyproject.toml": '[tool.raccode]\n{} = ["{}"]\n'.format(key, name)})
                    text = ours.run(*REPORTS[0], REVIEW_ALL_CODES="")[1]   # with all codes on, "enable" is not read
                    self.assertEqual(1, text.count(name), text)
                    told.append(text.replace(name, ""))
                self.assertEqual(*told)
                self.assertNotRegex(told[0], WORDS)
            self.assertEqual("", ours.linter_calls())


if __name__ == "__main__":
    unittest.main()
