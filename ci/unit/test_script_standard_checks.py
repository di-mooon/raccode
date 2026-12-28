"""Unit tests of ci/launch/script_standard_checks.py: the checks of PowerShell, bash and Ansible, the scanner of lines and
comments, BlockTracker, external linters (shellcheck and ansible-lint are replaced), main and the report.

Files are written only into temporary folders; external programs do not run (find_program and run_program are replaced)."""
import contextlib
import io
import os
import tempfile
import textwrap
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from load_modules import TOOLS, load, passed_file

os.environ["RACCODE_OPS"] = "on"   # this file has a process of its own

ssc = load("ci/launch/script_standard_checks.py")


def dedent(text):
    return textwrap.dedent(text).lstrip("\n")


def run_checks(function, text, path, is_new=True, changed=None):
    """Call the check function of a file: a list of (severity, line, code, message, fix_hint)."""
    findings = ssc.StandaloneFindings()
    line_count = len(text.splitlines())
    lines = set(range(1, line_count + 2)) if changed is None else set(changed)
    checker = ssc.ScriptChecker(path, lines, is_new, findings)
    function(checker, text)
    return [(sev, line, code, msg, fix) for sev, _, line, code, msg, fix in findings.findings]


def ps(text, path="a.ps1", is_new=False, changed=None):
    return run_checks(ssc.check_powershell_file, dedent(text), path, is_new, changed)


def sh(text, path="a.sh", is_new=False, changed=None):
    return run_checks(ssc.check_bash_file, dedent(text), path, is_new, changed)


def an(text, path="roles/x/tasks/main.yml", is_new=False, changed=None):
    return run_checks(ssc.check_ansible_file, dedent(text), path, is_new, changed)


def codes(findings):
    return [(line, code) for _, line, code, _, _ in findings]


def code_names(findings):
    return [code for _, _, code, _, _ in findings]


class TempCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name).resolve()
        previous = os.getcwd()
        self.addCleanup(os.chdir, previous)
        os.chdir(self.root)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_bytes(dedent(text).encode("utf-8"))
        return name


class SettingsAndProgramsTests(TempCase):
    def test_read_setting_environment_wins(self):
        with mock.patch.dict(os.environ, {"SSC_X": "from-env"}):
            self.assertEqual(ssc.read_setting("SSC_X", "d"), "from-env")

    def test_read_setting_default_when_nothing(self):
        env = {k: v for k, v in os.environ.items() if k != "SSC_NOPE"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(ssc, "__file__", str(self.root / "tool.py")):
            self.assertEqual(ssc.read_setting("SSC_NOPE", "dflt"), "dflt")

    def test_read_setting_from_config_file(self):
        with passed_file("RACCODE_DEFAULTS", {"SSC_CFG": "cfg", "SSC_ZERO": ""}):
            os.environ.pop("SSC_CFG", None)
            os.environ.pop("SSC_ZERO", None)
            self.assertEqual(ssc.read_setting("SSC_CFG", "d"), "cfg")
            self.assertEqual(ssc.read_setting("SSC_ZERO", "d"), "d")
            self.assertEqual(ssc.read_setting("SSC_ABSENT", "d"), "d")

    def test_read_setting_broken_config_gives_default(self):
        with passed_file("RACCODE_DEFAULTS", "{not json"):
            os.environ.pop("SSC_BAD", None)
            self.assertEqual(ssc.read_setting("SSC_BAD", "d"), "d")

    def test_read_number_setting(self):
        with mock.patch.dict(os.environ, {"SSC_N": "42"}):
            self.assertEqual(ssc.read_number_setting("SSC_N", 7), 42)
        with mock.patch.dict(os.environ, {"SSC_N": "abc"}):
            self.assertEqual(ssc.read_number_setting("SSC_N", 7), 7)

    def test_run_program_success(self):
        completed = mock.Mock(returncode=3, stdout=b"out\xff", stderr="err".encode())
        with mock.patch.object(ssc.subprocess, "run", return_value=completed) as run:
            result = ssc.run_program(["x"], 5)
        self.assertEqual(result, (3, "out\ufffd", "err"))
        self.assertEqual(run.call_args.kwargs["timeout"], 5)

    def test_run_program_missing_and_timeout(self):
        with mock.patch.object(ssc.subprocess, "run", side_effect=FileNotFoundError("no")):
            self.assertEqual(ssc.run_program(["x"], 1), (None, "", "no"))
        timeout = ssc.subprocess.TimeoutExpired("x", 1)
        with mock.patch.object(ssc.subprocess, "run", side_effect=timeout):
            code, out, err = ssc.run_program(["x"], 1)
        self.assertIsNone(code)
        self.assertEqual(out, "")
        self.assertIn("timed out", err)

    def test_find_program(self):
        with mock.patch.object(ssc.shutil, "which", side_effect=lambda n: {"b": "/bin/b"}.get(n)):
            self.assertEqual(ssc.find_program(["a", "b"]), "/bin/b")
            self.assertIsNone(ssc.find_program(["a"]))

    def test_find_program_skips_store_stub(self):
        with mock.patch.object(ssc.shutil, "which", return_value="C:\\Users\\x\\WindowsApps\\python.exe"):
            self.assertIsNone(ssc.find_program(["python"]))

    def test_read_text(self):
        self.write("bom.txt", b"\xef\xbb\xbfhello\r\nworld")
        self.assertEqual(ssc.read_text("bom.txt"), "hello\nworld")
        self.assertEqual(ssc.read_text("missing.txt"), "")
        self.write("bad.txt", b"a\xffb")
        self.assertEqual(ssc.read_text("bad.txt"), "a\ufffdb")
        self.write("empty.txt", b"")
        self.assertEqual(ssc.read_text("empty.txt"), "")


class ScriptKindTests(TempCase):
    def test_extensions(self):
        self.assertEqual(ssc.script_kind("a/B.PS1", ""), "powershell")
        self.assertEqual(ssc.script_kind("m.psm1", ""), "powershell")
        self.assertEqual(ssc.script_kind("x.sh", ""), "bash")
        self.assertEqual(ssc.script_kind("x.BASH", ""), "bash")
        self.assertEqual(ssc.script_kind("a\\b\\x.sh", ""), "bash")

    def test_skipped_folders(self):
        for path in ("node_modules/x.sh", "a/.venv/x.ps1", "venv/x.sh", "dist/x.sh", "a/build/x.sh", ".git/x.sh"):
            self.assertIsNone(ssc.script_kind(path, ""), path)
        self.assertEqual(ssc.script_kind("rebuild/x.sh", ""), "bash")

    def test_yaml_by_folder(self):
        self.assertEqual(ssc.script_kind("roles/a/tasks/x.yml", "foo: 1"), "ansible")
        self.assertEqual(ssc.script_kind("group_vars/all.yaml", ""), "ansible")
        self.assertEqual(ssc.script_kind("inventories/prod/hosts.yml", ""), "ansible")

    def test_yaml_not_ansible_names(self):
        for path in ("docker-compose.yml", "docker-compose.override.yml", ".gitlab-ci.yml", "x/mkdocs.yml",
                     "openapi.yaml", ".pre-commit-config.yaml"):
            self.assertIsNone(ssc.script_kind(path, "hosts: all"), path)
        self.assertIsNone(ssc.script_kind("roles/a/tasks/docker-compose.yml", ""))

    def test_yaml_by_text(self):
        self.assertEqual(ssc.script_kind("x.yml", "- hosts: all\n"), "ansible")
        self.assertEqual(ssc.script_kind("x.yml", "a:\n  gather_facts: no\n"), "ansible")
        self.assertEqual(ssc.script_kind("x.yml", "- ansible.builtin.copy:\n"), "ansible")
        self.assertEqual(ssc.script_kind("x.yml", "- win_copy: x\n"), "ansible")
        self.assertIsNone(ssc.script_kind("x.yml", "name: hello\n"))

    def test_yaml_by_name_and_collections(self):
        self.assertEqual(ssc.script_kind("requirements.yml", "collections:\n  - a.b\n"), "ansible")
        self.assertEqual(ssc.script_kind("site.yml", "roles:\n  - x\n"), "ansible")
        self.assertIsNone(ssc.script_kind("requirements.yml", "foo: 1\n"))
        self.assertIsNone(ssc.script_kind("other.yml", "collections:\n  - a.b\n"))

    def test_yaml_reads_file_when_no_text(self):
        self.write("p.yml", "- hosts: all\n")
        self.assertEqual(ssc.script_kind("p.yml"), "ansible")
        self.assertIsNone(ssc.script_kind("missing.yml"))

    def test_shebang_without_extension(self):
        self.assertEqual(ssc.script_kind("run", "#!/bin/bash\necho"), "bash")
        self.assertEqual(ssc.script_kind("run", "#!/usr/bin/env sh\n"), "bash")
        self.assertIsNone(ssc.script_kind("run", "#!/usr/bin/env python\n"))
        self.assertIsNone(ssc.script_kind("run", "echo hi\n#!/bin/bash"))
        self.assertIsNone(ssc.script_kind("run", ""))
        self.assertIsNone(ssc.script_kind("run.txt", "#!/bin/bash\n"))

    def test_shebang_reads_file(self):
        self.write("tool", "#!/bin/bash\necho\n")
        self.assertEqual(ssc.script_kind("tool"), "bash")


class PowerShellScannerTests(unittest.TestCase):
    def scan(self, text):
        return ssc.PowerShellScanner(text).scan()

    def test_plain_code_unchanged(self):
        code, uncommented, strings = self.scan("a = 1\n")
        self.assertEqual("".join(code), "a = 1\n")
        self.assertEqual("".join(uncommented), "a = 1\n")
        self.assertEqual(strings, [])

    def test_line_comment_blanked(self):
        code, uncommented, _ = self.scan("a # note\nb")
        self.assertEqual("".join(code), "a       \nb")
        self.assertEqual("".join(uncommented), "a       \nb")

    def test_block_comment_blanked_keeps_newlines(self):
        code, _, _ = self.scan("a <# x\ny #> b")
        self.assertEqual("".join(code), "a     \n     b")

    def test_unclosed_block_comment_goes_to_end(self):
        code, _, _ = self.scan("a <# x\ny")
        self.assertEqual("".join(code), "a     \n ")

    def test_single_quoted_string(self):
        code, uncommented, strings = self.scan("x = 'ab#c'")
        self.assertEqual("".join(code), "x = '    '")
        self.assertEqual("".join(uncommented), "x = 'ab#c'")
        self.assertEqual(strings, [(1, "'", "ab#c")])

    def test_double_quote_escapes(self):
        _, _, strings = self.scan('"a`"b" "c""d" \'e\'\'f\'')
        self.assertEqual([value for _, _, value in strings], ['a`"b', 'c""d', "e''f"])

    def test_backtick_escapes_quote_in_code(self):
        _, _, strings = self.scan("a `' b")
        self.assertEqual(strings, [])

    def test_unterminated_string(self):
        code, _, strings = self.scan("x = 'abc")
        self.assertEqual(strings, [(1, "'", "ab")])
        self.assertEqual(len("".join(code)), len("x = 'abc"))

    def test_string_line_numbers(self):
        _, _, strings = self.scan("a\n'b'\n\n\"c\"")
        self.assertEqual([(line, quote) for line, quote, _ in strings], [(2, "'"), (4, '"')])

    def test_multiline_string_counts_lines(self):
        _, _, strings = self.scan("'a\nb'\n'c'")
        self.assertEqual([(line, value) for line, _, value in strings], [(1, "a\nb"), (3, "c")])

    def test_here_string(self):
        text = "$x = @'\nline # not comment\n'@\n$y"
        code, uncommented, strings = self.scan(text)
        self.assertEqual(strings[0][0], 1)
        self.assertEqual(strings[0][1], "'")
        self.assertIn("line # not comment", strings[0][2])
        self.assertNotIn("line", "".join(code))
        self.assertIn("line # not comment", "".join(uncommented))
        self.assertTrue("".join(code).endswith("$y"))

    def test_here_string_double_with_trailing_space(self):
        _, _, strings = self.scan('@" \r\nabc\n"@')
        self.assertEqual(len(strings), 1)
        self.assertEqual(strings[0][1], '"')

    def test_at_quote_without_newline_is_normal_string(self):
        _, _, strings = self.scan("@'abc'")
        self.assertEqual(strings, [(1, "'", "abc")])

    def test_unclosed_here_string(self):
        _, _, strings = self.scan("@'\nabc")
        self.assertEqual(len(strings), 1)


class PowerShellTextTests(unittest.TestCase):
    def test_lines_padded_and_statements_joined(self):
        text = ssc.PowerShellText("Get-A `\n  -B 1\nGet-C |\nWhere-Object x\nlast")
        statements = [(first, last) for first, last, _, _ in text.statements]
        self.assertEqual(statements, [(1, 2), (3, 4), (5, 5)])
        self.assertNotIn("`", text.statements[0][2])

    def test_trailing_continuation_on_last_line(self):
        text = ssc.PowerShellText("a |")
        self.assertEqual([(f, l) for f, l, _, _ in text.statements], [(1, 1)])

    def test_strings_on_lines(self):
        text = ssc.PowerShellText("'a'\n'b'\n'c'")
        self.assertEqual(text.strings_on_lines(2, 3), [("'", "b"), ("'", "c")])
        self.assertEqual(text.strings_on_lines(4, 5), [])

    def test_empty_text(self):
        text = ssc.PowerShellText("")
        self.assertEqual(text.statements, [])
        self.assertEqual(text.depth_at_line_start, [])

    def test_comments_removed_from_code_lines(self):
        text = ssc.PowerShellText("a # b\n'x'")
        self.assertEqual(text.code_lines[0].strip(), "a")
        self.assertEqual(text.code_lines[1], "' '")
        self.assertEqual(text.uncommented_lines[1], "'x'")

    def test_comment_only_trailing_line_padding(self):
        text = ssc.PowerShellText("a\n# c")
        self.assertEqual(len(text.code_lines), 2)


class BlockTrackerTests(unittest.TestCase):
    def measure(self, text):   # (depth at line start, loop lines); the headers of the blocks are the third value
        return ssc.BlockTracker().measure(text.split("\n"))[:2]

    def test_depth_by_braces_and_parentheses(self):
        depth, _ = self.measure("a {\n  b (\n c\n )\n}\nd")
        self.assertEqual(depth, [0, 1, 2, 2, 1, 0][:6])

    def test_foreach_block_is_loop(self):
        _, loops = self.measure("foreach ($i in 1..3) {\n  Start-Sleep 1\n}\nafter")
        self.assertEqual(loops, {1, 2, 3})

    def test_if_block_not_loop(self):
        _, loops = self.measure("if ($a) {\n  x\n}")
        self.assertEqual(loops, set())

    def test_while_for_do_until(self):
        for header in ("while ($true) {", "for ($i = 0; $i -lt 3; $i++) {", "do {", ":outer foreach ($x in $y) {"):
            _, loops = self.measure(header + "\n x\n}")
            self.assertIn(2, loops, header)

    def test_foreach_object_pipeline(self):
        _, loops = self.measure("$a | ForEach-Object {\n x\n}")
        self.assertEqual(loops, {1, 2, 3})
        _, loops = self.measure("$a | % {\n x\n}")
        self.assertIn(2, loops)

    def test_brace_on_next_line_uses_previous_statement(self):
        _, loops = self.measure("foreach ($i in $a)\n{\n  x\n}")
        self.assertIn(3, loops)

    def test_semicolon_inside_parentheses_does_not_end_statement(self):
        tracker = ssc.BlockTracker()
        for character in "for ($i = 0; $i -lt 3; $i++) ":
            tracker.read_character(character)
        self.assertTrue(tracker.read_character("{"))

    def test_semicolon_outside_parentheses_resets_statement(self):
        tracker = ssc.BlockTracker()
        for character in "foreach ($x in $y); ":
            tracker.read_character(character)
        self.assertEqual(tracker.statement_text.strip(), "")
        self.assertFalse(tracker.read_character("{"))

    def test_read_character_results(self):
        tracker = ssc.BlockTracker()
        self.assertFalse(tracker.read_character("a"))
        self.assertEqual(tracker.statement_text, "a")
        self.assertFalse(tracker.read_character("("))
        self.assertEqual(tracker.parenthesis_depth, 1)
        self.assertEqual(tracker.block_stack, [False])
        self.assertFalse(tracker.read_character(")"))
        self.assertEqual(tracker.parenthesis_depth, 0)
        self.assertEqual(tracker.block_stack, [])

    def test_unbalanced_closers_do_not_crash(self):
        tracker = ssc.BlockTracker()
        for character in "}))":
            tracker.read_character(character)
        self.assertEqual(tracker.block_stack, [])
        self.assertEqual(tracker.parenthesis_depth, 0)

    def test_brace_resets_statement_text(self):
        tracker = ssc.BlockTracker()
        for character in "foreach (1) {":
            tracker.read_character(character)
        self.assertEqual((tracker.statement_text, tracker.last_statement_text), ("", ""))
        self.assertEqual(tracker.block_stack[-1], True)

    def test_nested_blocks_loop_lines(self):
        _, loops = self.measure("foreach ($a in $b) {\n if ($c) {\n  x\n }\n y\n}\nz")
        self.assertEqual(loops, {1, 2, 3, 4, 5, 6})

    def test_last_statement_kept_across_blank_lines(self):
        tracker = ssc.BlockTracker()
        tracker.measure(["foreach ($a in $b)", "", "{", "x", "}"])
        self.assertEqual(tracker.block_stack, [])


class LibraryAndStructureTests(unittest.TestCase):
    def make(self, text, path="a.ps1"):
        return ssc.PowerShellText(dedent(text)), path

    def test_psm1_is_library(self):
        ps_text, _ = self.make("x")
        self.assertTrue(ssc.is_library_file("A.PSM1", ps_text))

    def test_functions_without_param_is_library(self):
        ps_text, _ = self.make("function A { 1 }\n")
        self.assertTrue(ssc.is_library_file("a.ps1", ps_text))

    def test_functions_with_param_is_script(self):
        ps_text, _ = self.make("param($x)\nfunction A { 1 }\n")
        self.assertFalse(ssc.is_library_file("a.ps1", ps_text))
        ps_text, _ = self.make("[CmdletBinding()]\nparam()\nfunction A { 1 }\n")
        self.assertFalse(ssc.is_library_file("a.ps1", ps_text))

    def test_param_inside_function_does_not_count(self):
        ps_text, _ = self.make("function A {\n  param($x)\n}\n")
        self.assertTrue(ssc.is_library_file("a.ps1", ps_text))

    def test_no_functions_is_script(self):
        ps_text, _ = self.make("Write-Host 1\n")
        self.assertFalse(ssc.is_library_file("a.ps1", ps_text))

    def test_defined_function_names(self):
        ps_text, _ = self.make("function Get-Foo {}\nFilter script:Bar {}\n  function global:Baz-Q {}\n")
        self.assertEqual(ssc.defined_function_names(ps_text), {"get-foo", "bar", "baz-q"})

    def test_targets_powershell_7(self):
        self.assertTrue(ssc.targets_powershell_7("#Requires -Version 7.0\n"))
        self.assertTrue(ssc.targets_powershell_7("  #requires  -version 6\n"))
        self.assertFalse(ssc.targets_powershell_7("#Requires -Version 5.1\n"))
        self.assertFalse(ssc.targets_powershell_7("# #Requires -Version 7\n"))

    def test_first_change_command(self):
        self.assertEqual(ssc.first_change_command("Restart-Service x", set()), "Restart-Service")
        self.assertIsNone(ssc.first_change_command("Restart-Service x", {"restart-service"}))
        self.assertIsNone(ssc.first_change_command("Set-StrictMode -Version 3", set()))
        self.assertIsNone(ssc.first_change_command("Remove-Item x", set()))
        self.assertEqual(ssc.first_change_command("Set-Location x; Stop-Service y", set()), "Stop-Service")
        self.assertEqual(ssc.first_change_command("msiexec /i x", set()), "msiexec")
        self.assertEqual(ssc.first_change_command("reg add HKLM", set()), "reg")
        self.assertEqual(ssc.first_change_command("Start-Process msiexec -ArgumentList x", set()), "msiexec")
        self.assertIsNone(ssc.first_change_command("Get-Item x", set()))


class PowerShellStructureTests(unittest.TestCase):
    def test_good_new_script_has_no_findings(self):
        text = """
        Set-StrictMode -Version 3.0
        $ErrorActionPreference = 'Stop'
        Write-Host 1
        """
        self.assertEqual(ps(text, is_new=True), [])

    def test_missing_strict_and_stop(self):
        found = ps("Write-Host $name\n", is_new=True)   # reads a variable nothing set: what StrictMode catches
        self.assertEqual(codes(found), [(1, "PS_NO_STRICT_MODE"), (1, "PS_NO_STOP")])
        self.assertEqual(ps("Write-Host 1\n", is_new=True), [])   # a list of commands: StrictMode and Stop change nothing
        self.assertTrue(all(sev == ssc.BLOCKING for sev, *_ in found))
        self.assertEqual(found[0][3], "new script without Set-StrictMode.")

    def test_not_new_file_skips_structure(self):
        self.assertEqual(ps("Write-Host 1\n", is_new=False), [])

    def test_pester_tests_file_skips_structure(self):
        self.assertEqual(ps("Write-Host 1\n", path="x.Tests.ps1", is_new=True), [])

    def test_library_file_skips_structure(self):
        self.assertEqual(ps("function A { Restart-Service x }\n", path="lib.psm1", is_new=True), [])

    def test_strict_mode_in_comment_does_not_count(self):
        text = "# Set-StrictMode -Version 3.0\n$ErrorActionPreference = 'Stop'\nWrite-Host $name\n"
        self.assertEqual(code_names(ps(text, is_new=True)), ["PS_NO_STRICT_MODE"])

    def test_psdebug_strict_counts_as_strict_mode(self):
        text = "Set-PSDebug -Strict\n$ErrorActionPreference = 'Stop'\n"
        self.assertEqual(code_names(ps(text, is_new=True)), [])

    def test_format_list_changes_nothing(self):
        text = "param()\nSet-StrictMode -Version 3.0\n$ErrorActionPreference = 'Stop'\n$error[0] | Format-List -Force\n"
        self.assertEqual(code_names(ps(text, is_new=True)), [])
        self.assertIn("PS_NO_SHOULDPROCESS", code_names(ps(text + "Format-Volume -DriveLetter D\n", is_new=True)))

    def test_stop_in_comment_does_not_count(self):
        text = "Set-StrictMode -Version 3.0\n# $ErrorActionPreference = 'Stop'\n$x = 1\nWrite-Host $x\n"
        self.assertEqual(code_names(ps(text, is_new=True)), ["PS_NO_STOP"])

    def test_should_process_missing(self):
        text = """
        param()
        Set-StrictMode -Version 3.0
        $ErrorActionPreference = 'Stop'
        Write-Host 1
        Restart-Service Spooler
        """
        found = ps(text, is_new=True)   # a param block: a script run with arguments, -WhatIf belongs there
        self.assertEqual(codes(found), [(5, "PS_NO_SHOULDPROCESS")])
        self.assertIn("(Restart-Service)", found[0][3])

    def test_should_process_present(self):
        text = """
        [CmdletBinding(SupportsShouldProcess = $true)]
        param()
        Set-StrictMode -Version 3.0
        $ErrorActionPreference = 'Stop'
        Restart-Service Spooler
        """
        self.assertEqual(ps(text, is_new=True), [])

    def test_own_function_is_not_a_change(self):
        text = """
        param($a)
        Set-StrictMode -Version 3.0
        $ErrorActionPreference = 'Stop'
        function Restart-Thing { 1 }
        Restart-Thing
        """
        self.assertEqual(ps(text, is_new=True), [])

    def test_only_first_change_reported(self):
        text = """
        param()
        Set-StrictMode -Version 3.0
        $ErrorActionPreference = 'Stop'
        Stop-Service a
        Stop-Service b
        """
        self.assertEqual(codes(ps(text, is_new=True)), [(4, "PS_NO_SHOULDPROCESS")])


class PowerShellStatementTests(unittest.TestCase):
    def one(self, text, code, **kwargs):
        return [item for item in ps(text, **kwargs) if item[2] == code]

    # --- remove recurse
    def test_remove_recurse_variable_unchecked(self):
        found = self.one("param([string]$Path)\nRemove-Item $Path -Recurse\n", "PS_REMOVE_RECURSE")
        self.assertEqual(codes(found), [(2, "PS_REMOVE_RECURSE")])
        self.assertIn("($path)", found[0][3])

    def test_remove_recurse_alias_and_abbrev(self):
        self.assertTrue(self.one("param([string]$P)\nrm $P -r\n", "PS_REMOVE_RECURSE"))
        self.assertTrue(self.one("param([string]$P)\nRemove-Item $P -Rec\n", "PS_REMOVE_RECURSE"))

    def test_remove_without_recurse_is_ok(self):
        self.assertEqual(self.one("Remove-Item $p -Force\n", "PS_REMOVE_RECURSE"), [])

    def test_remove_recurse_checked_variable(self):
        text = "param($P)\n$p = Resolve-Path $p\nRemove-Item $p -Recurse\n"
        self.assertEqual(self.one(text, "PS_REMOVE_RECURSE"), [])
        text = "param($P)\nif (-not $p.StartsWith($root)) { throw 1 }\nRemove-Item $p -Recurse\n"
        self.assertEqual(self.one(text, "PS_REMOVE_RECURSE"), [])

    def test_remove_recurse_guard_after_does_not_count(self):
        text = "param($P)\nRemove-Item $p -Recurse\nif (-not $p.StartsWith($root)) { throw 1 }\n"
        self.assertEqual(len(self.one(text, "PS_REMOVE_RECURSE")), 1)

    def test_remove_recurse_root_literal(self):
        found = self.one("Remove-Item 'C:\\' -Recurse\n", "PS_REMOVE_RECURSE")
        self.assertIn("a root folder", found[0][3])
        self.assertTrue(self.one("Remove-Item 'C:\\Windows' -Recurse\n", "PS_REMOVE_RECURSE"))

    def test_remove_recurse_literal_path_is_ok(self):
        self.assertEqual(self.one("Remove-Item 'C:\\Temp\\x' -Recurse\n", "PS_REMOVE_RECURSE"), [])

    def test_remove_recurse_automatic_variable_is_ok(self):
        self.assertEqual(self.one("Remove-Item $_ -Recurse\n", "PS_REMOVE_RECURSE"), [])

    def test_directory_delete(self):
        found = self.one("param($D)\n[IO.Directory]::Delete($D, $true)\n", "PS_REMOVE_RECURSE")
        self.assertEqual(codes(found), [(2, "PS_REMOVE_RECURSE")])
        self.assertEqual(self.one("param($D)\n[IO.Directory]::Delete($D, $false)\n", "PS_REMOVE_RECURSE"), [])

    # --- disabled protection
    def test_disabled_protection_kinds(self):
        cases = {
            "Set-MpPreference -DisableRealtimeMonitoring $true": "Set-MpPreference -Disable*",
            "Set-NetFirewallProfile -Enabled False": "Set-NetFirewallProfile -Enabled False",
            "netsh advfirewall set allprofiles state off": "netsh advfirewall ... state off",
            "[Net.ServicePointManager]::ServerCertificateValidationCallback = {$true}": "a certificate check bypass",
            "Invoke-RestMethod -SkipCertificateCheck": "a certificate check bypass",
            "Set-Item WSMan:\\localhost\\Client\\TrustedHosts -Value '*'": "TrustedHosts *",
            "Set-ItemProperty x EnableLUA -Value 0": "turning UAC off",
            "Set-Item AllowUnencrypted -Value $true": "AllowUnencrypted",
            "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Ssl3":
                "an old TLS or SSL version",
            "Set-ExecutionPolicy Bypass": "Set-ExecutionPolicy Bypass outside -Scope Process",
        }
        for line, description in cases.items():
            found = self.one(line + "\n", "PS_DISABLED_PROTECTION")
            self.assertEqual(len(found), 1, line)
            self.assertEqual(found[0][0], ssc.BLOCKING, line)
            self.assertIn(description, found[0][3], line)

    def test_protection_safe_forms(self):
        for line in ("Set-ExecutionPolicy Bypass -Scope Process", "Set-NetFirewallProfile -Enabled True",
                     "[Net.SecurityProtocolType]::Tls12", "Set-Item AllowUnencrypted -Value $false",
                     "Set-ItemProperty x EnableLUA -Value 1"):
            self.assertEqual(self.one(line + "\n", "PS_DISABLED_PROTECTION"), [], line)

    def test_defender_exclusion_is_check_severity(self):
        found = self.one("Add-MpPreference -ExclusionPath 'C:\\x'\n", "PS_DISABLED_PROTECTION")
        self.assertEqual(found[0][0], ssc.CHECK)
        self.assertIn("a Defender exclusion", found[0][3])

    # --- secrets
    def test_secret_variable(self):
        found = self.one("$password = 'abc123'\n", "PS_SECRET_LITERAL")
        self.assertEqual(codes(found), [(1, "PS_SECRET_LITERAL")])
        self.assertIn("(password)", found[0][3])

    def test_secret_parameter(self):
        found = self.one("Connect-X -Token 'abc'\n", "PS_SECRET_LITERAL")
        self.assertIn("(Token)", found[0][3])

    def test_secret_secure_string(self):
        found = self.one("ConvertTo-SecureString 'abc' -AsPlainText -Force\n", "PS_SECRET_LITERAL")
        self.assertIn("(ConvertTo-SecureString)", found[0][3])

    def test_secret_non_secrets(self):
        for line in ("$passwordFile = 'x.txt'", "$password = ''", "$password = '<secret>'", "$password = '$env:X'",
                     "$token = \"$a\"", "$secret = '*****'", "$tokens = 'a'", "ConvertTo-SecureString $x -AsPlainText"):
            self.assertEqual(self.one(line + "\n", "PS_SECRET_LITERAL"), [], line)

    def test_secret_double_quoted_without_expansion_is_secret(self):
        self.assertTrue(self.one('$password = "abc"\n', "PS_SECRET_LITERAL"))

    def test_is_secret_literal_function(self):
        match = ssc.SECRET_VARIABLE_PATTERN.search("$password = \"a$b\"")
        self.assertFalse(ssc.is_secret_literal(match, "password"))
        match = ssc.SECRET_VARIABLE_PATTERN.search("$password = 'a$b'")
        self.assertTrue(ssc.is_secret_literal(match, "password"))

    # --- http
    def test_plain_http(self):
        found = self.one("Invoke-WebRequest 'http://example.com/a.zip' -OutFile x\n", "PS_HTTP_DOWNLOAD")
        self.assertEqual(codes(found), [(1, "PS_HTTP_DOWNLOAD")])
        self.assertIn("http://example.com/a.zip", found[0][3])

    def test_http_localhost_and_https_ok(self):
        for url in ("http://localhost/x", "http://127.0.0.1/x", "http://[::1]/x", "https://a.b/x"):
            self.assertEqual(self.one("Invoke-RestMethod '" + url + "'\n", "PS_HTTP_DOWNLOAD"), [], url)

    def test_http_string_without_web_command_ok(self):
        self.assertEqual(self.one("$a = 'http://example.com'\n", "PS_HTTP_DOWNLOAD"), [])

    def test_http_value_truncated(self):
        url = "http://example.com/" + "a" * 100
        found = self.one("Invoke-WebRequest '" + url + "'\n", "PS_HTTP_DOWNLOAD")
        self.assertIn("(" + url[:60] + ")", found[0][3])
        self.assertNotIn(url[:61], found[0][3])

    # --- native calls
    def test_exit_code_not_checked(self):
        found = self.one("msiexec /i x.msi\nWrite-Host done\n", "PS_EXIT_CODE")
        self.assertEqual(codes(found), [(1, "PS_EXIT_CODE")])
        self.assertIn("msiexec", found[0][3])

    def test_exit_code_checked_next_lines(self):
        self.assertEqual(self.one("robocopy a b\nif ($LASTEXITCODE -gt 7) { throw }\n", "PS_EXIT_CODE"), [])

    def test_exit_code_check_too_far(self):
        done = "Write-Host 'updated'\n"
        self.assertEqual(len(self.one("git pull\n" + done, "PS_EXIT_CODE")), 1)
        self.assertEqual(self.one("git pull\n" + "x\n" * 6 + done + "exit $LASTEXITCODE\n", "PS_EXIT_CODE"), [])   # read later in the script

    def test_exit_code_with_assignment_and_ampersand(self):
        self.assertTrue(self.one("$id = & docker create $image\ndocker start $id\nWrite-Host $id\n", "PS_EXIT_CODE"))
        self.assertTrue(self.one("& 'C:\\tools\\x.exe' /install\n$installed = $true\n", "PS_EXIT_CODE"))

    def test_exit_code_exe_program_names(self):
        found = self.one("& 'C:\\tools\\Setup.exe' /quiet\nWrite-Host 'installed'\n", "PS_EXIT_CODE")
        self.assertIn("exit code of setup.exe is", found[0][3])

    def test_net_without_subcommand_not_native(self):
        self.assertEqual(self.one("net\n", "PS_EXIT_CODE"), [])
        self.assertEqual(self.one("net.exe\n", "PS_EXIT_CODE"), [])
        self.assertEqual(self.one("& net.exe\n", "PS_EXIT_CODE"), [])
        self.assertEqual(self.one("net user x\n", "PS_EXIT_CODE"), [])   # net is not in the native list

    def test_cmdlet_is_not_native(self):
        self.assertEqual(self.one("Get-Item x\n", "PS_EXIT_CODE"), [])
        self.assertEqual(self.one("$git = 1\n", "PS_EXIT_CODE"), [])

    def test_stderr_stop(self):
        text = "$ErrorActionPreference = 'Stop'\ngit pull 2>&1\n$LASTEXITCODE\n"
        found = self.one(text, "PS_NATIVE_STDERR_STOP")
        self.assertEqual(codes(found), [(2, "PS_NATIVE_STDERR_STOP")])

    def test_stderr_stop_via_call_variable(self):
        text = "$ErrorActionPreference = 'Stop'\n$exe = 'C:\\Git\\git.exe'\n& $exe pull 2>&1\n"
        self.assertTrue(self.one(text, "PS_NATIVE_STDERR_STOP"))

    def test_stderr_no_stop_without_preference_or_with_ps7(self):
        self.assertEqual(self.one("git pull 2>&1\n$LASTEXITCODE\n", "PS_NATIVE_STDERR_STOP"), [])
        text = "#Requires -Version 7\n$ErrorActionPreference = 'Stop'\ngit pull 2>&1\n$LASTEXITCODE\n"
        self.assertEqual(self.one(text, "PS_NATIVE_STDERR_STOP"), [])

    def test_stderr_in_cmdlet_ok(self):
        text = "$ErrorActionPreference = 'Stop'\nGet-Item x 2>&1\n"
        self.assertEqual(self.one(text, "PS_NATIVE_STDERR_STOP"), [])

    # --- localized
    def test_localized_output(self):
        for line, program in (("$a = ipconfig\nif ($a -match 'Default Gateway') { 1 }", "ipconfig"),
                              ("if ((systeminfo) -match 'Virtual Machine') { 1 }", "systeminfo"),
                              ("ipconfig /all | Select-String 'Default Gateway'", "ipconfig"),
                              ("wmic os get caption", "wmic")):
            found = self.one(line + "\n", "PS_LOCALIZED_OUTPUT")
            self.assertEqual(len(found), 1, line)
            self.assertIn("output of " + program + " is parsed", found[0][3], line)

    def test_localized_net_user_piped_is_reported(self):
        self.assertEqual(codes(self.one("net user x | findstr /c:\"Account active\"\n", "PS_LOCALIZED_OUTPUT")), [(1, "PS_LOCALIZED_OUTPUT")])
        self.assertEqual(codes(self.one("NET.EXE user x | Select-String 'Account active'\n", "PS_LOCALIZED_OUTPUT")),
                         [(1, "PS_LOCALIZED_OUTPUT")])

    def test_piped_net_without_report_ok(self):
        self.assertEqual(self.one("net stop svc | Out-Null\n", "PS_LOCALIZED_OUTPUT"), [])
        self.assertEqual(self.one("net.exe start svc | Out-Null\n", "PS_LOCALIZED_OUTPUT"), [])

    def test_localized_net_without_report_ok(self):
        self.assertEqual(self.one("$a = net stop x\n", "PS_LOCALIZED_OUTPUT"), [])
        self.assertTrue(self.one("$a = net user x\nif ($a -match 'Account active') { 1 }\n", "PS_LOCALIZED_OUTPUT"))

    def test_localized_plain_call_ok(self):
        self.assertEqual(self.one("ipconfig /flushdns\n", "PS_LOCALIZED_OUTPUT"), [])

    def test_localized_names(self):
        found = self.one("Add-LocalGroupMember -Group 'Administrators' -Member $u\n", "PS_LOCALIZED_NAME")
        self.assertEqual(codes(found), [(1, "PS_LOCALIZED_NAME")])
        self.assertIn("(Administrators)", found[0][3])
        self.assertTrue(self.one("Add-LocalGroupMember -Group 'Администраторы' -Member $u\n", "PS_LOCALIZED_NAME"))

    def test_localized_names_need_account_command(self):
        self.assertEqual(self.one("$g = 'Administrators'\n", "PS_LOCALIZED_NAME"), [])
        self.assertEqual(self.one("Add-LocalGroupMember -Group 'S-1-5-32-544' -Member $u\n", "PS_LOCALIZED_NAME"), [])

    # --- AD
    def test_ad_filter_all_check_and_blocking(self):
        found = self.one("Get-ADUser -Filter *\n", "PS_AD_FILTER_ALL")
        self.assertEqual(found[0][0], ssc.CHECK)
        self.assertIn("(-Filter *)", found[0][3])
        found = self.one("Get-ADUser -Filter * | Where-Object { $_.A }\n", "PS_AD_FILTER_ALL")
        self.assertEqual(found[0][0], ssc.BLOCKING)

    def test_ad_properties_all(self):
        found = self.one("Get-ADUser -Filter $f -Properties *\n", "PS_AD_ALL_PROPERTIES")
        self.assertEqual(found[0][0], ssc.BLOCKING)

    def test_ad_filter_injection(self):
        found = self.one("param([string]$N)\nGet-ADUser -Filter \"name -eq '$N'\"\n", "PS_AD_FILTER_INJECTION")
        self.assertIn("(-Filter)", found[0][3])
        found = self.one("param([string]$N)\nGet-ADUser -LDAPFilter \"(cn=$N)\"\n", "PS_AD_FILTER_INJECTION")
        self.assertIn("(-LDAPFilter)", found[0][3])

    def test_ad_filter_safe_forms(self):
        self.assertEqual(self.one("Get-ADUser -Filter 'name -eq $n'\n", "PS_AD_FILTER_INJECTION"), [])
        text = "Get-ADUser -LDAPFilter \"(cn=$(Escape-Ldap $n))\"\n"
        self.assertEqual(self.one(text, "PS_AD_FILTER_INJECTION"), [])

    def test_ad_filter_expression(self):
        self.assertTrue(self.one("param([string]$A)\nGet-ADUser -Filter (\"name -eq '\" + $A + \"'\")\n", "PS_AD_FILTER_INJECTION"))

    def test_non_ad_command_ignored(self):
        self.assertEqual(ps("Get-Thing -Filter *\n"), [])

    def test_win32_product(self):
        self.assertEqual(codes(self.one("Get-CimInstance Win32_Product\n", "PS_WIN32_PRODUCT")),
                         [(1, "PS_WIN32_PRODUCT")])
        self.assertEqual(self.one("# Win32_Product\n", "PS_WIN32_PRODUCT"), [])

    # --- loops
    def test_sleep_without_loop(self):
        found = self.one("Restart-Computer $c\nStart-Sleep 5\nInvoke-Command $c { hostname }\n", "PS_SLEEP_WITHOUT_LOOP")
        self.assertEqual((found[0][0], found[0][1]), (ssc.CHECK, 2))
        self.assertEqual(self.one("sleep 5\n", "PS_SLEEP_WITHOUT_LOOP"), [])   # nothing it waits for

    def test_sleep_in_loop_ok(self):
        self.assertEqual(self.one("while ($x) {\n  Start-Sleep 1\n}\n", "PS_SLEEP_WITHOUT_LOOP"), [])

    def test_array_plus_equals_in_loop(self):
        text = "$a = @()\nforeach ($i in $b) {\n  $a += $i\n}\n"
        found = self.one(text, "PS_ARRAY_PLUS_EQUALS")
        self.assertEqual(codes(found), [(3, "PS_ARRAY_PLUS_EQUALS")])
        self.assertIn("$a +=", found[0][3])

    def test_array_plus_equals_outside_loop_or_other_variable(self):
        self.assertEqual(self.one("$a = @()\n$a += 1\n", "PS_ARRAY_PLUS_EQUALS"), [])
        self.assertEqual(self.one("$n = 0\nforeach ($i in $b) {\n $n += 1\n}\n", "PS_ARRAY_PLUS_EQUALS"), [])

    # --- install
    def test_unpinned_install(self):
        found = self.one("Install-Module Foo\n", "PS_UNPINNED_INSTALL")
        self.assertIn("Install-Module without", found[0][3])
        self.assertEqual(self.one("Install-Module Foo -RequiredVersion 1.0\n", "PS_UNPINNED_INSTALL"), [])

    def test_update_module(self):
        self.assertTrue(self.one("Update-Module Foo\n", "PS_UNPINNED_INSTALL"))
        self.assertEqual(self.one("Update-Module Foo -RequiredVersion 1.0\n", "PS_UNPINNED_INSTALL"), [])

    def test_package_manager_install(self):
        found = self.one("choco install git\n", "PS_UNPINNED_INSTALL")
        self.assertIn("choco install without", found[0][3])
        self.assertTrue(self.one("winget upgrade x\n", "PS_UNPINNED_INSTALL"))
        self.assertEqual(self.one("choco install git --version 2.0\n", "PS_UNPINNED_INSTALL"), [])
        self.assertEqual(self.one("winget install x -v 1.0\n", "PS_UNPINNED_INSTALL"), [])
        self.assertEqual(self.one("choco list\n", "PS_UNPINNED_INSTALL"), [])

    # --- credssp, temp, relative, encoding, ps7
    def test_credssp(self):
        found = self.one("Enable-WSManCredSSP -Role Client\n", "PS_CREDSSP")
        self.assertEqual((found[0][0], found[0][1]), (ssc.CHECK, 1))
        self.assertEqual(self.one("# CredSSP\n", "PS_CREDSSP"), [])

    def test_fixed_temp_name(self):
        found = self.one("$f = \"$env:TEMP\\work.txt\"\n", "PS_FIXED_TEMP_NAME")
        self.assertEqual(codes(found), [(1, "PS_FIXED_TEMP_NAME")])
        found = self.one("$f = $env:TEMP\\work.txt\n", "PS_FIXED_TEMP_NAME")
        self.assertIn("(work.txt)", found[0][3])

    def test_fixed_temp_join_path(self):
        found = self.one("$f = Join-Path $env:TEMP 'work'\n", "PS_FIXED_TEMP_NAME")
        self.assertIn("(work)", found[0][3])
        found = self.one("$f = Join-Path ([IO.Path]::GetTempPath()) 'work'\n", "PS_FIXED_TEMP_NAME")
        self.assertTrue(found)

    def test_unique_temp_names_ok(self):
        self.assertEqual(self.one("$f = Join-Path $env:TEMP ([guid]::NewGuid())\n", "PS_FIXED_TEMP_NAME"), [])
        self.assertEqual(self.one("$f = Join-Path $env:TEMP \"x$PID\"\n", "PS_FIXED_TEMP_NAME"), [])
        self.assertEqual(self.one("$f = $env:TEMP\\$name\n", "PS_FIXED_TEMP_NAME"), [])

    def test_current_folder(self):
        found = self.one("Get-Content '.\\a.txt'\n", "PS_CURRENT_FOLDER")
        self.assertEqual((found[0][0], found[0][1]), (ssc.CHECK, 1))
        self.assertIn(".\\a.txt", found[0][3])
        self.assertTrue(self.one("Get-Content ./a.txt\n", "PS_CURRENT_FOLDER"))

    def test_current_folder_ok_forms(self):
        self.assertEqual(self.one("Get-Content (Join-Path $PSScriptRoot '.\\a.txt')\n", "PS_CURRENT_FOLDER"), [])
        self.assertEqual(self.one("Write-Host '.\\a.txt'\n", "PS_CURRENT_FOLDER"), [])

    def test_default_encoding(self):
        found = self.one("$x | Out-File a.txt\n", "PS_DEFAULT_ENCODING")
        self.assertIn("Out-File without -Encoding", found[0][3])
        self.assertEqual(self.one("$x | Out-File a.txt -Encoding UTF8\n", "PS_DEFAULT_ENCODING"), [])
        self.assertTrue(self.one("Set-Content a.txt 1\n", "PS_DEFAULT_ENCODING"))

    def test_default_encoding_redirect(self):
        found = self.one("Get-Item x > out.txt\n", "PS_DEFAULT_ENCODING")
        self.assertIn("the > redirect", found[0][3])
        self.assertEqual(self.one("Get-Item x > $null\n", "PS_DEFAULT_ENCODING"), [])
        self.assertEqual(self.one("git pull 2>&1\n", "PS_DEFAULT_ENCODING"), [])
        self.assertEqual(self.one("if ($a -ge 1) { 1 }\n", "PS_DEFAULT_ENCODING"), [])

    def test_default_encoding_skipped_for_ps7(self):
        self.assertEqual(self.one("#Requires -Version 7\n$x | Out-File a.txt\n", "PS_DEFAULT_ENCODING"), [])


class PowerShellScopeTests(unittest.TestCase):
    def test_only_changed_lines_checked(self):
        text = "$password = 'abc'\n$token = 'xyz'\n"
        self.assertEqual(codes(ps(text, changed={2})), [(2, "PS_SECRET_LITERAL")])
        self.assertEqual(ps(text, changed=set()), [])

    def test_multiline_statement_changed_on_any_line(self):
        text = "Get-ADUser `\n  -Filter *\n"
        self.assertEqual(codes(ps(text, changed={2})), [(1, "PS_AD_FILTER_ALL")])

    def test_empty_and_blank_text(self):
        self.assertEqual(ps(""), [])
        self.assertEqual(ps("\n\n   \n"), [])

    def test_crlf_and_bom(self):
        text = "\ufeff$password = 'abc'\r\nWrite-Host 1\r\n"
        findings = run_checks(ssc.check_powershell_file, text, "a.ps1", False)
        self.assertIn((1, "PS_SECRET_LITERAL"), codes(findings))

    def test_crlf_here_string(self):
        text = "$a = @'\r\n$password = 'abc'\r\n'@\r\n"
        self.assertEqual(run_checks(ssc.check_powershell_file, text, "a.ps1", False), [])


class PowerShellFileLevelTests(unittest.TestCase):
    def level(self, text, code, changed=None, **kwargs):
        return [item for item in ps(text, changed=changed, **kwargs) if item[2] == code]

    def test_tls12_missing(self):
        found = self.level("Invoke-WebRequest https://example.com/x\n", "PS_TLS12")
        self.assertEqual((found[0][0], found[0][1]), (ssc.CHECK, 1))

    def test_tls12_present_or_ps7(self):
        text = "[Net.ServicePointManager]::SecurityProtocol = 3072\nInvoke-WebRequest https://example.com/x\n"
        self.assertEqual(self.level(text, "PS_TLS12"), [])
        self.assertEqual(self.level("#Requires -Version 7\nInvoke-WebRequest https://example.com/x\n", "PS_TLS12"), [])

    def test_tls12_reported_on_first_web_line_only_when_changed(self):
        text = "Write-Host 1\nInvoke-WebRequest https://example.com/x\nInvoke-RestMethod https://example.com/y\n"
        self.assertEqual(codes(self.level(text, "PS_TLS12")), [(2, "PS_TLS12")])
        self.assertEqual(self.level(text, "PS_TLS12", changed={3}), [])

    def test_download_without_hash(self):
        text = "[Net.ServicePointManager]::SecurityProtocol = 1\nInvoke-WebRequest https://example.com/x -OutFile y.zip\nExpand-Archive y.zip z\n"
        self.assertEqual(codes(self.level(text, "PS_DOWNLOAD_NO_HASH")), [(2, "PS_DOWNLOAD_NO_HASH")])

    def test_download_with_hash(self):
        for check in ("Get-FileHash y", "Get-AuthenticodeSignature y", "$h = [Security.Cryptography.SHA256]::Create()"):
            text = "Invoke-WebRequest https://example.com/x -OutFile y.zip\nExpand-Archive y.zip z\n" + check + "\n"
            self.assertEqual(self.level(text, "PS_DOWNLOAD_NO_HASH"), [], check)

    def test_download_hash_only_in_comment_does_not_count(self):
        text = "Invoke-WebRequest https://example.com/x -OutFile y.zip\nExpand-Archive y.zip z\n# SHA256 compared\n"
        self.assertEqual(len(self.level(text, "PS_DOWNLOAD_NO_HASH")), 1)

    def test_download_not_changed(self):
        text = "Invoke-WebRequest https://example.com/x -OutFile y\nWrite-Host 1\n"
        self.assertEqual(self.level(text, "PS_DOWNLOAD_NO_HASH", changed={2}), [])

    def test_progress(self):
        found = self.level("Expand-Archive a b\n", "PS_PROGRESS")
        self.assertIn("Expand-Archive is many times slower", found[0][3])
        self.assertEqual(found[0][1], 1)

    def test_progress_preference_set_or_ps7(self):
        self.assertEqual(self.level("$ProgressPreference = 'SilentlyContinue'\nExpand-Archive a b\n", "PS_PROGRESS"), [])
        self.assertEqual(self.level("#Requires -Version 7\nExpand-Archive a b\n", "PS_PROGRESS"), [])

    def test_progress_not_changed(self):
        self.assertEqual(self.level("Expand-Archive a b\nx\n", "PS_PROGRESS", changed={2}), [])

    def test_ad_no_server(self):
        text = "Get-ADUser -Identity a\nSet-ADUser -Identity a\n"
        self.assertEqual(codes(self.level(text, "PS_AD_NO_SERVER")), [(2, "PS_AD_NO_SERVER")])

    def test_ad_no_server_ok_cases(self):
        self.assertEqual(self.level("Get-ADUser a -Server dc\nSet-ADUser a\n", "PS_AD_NO_SERVER"), [])
        self.assertEqual(self.level("$PSDefaultParameterValues['*-AD*:Server'] = 'dc'\nGet-ADUser a\nSet-ADUser a\n",
                                    "PS_AD_NO_SERVER"), [])
        self.assertEqual(self.level("Set-ADUser a\n", "PS_AD_NO_SERVER"), [])   # no read: nothing is mixed
        self.assertEqual(self.level("Get-ADUser a\nSet-ADUser a\n", "PS_AD_NO_SERVER", changed={1}), [])


class BashHelperTests(unittest.TestCase):
    def test_strip_bash_comment(self):
        self.assertEqual(ssc.strip_bash_comment("a # c"), "a ")
        self.assertEqual(ssc.strip_bash_comment("# c"), "")
        self.assertEqual(ssc.strip_bash_comment("a;# c"), "a;")
        self.assertEqual(ssc.strip_bash_comment("a\t#c"), "a\t")
        self.assertEqual(ssc.strip_bash_comment("echo 'a # b'"), "echo 'a # b'")
        self.assertEqual(ssc.strip_bash_comment('echo "a # b" # c'), 'echo "a # b" ')
        self.assertEqual(ssc.strip_bash_comment("echo a#b"), "echo a#b")
        self.assertEqual(ssc.strip_bash_comment(""), "")
        self.assertEqual(ssc.strip_bash_comment("echo \"it's\" # x"), "echo \"it's\" ")


class BashStrictModeTests(unittest.TestCase):
    def strict(self, text, **kwargs):
        found = sh(text, is_new=True, **kwargs)
        return [item for item in found if item[2] == "SH_NO_STRICT"]

    # steps whose failure goes unnoticed without set -e: a list of up to 3 independent commands is no finding
    STEPS = "cd /srv/app\ngit pull\nmake install\nsystemctl restart app\n"

    def test_full_forms_pass(self):
        for line in ("set -euo pipefail", "set -eu -o pipefail", "set -e -u -o pipefail", "set -u -e -o pipefail",
                     "set -o errexit -o nounset -o pipefail", "set -eo pipefail -u", "  set -euo pipefail",
                     "set -euo pipefail; echo", "set -e -o nounset -o pipefail", "set -ue -opipefail -o pipefail"):
            self.assertEqual(self.strict("#!/bin/bash\n" + line + "\n" + self.STEPS), [], line)

    def test_sourced_snippet_without_shebang_is_no_finding(self):
        with tempfile.TemporaryDirectory() as folder:
            run = lambda *args: subprocess.run(["git", "-C", folder] + list(args), capture_output=True, check=True)
            run("init", "-q")
            Path(folder, "env.sh").write_text("export A=1\n")
            Path(folder, "run.sh").write_text("#!/bin/bash\nsource ./env.sh\n")
            Path(folder, "tool.sh").write_text(self.STEPS)
            os.chmod(Path(folder, "env.sh"), 0o755)
            os.chmod(Path(folder, "tool.sh"), 0o755)
            run("add", "-A")
            cwd = os.getcwd()
            os.chdir(folder)
            try:
                self.assertEqual(self.strict("export A=1\n", path="env.sh"), [])   # executable, but sourced by name
                self.assertTrue(self.strict(self.STEPS, path="tool.sh"))           # nobody sources it
                os.chmod("tool.sh", 0o644)
                self.assertTrue(self.strict(self.STEPS, path="tool.sh"))           # 644 too: a new script is 644
                self.assertTrue(self.strict("#!/bin/bash\nexport A=1\n" + self.STEPS, path="env.sh"))   # a shebang: a script
            finally:
                os.chdir(cwd)

    def test_missing_everything(self):
        found = self.strict("#!/bin/bash\n" + self.STEPS)
        self.assertEqual(codes(found), [(1, "SH_NO_STRICT")])
        self.assertEqual(found[0][3], "new bash script without set -e: a failed step does not stop it "
                                      "(missing: -e -u -o pipefail).")
        self.assertEqual(found[0][0], ssc.CHECK)   # a missing option is a standard, the reviewer judges the script

    def test_short_independent_commands_are_no_finding(self):
        self.assertEqual(self.strict("#!/bin/bash\necho 1\n"), [])
        self.assertEqual(self.strict("#!/bin/bash\ngit pull\nmake install\n"), [])

    def test_set_e_without_u_or_pipefail_is_no_finding(self):   # only set -e is asked for
        self.assertEqual(self.strict("set -eu\n" + self.STEPS), [])
        self.assertEqual(self.strict("set -e -o pipefail\n" + self.STEPS), [])

    def test_missing_e_names_the_other_missing_options(self):
        found = self.strict("set -u\n" + self.STEPS)
        self.assertIn("(missing: -e -o pipefail)", found[0][3])

    def test_pipefail_without_e_is_no_finding(self):
        self.assertEqual(self.strict("set -uo pipefail\n" + self.STEPS), [])

    def test_long_names_errexit_nounset(self):
        self.assertEqual(self.strict("set -o errexit\nset -o nounset\nset -o pipefail\n" + self.STEPS), [])
        self.assertEqual(self.strict("set -o errexit -o pipefail\n" + self.STEPS), [])
        found = self.strict("set -o nounset\n" + self.STEPS)
        self.assertIn("(missing: -e -o pipefail)", found[0][3])

    def test_options_split_over_lines(self):
        self.assertEqual(self.strict("set -e\nset -u\nset -o pipefail\n"), [])

    def test_plus_options_do_not_count(self):
        found = self.strict("set +u\nset +o pipefail\n" + self.STEPS)
        self.assertIn("-e -u -o pipefail", found[0][3])
        # set +e: the script chose to go on after a failed step
        self.assertEqual(self.strict("set +e\nset +u\nset +o pipefail\n" + self.STEPS), [])

    def test_set_in_comment_does_not_count(self):
        found = self.strict("# set -euo pipefail\n" + self.STEPS)
        self.assertEqual(len(found), 1)

    def test_set_after_separator_ignored(self):
        found = self.strict("set -u; echo -e -o pipefail\n" + self.STEPS)
        self.assertIn("(missing: -e -o pipefail)", found[0][3])

    def test_set_with_positional(self):
        found = self.strict("set -- a b\n" + self.STEPS)
        self.assertEqual(len(found), 1)

    def test_empty_file_has_no_step_to_stop(self):
        self.assertEqual(self.strict(""), [])

    def test_old_file_not_checked(self):
        self.assertEqual([i for i in sh("echo\n", is_new=False) if i[2] == "SH_NO_STRICT"], [])

    def test_crlf(self):
        self.assertEqual(self.strict("#!/bin/bash\r\nset -euo pipefail\r\necho\r\n"), [])

    def test_posix_sh_is_not_bash(self):
        self.assertEqual(self.strict("#!/bin/sh\n" + self.STEPS), [])
        self.assertTrue(self.strict("#!/bin/bash\n" + self.STEPS))

    def test_bom(self):
        self.assertEqual(self.strict("\ufeff#!/bin/bash\nset -euo pipefail\n"), [])

    def test_check_bash_strict_mode_direct(self):
        findings = ssc.StandaloneFindings()
        checker = ssc.ScriptChecker("x.sh", set(), True, findings)
        ssc.check_bash_strict_mode(checker, ["set -euo pipefail"])
        self.assertEqual(findings.findings, [])
        ssc.check_bash_strict_mode(checker, [])
        self.assertEqual(findings.findings, [])   # nothing to stop
        ssc.check_bash_strict_mode(checker, BashStrictModeTests.STEPS.splitlines())
        self.assertEqual(findings.findings[0][3], "SH_NO_STRICT")


class BashLineTests(unittest.TestCase):
    def one(self, text, code, **kwargs):
        return [item for item in sh(text, **kwargs) if item[2] == code]

    def test_curl_pipe_shell(self):
        for line in ("curl -fsSL https://x | bash", "wget -qO- https://x | sh", "curl https://x | sudo -E bash",
                     "curl https://x | sudo sh", "curl https://x | zsh"):
            found = self.one(line + "\n", "SH_CURL_PIPE_SHELL")
            self.assertEqual(codes(found), [(1, "SH_CURL_PIPE_SHELL")], line)
            self.assertEqual(found[0][0], ssc.BLOCKING)

    def test_curl_to_file_ok(self):
        self.assertEqual(self.one("curl -fsS https://x -o f\n", "SH_CURL_PIPE_SHELL"), [])
        self.assertEqual(self.one("curl -fsS https://x | tee f\n", "SH_CURL_PIPE_SHELL"), [])

    def test_insecure_tls(self):
        cases = {"curl -fk https://x": "curl -k", "curl --insecure -f https://x": "curl -k",
                 "wget --no-check-certificate x": "wget --no-check-certificate",
                 "GIT_SSL_NO_VERIFY=1 git pull": "GIT_SSL_NO_VERIFY",
                 "git config http.sslVerify false": "git http.sslVerify false",
                 "PYTHONHTTPSVERIFY=0 python x": "PYTHONHTTPSVERIFY=0",
                 "NODE_TLS_REJECT_UNAUTHORIZED=0 node x": "NODE_TLS_REJECT_UNAUTHORIZED=0"}
        for line, description in cases.items():
            found = self.one(line + "\n", "SH_INSECURE_TLS")
            self.assertEqual(len(found), 1, line)
            self.assertIn(description, found[0][3], line)

    def test_secure_tls_ok(self):
        self.assertEqual(self.one("curl -fsS https://x\n", "SH_INSECURE_TLS"), [])
        self.assertEqual(self.one("GIT_SSL_NO_VERIFY=0 git pull\n", "SH_INSECURE_TLS"), [])

    def test_http_download(self):
        found = self.one("curl -f http://example.com/a.sh -o a\n", "SH_HTTP_DOWNLOAD")
        self.assertIn("(http://example.com/a.sh)", found[0][3])
        self.assertTrue(self.one("wget http://example.com/a\n", "SH_HTTP_DOWNLOAD"))

    def test_http_download_ok_forms(self):
        for line in ("curl -f http://localhost:8080/x", "curl -f http://127.0.0.1/x", "curl -f http://[::1]/x",
                     "echo http://example.com", "curl -f https://example.com"):
            self.assertEqual(self.one(line + "\n", "SH_HTTP_DOWNLOAD"), [], line)

    def test_curl_flags(self):
        # no-fail: the body is used (saved, piped, taken by $(...)); a body only printed is read by the person
        found = self.one("curl -o out https://x\n", "SH_CURL_FLAGS")
        self.assertEqual((found[0][0], found[0][1]), (ssc.CHECK, 1))
        self.assertEqual(found[0][3], "curl without --fail (an HTTP error looks like success).")
        self.assertEqual(self.one("curl https://x\n", "SH_CURL_FLAGS"), [])
        # no-max-time: only with --retry or in a polling loop
        both = self.one("curl --retry 3 -o out https://x\n", "SH_CURL_FLAGS")
        self.assertEqual([item[3] for item in both], ["curl without --fail (an HTTP error looks like success).",
                                                      "curl without --max-time (a hung request never lets the retry loop give up)."])
        self.assertTrue(self.one("while true; do curl -f $url; sleep 1; done\n", "SH_CURL_FLAGS"))
        for line in ("curl -f --max-time 10 --retry 3 -o o https://x", "curl -fsS -m 5 --retry 3 -o o https://x",
                     "curl --fail --max-time=3 --retry 3 -o o https://x", "curl --fail-with-body -m10 --retry 3 -o o https://x",
                     "curl -sSf --max-time 9 --retry 3 -o o https://x",
                     "code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 --retry 3 https://x)"):
            self.assertEqual(self.one(line + "\n", "SH_CURL_FLAGS"), [], line)
        # the message names only what is missing: -w '%{http_code}' checks the status itself (script standard :107)
        only_time = self.one("code=$(curl -s -o /dev/null -w '%{http_code}' --retry 3 https://x)\n", "SH_CURL_FLAGS")
        self.assertEqual([item[3] for item in only_time],
                         ["curl without --max-time (a hung request never lets the retry loop give up)."])

    def test_curl_flags_not_for_other_words(self):
        self.assertEqual(self.one("curlx https://x\n", "SH_CURL_FLAGS"), [])
        self.assertEqual(self.one("echo curl\n", "SH_CURL_FLAGS"), [])
        for line in ("apt-get install -y curl wget", "command -v curl >/dev/null", 'echo "curl https://x"',
                     "curl --version", "curl -V | head -1"):
            self.assertEqual(self.one(line + "\n", "SH_CURL_FLAGS"), [], line)
        for line in ("x=$(curl https://x)", "sudo curl -o a https://x", "if true; then curl -o a https://x; fi"):
            self.assertTrue(self.one(line + "\n", "SH_CURL_FLAGS"), line)

    def test_world_writable(self):
        for line in ("chmod 777 f", "chmod -R 777 d", "chmod 0777 f", "chmod a+w f", "chmod o+w f", "chmod a+rwx f",
                     "chmod ugo+rwx f", "chmod o+rwx f"):
            self.assertEqual(len(self.one(line + "\n", "SH_WORLD_WRITABLE")), 1, line)
        for line in ("chmod 750 f", "chmod u+x f", "chmod 7777 f", "chmod 644 f"):
            self.assertEqual(self.one(line + "\n", "SH_WORLD_WRITABLE"), [], line)

    def test_secret_literal(self):
        found = self.one("DB_PASSWORD=hunter2\n", "SH_SECRET_LITERAL")
        self.assertEqual(codes(found), [(1, "SH_SECRET_LITERAL")])
        self.assertIn("(DB_PASSWORD)", found[0][3])
        self.assertTrue(self.one("export API_KEY='q7Zr2mXw'\n", "SH_SECRET_LITERAL"))
        self.assertTrue(self.one("local token=q7Zr2mXw\n", "SH_SECRET_LITERAL"))
        self.assertTrue(self.one("readonly SECRET=\"q7Zr2mXw\"\n", "SH_SECRET_LITERAL"))
        for line in ("export API_KEY='abcdef'", "local token=abc"):   # a typed sequence, up to 3 characters: a sample
            self.assertEqual(self.one(line + "\n", "SH_SECRET_LITERAL"), [], line)

    def test_secret_non_literals(self):
        for line in ("PASSWORD=$1", "PASSWORD=${X}", "PASSWORD=", "PASSWORD=ab", "PASSWORD_FILE=/etc/x",
                     "TOKEN_URL=abc", "TOKEN=$(cat f)", "NAME=abc", "echo PASSWORD=abc"):
            self.assertEqual(self.one(line + "\n", "SH_SECRET_LITERAL"), [], line)

    def test_fixed_tmp(self):
        self.assertEqual(self.one("echo x > /tmp/out.txt\n", "SH_FIXED_TMP", path="tests/read-logs.sh"), [])
        self.assertEqual(self.one("ansible all -m copy -a 'src=a dest=/tmp/a'\n", "SH_FIXED_TMP"), [])
        found = self.one("echo x > /tmp/out.txt\n", "SH_FIXED_TMP")
        self.assertEqual((found[0][0], found[0][1]), (ssc.CHECK, 1))
        self.assertIn("(/tmp/out.txt)", found[0][3])

    def test_fixed_tmp_ok(self):
        self.assertEqual(self.one("d=$(mktemp -d)\necho x > /tmp/out.txt\n", "SH_FIXED_TMP"), [])
        self.assertEqual(self.one("echo x > /tmp/$name\n", "SH_FIXED_TMP"), [])
        self.assertEqual(self.one("echo x > ${TMPDIR}/a\n", "SH_FIXED_TMP"), [])

    def test_eval_is_no_finding(self):
        # script-standard has no line about eval: eval set -- "$getopt_out" is the getopt idiom
        self.assertEqual(self.one("eval set -- \"$getopt_out\"\neval $cmd\n", "SH_EVAL"), [])

    def test_curl_package_name_is_no_call(self):
        self.assertEqual(self.one("apt-get install -y \\\n    curl \\\n    git\n", "SH_CURL_FLAGS"), [])
        self.assertTrue(self.one("curl -o a $url\n", "SH_CURL_FLAGS"))

    def test_only_changed_lines(self):
        text = "chmod 777 a\nchmod 777 b\n"
        self.assertEqual(codes(sh(text, changed={2})), [(2, "SH_WORLD_WRITABLE")])
        self.assertEqual(sh(text, changed=set()), [])

    def test_blank_and_comment_lines_skipped(self):
        self.assertEqual(sh("\n   \n# chmod 777 a\n"), [])

    def test_empty_and_crlf(self):
        self.assertEqual(sh(""), [])
        found = run_checks(ssc.check_bash_file, "chmod 777 a\r\nls\r\n", "a.sh", False)
        self.assertEqual(codes(found), [(1, "SH_WORLD_WRITABLE")])


class BashRecursiveDeleteTests(unittest.TestCase):
    def rm(self, text, **kwargs):
        return [item for item in sh(text, **kwargs) if item[2] == "SH_RM_RF_VARIABLE"]

    def test_unguarded_variable(self):
        self.assertEqual(self.rm("rm -rf $dir\n"), [])   # empty: rm gets no argument and deletes nothing
        found = self.rm("rm -rf $dir/\n")
        self.assertEqual(codes(found), [(1, "SH_RM_RF_VARIABLE")])
        self.assertIn("rm -r of $dir without", found[0][3])
        self.assertEqual(found[0][0], ssc.BLOCKING)

    def test_forms(self):
        for line in ("rm -rf \"$dir/x\"", "rm -r ${dir}/", "sudo rm -fr $d/", "rm -R $d/", "rm --recursive $d/",
                     "x && rm -rf $d/", "if a; then rm -rf $d/; fi", "for i in a; do rm -rf $d/; done",
                     "rm -f -r $d/", "rm -rf -- $d/", "rm -rf \"$dir\"/*"):
            self.assertEqual(len(self.rm(line + "\n")), 1, line)

    def test_root(self):
        found = self.rm("rm -rf /\n")
        self.assertIn("rm -r of / without", found[0][3])
        self.assertTrue(self.rm("rm -rf /*\n"))
        self.assertTrue(self.rm("rm -rf '/'\n"))
        self.assertTrue(self.rm("rm -rf \"/\" ;\n"))

    def test_guarded_ok(self):
        self.assertEqual(self.rm("rm -rf \"${dir:?}\"\n"), [])
        self.assertEqual(self.rm("rm -rf -- \"${a:?}/${b:?}\"\n"), [])

    def test_literal_and_defaulted_variable(self):
        for text in ("DOWNLOAD_FOL=./download\nrm -rf ${DOWNLOAD_FOL}\n",
                     "DIST_DIR=${DIST_DIR:-./dist}\nrm -rf $DIST_DIR/\n", "local d='/opt/x'\nrm -rf \"$d/\"\n",
                     "D=${D:-$HOME}\nrm -rf $D/\n"):   # $HOME is never empty
            self.assertEqual(self.rm(text), [], text)
        for text in ("D=./a\nD=$1\nrm -rf $D/\n", "D=\nrm -rf $D/\n", "D=${D:-}\nrm -rf $D/\n", "rm -rf $D/\n"):
            self.assertTrue(self.rm(text), text)

    def test_checked_variable_and_fixed_name_part(self):
        for text in ("[ -n \"$dir\" ] && rm -rf \"$dir\"\n", "if [ -d \"$build\" ]; then\n  rm -rf \"$build\"\nfi\n",
                     "test -e $x || exit 0\nrm -rf $x\n", "rm -r shop-python-$v\n", "rm -rf \"${f}.sig\"\n",
                     "rm -rf \"$prefix-cache\"\n"):
            self.assertEqual(self.rm(text), [], text)
        for text in ("[ -z \"$x\" ]\nrm -rf \"$dir/\"\n", "rm -rf \"/srv/$name\"\n", "rm -rf $a/*\n"):
            self.assertTrue(self.rm(text), text)

    def test_partially_guarded(self):
        found = self.rm("rm -rf \"${a:?}/$b\"\n")
        self.assertIn("rm -r of $b without", found[0][3])

    def test_literal_path_ok(self):
        self.assertEqual(self.rm("rm -rf /var/cache/x\n"), [])
        self.assertEqual(self.rm("rm -f $x\n"), [])

    def test_mktemp_variable_ok(self):
        self.assertEqual(self.rm("work=$(mktemp -d)\nrm -rf \"$work\"\n"), [])
        self.assertEqual(self.rm("local work=\"$(mktemp -d)\"\nrm -rf $work\n"), [])
        self.assertEqual(len(self.rm("work=$(mktemp -d)\nrm -rf $other/\n")), 1)

    def test_only_args_before_separator(self):
        self.assertEqual(self.rm("rm -rf /var/x && echo $y\n"), [])
        self.assertEqual(self.rm("rm -rf /var/x; echo $y\n"), [])
        self.assertEqual(self.rm("rm -rf /var/x | cat $y\n"), [])

    def test_check_bash_recursive_delete_direct(self):
        findings = ssc.StandaloneFindings()
        checker = ssc.ScriptChecker("x.sh", {1}, False, findings)
        ssc.check_bash_recursive_delete(checker, 1, "rm -rf $a", {"a"})
        self.assertEqual(findings.findings, [])
        ssc.check_bash_recursive_delete(checker, 1, "echo hi", set())
        self.assertEqual(findings.findings, [])


class AnsibleTests(unittest.TestCase):
    def one(self, text, code, **kwargs):
        return [item for item in an(text, **kwargs) if item[2] == code]

    def test_cert_validation(self):
        for line, description in (("validate_certs: false", "validate_certs: false"),
                                  ("  - validate_certs: no", "validate_certs: false"),
                                  ("validate_certs: 'False'", "validate_certs: false"),
                                  ("validate_certs: 0", "validate_certs: false"),
                                  ("ansible_winrm_server_cert_validation: ignore", "certificate validation: ignore"),
                                  ("ansible_psrp_cert_validation=ignore", "certificate validation: ignore")):
            found = self.one(line + "\n", "ANSIBLE_NO_CERT_CHECK")
            self.assertEqual(len(found), 1, line)
            self.assertIn(description, found[0][3], line)
            self.assertEqual(found[0][0], ssc.BLOCKING)

    def test_cert_validation_ok(self):
        self.assertEqual(self.one("validate_certs: true\n", "ANSIBLE_NO_CERT_CHECK"), [])
        self.assertEqual(self.one("validate_certs: false # because\n", "ANSIBLE_NO_CERT_CHECK").__len__(), 1)
        self.assertEqual(self.one("# validate_certs: false\n", "ANSIBLE_NO_CERT_CHECK"), [])
        self.assertEqual(self.one("validate_certs: \"{{ v }}\"\n", "ANSIBLE_NO_CERT_CHECK"), [])

    def test_legacy_module(self):
        found = self.one("- win_domain_user:\n    name: x\n", "ANSIBLE_LEGACY_MODULE")
        self.assertIn("old module win_domain_user (", found[0][3])
        self.assertTrue(self.one("  community.windows.win_domain_group:\n", "ANSIBLE_LEGACY_MODULE"))
        self.assertTrue(self.one("win_domain:\n", "ANSIBLE_LEGACY_MODULE"))
        self.assertEqual(self.one("microsoft.ad.user:\n", "ANSIBLE_LEGACY_MODULE"), [])

    def test_plain_secret(self):
        found = self.one("password: hunter2\n", "ANSIBLE_PLAIN_SECRET")
        self.assertEqual(codes(found), [(1, "ANSIBLE_PLAIN_SECRET")])
        self.assertIn("(password)", found[0][3])
        self.assertTrue(self.one("  db_password: abc\n", "ANSIBLE_PLAIN_SECRET"))
        self.assertTrue(self.one("- api_key: abc\n", "ANSIBLE_PLAIN_SECRET"))
        self.assertTrue(self.one("token: 'abc'\n", "ANSIBLE_PLAIN_SECRET"))

    def test_plain_secret_ok_values(self):
        for line in ("password: \"{{ vault_pw }}\"", "password: '{{ x }}'", "password: {{ x }}", "password: !vault |",
                     "password: |", "password: >", "password:", "password: ~", "password: null", "password: ''",
                     'password: ""', "password: true", "password: no", "password: ${{ secrets.X }}",
                     "update_password: always", "password_expired: yes", "name: x"):
            self.assertEqual(self.one(line + "\n", "ANSIBLE_PLAIN_SECRET"), [], line)

    def test_locked_password_is_not_secret(self):
        for line in ("password: '*'", "password: '!'", 'password: "!!"', "password: *"):
            self.assertEqual(self.one(line + "\n", "ANSIBLE_PLAIN_SECRET"), [], line)
        task = "- ansible.builtin.user:\n    name: x\n    password: '*'\n"
        self.assertEqual(self.one(task, "ANSIBLE_SECRET_NO_LOG"), [])
        self.assertTrue(self.one("- ansible.builtin.uri:\n    url: x\n    body:\n      password: abc\n",
                                 "ANSIBLE_SECRET_NO_LOG"))

    def test_module_masks_its_own_secret_parameter(self):
        task = "- theforeman.foreman.activation_key:\n    password: \"{{ foreman_password }}\"\n"
        self.assertEqual(self.one(task, "ANSIBLE_SECRET_NO_LOG"), [])
        self.assertEqual(self.one("- ansible.builtin.uri:\n    password: abc\n", "ANSIBLE_SECRET_NO_LOG",
                                  path="tests/integration/targets/x/tasks/main.yml"), [])

    def test_shell_loop_per_object_command(self):
        text = "- shell: kubectl annotate pv {{ item }} x=y\n  loop: '{{ pvs }}'\n"
        self.assertEqual(self.one(text, "ANSIBLE_SHELL_IN_LOOP"), [])
        self.assertTrue(self.one("- win_shell: Set-Item {{ item }}\n  loop: [1]\n", "ANSIBLE_SHELL_IN_LOOP"))

    def test_placeholder_and_example_secrets(self):
        for value in ("'xxxxxxxxxxx'", "'******'", "'%p'", "'${ACCOUNT_USER_PASSWORD}'", "'<password>'",
                      "\"{{ lookup('x') }}@TODO\"", "'secret@TODO'", "\"your/slack/token\"",
                      "'your_password_here'"):
            self.assertEqual(self.one("password: " + value + "\n", "ANSIBLE_PLAIN_SECRET"), [], value)
        self.assertEqual(self.one("password: hunter2\n", "ANSIBLE_PLAIN_SECRET",
                                  path="docs/ansible/roles/x/examples/host.yml"), [])
        self.assertEqual(self.one("- Password: 'password'\n", "ANSIBLE_PLAIN_SECRET"), [])
        self.assertTrue(self.one("token: 'password'\n", "ANSIBLE_PLAIN_SECRET"))
        for value in ("hunter2", "'xx'", "'%pass%'", "'p@ss'", "'yours3cret'"):
            self.assertTrue(self.one("password: " + value + "\n", "ANSIBLE_PLAIN_SECRET"), value)

    def test_pass_directive_address_is_no_secret(self):
        for text in ("proxy_pass: 'http://kibana'\n", "kibana_nginx_proxy_pass: http://127.0.0.1:5601/\n",
                     "fastcgi_pass: unix:/run/php/fpm.sock\n", "uwsgi_pass: app:8000\n",
                     "proxy_pass: 'http://127.0.0.1:{{ shop__http_port }}'\n"):
            self.assertEqual(self.one(text, "ANSIBLE_PLAIN_SECRET"), [], text)
        for text in ("proxy_pass: 'http://admin:hunter2@kibana'\n", "db_pass: hunter2\n", "smtp_pass: 'mail:25x'\n"):
            self.assertTrue(self.one(text, "ANSIBLE_PLAIN_SECRET"), text)

    def test_test_playbooks_skip_secret_and_loop(self):
        self.assertEqual(self.one("password: hunter2\n", "ANSIBLE_PLAIN_SECRET", path="molecule/default/converge.yml"), [])
        self.assertEqual(self.one("password: hunter2\n", "ANSIBLE_PLAIN_SECRET", path="roles/x/tests/test.yml"), [])
        self.assertTrue(self.one("password: hunter2\n", "ANSIBLE_PLAIN_SECRET", path="roles/contests/tasks/main.yml"))
        loop = "- win_shell: Set-Item {{ item }}\n  loop: [1, 2]\n"
        self.assertEqual(self.one(loop, "ANSIBLE_SHELL_IN_LOOP", path="molecule/default/verify.yml"), [])
        self.assertTrue(self.one(loop, "ANSIBLE_SHELL_IN_LOOP"))

    def test_crypt_hash_is_not_plain_secret(self):
        for line in ("password: '$1$salt$hash'", 'password: "$6$rounds$abc"', "password: $y$j9T$abc"):
            self.assertEqual(self.one(line + "\n", "ANSIBLE_PLAIN_SECRET"), [], line)
        self.assertTrue(self.one("password: '1$notahash'\n", "ANSIBLE_PLAIN_SECRET"))

    def test_shell_loop_delegated_per_item(self):
        text = "- win_shell: Get-Item x\n  delegate_to: '{{ item }}'\n  loop: '{{ groups.dc }}'\n"
        self.assertEqual(self.one(text, "ANSIBLE_SHELL_IN_LOOP"), [])
        text = "- win_shell: Set-Item {{ item }}\n  delegate_to: dc1\n  loop: [1, 2]\n"
        self.assertTrue(self.one(text, "ANSIBLE_SHELL_IN_LOOP"))

    def test_gather_facts_needed_by_template(self):
        self.assertEqual(self.one("- hosts: all\n  tasks:\n    - template: src=a.j2 dest=/etc/a\n",
                                  "ANSIBLE_GATHER_FACTS"), [])

    def test_quoted_yes_password_is_secret(self):
        self.assertTrue(self.one("password: 'yes'\n", "ANSIBLE_PLAIN_SECRET"))

    def test_gather_facts(self):
        self.assertEqual(self.one("- hosts: all\n  tasks: []\n", "ANSIBLE_GATHER_FACTS"), [])   # an empty play
        text = "- hosts: all\n  tasks:\n    - copy: src=a dest=/b\n"
        found = self.one(text, "ANSIBLE_GATHER_FACTS")
        self.assertEqual((found[0][0], found[0][1]), (ssc.CHECK, 1))
        self.assertEqual(self.one("- hosts: all\n  gather_facts: false\n", "ANSIBLE_GATHER_FACTS"), [])

    def test_gather_facts_line_is_hosts_line(self):
        found = self.one("- name: x\n  hosts: all\n  tasks:\n    - copy: src=a dest=/b\n", "ANSIBLE_GATHER_FACTS")
        self.assertEqual(codes(found), [(2, "ANSIBLE_GATHER_FACTS")])

    def test_gather_facts_rulebook_and_nested(self):
        self.assertEqual(self.one("- hosts: all\n  sources:\n    - x: 1\n", "ANSIBLE_GATHER_FACTS"), [])
        self.assertEqual(self.one("- hosts: all\n  rules:\n    - x: 1\n", "ANSIBLE_GATHER_FACTS"), [])
        self.assertEqual(self.one("- block:\n    - hosts: all\n", "ANSIBLE_GATHER_FACTS"), [])

    def test_gather_facts_needed_by_play(self):
        for body in ("  tasks:\n    - debug: msg={{ ansible_distribution }}\n",
                     "  tasks:\n    - debug: var=ansible_facts.os_family\n",
                     "  roles:\n    - os_hardening\n",
                     "  tasks:\n    - ansible.builtin.include_role:\n        name: x\n",
                     "  tasks:\n    - import_tasks: a.yml\n"):
            self.assertEqual(self.one("- hosts: all\n" + body, "ANSIBLE_GATHER_FACTS"), [], body)
        connection_only = "- hosts: all\n  tasks:\n    - debug: msg={{ ansible_host }} {{ ansible_user }}\n"
        self.assertTrue(self.one(connection_only, "ANSIBLE_GATHER_FACTS"))

    def test_shell_in_loop_linux_is_no_finding(self):
        # script-standard: the loop cost is a new PowerShell process per item; a Linux command per item is a normal task
        for text in ("- name: a\n  ansible.builtin.shell: echo {{ item }}\n  loop: [1, 2]\n",
                     "- ansible.builtin.shell:\n    cmd: pg_ctlcluster {{ item }} start\n  loop: [1, 2]\n",
                     "- command: dpkg --add-architecture {{ item }}\n  with_items: [i386]\n"):
            self.assertEqual(self.one(text, "ANSIBLE_SHELL_IN_LOOP"), [], text)

    def test_shell_in_loop_two_modules_one_finding(self):
        text = "- name: a\n  win_shell: echo x\n  win_command: echo y\n  loop: [1]\n"
        self.assertEqual(codes(self.one(text, "ANSIBLE_SHELL_IN_LOOP")), [(1, "ANSIBLE_SHELL_IN_LOOP")])
        # StandaloneFindings removes duplicates, so count the raw calls of the checker
        recorder = mock.Mock()
        checker = ssc.ScriptChecker("roles/x/tasks/main.yml", {1, 2, 3, 4}, False, recorder)
        ssc.check_ansible_file(checker, dedent(text))
        self.assertEqual(recorder.add.call_count, 1)

    def test_shell_in_loop_windows_hint(self):
        text = "- name: a\n  ansible.windows.win_shell: echo {{ item }}\n  with_items: [1]\n"
        found = self.one(text, "ANSIBLE_SHELL_IN_LOOP")
        self.assertIn("win_powershell", found[0][4])

    def test_shell_in_loop_windows_by_connection(self):
        text = "ansible_connection: winrm\n- name: a\n  command: x\n  loop: [1]\n"
        found = self.one(text, "ANSIBLE_SHELL_IN_LOOP")
        self.assertIn("win_powershell", found[0][4])

    def test_shell_without_loop_ok(self):
        self.assertEqual(self.one("- name: a\n  shell: x\n", "ANSIBLE_SHELL_IN_LOOP"), [])
        self.assertEqual(self.one("- name: a\n  copy: x\n  loop: [1]\n", "ANSIBLE_SHELL_IN_LOOP"), [])

    def test_reboot_always(self):
        found = self.one("- name: r\n  ansible.builtin.reboot:\n", "ANSIBLE_REBOOT_ALWAYS")
        self.assertEqual((found[0][0], found[0][1]), (ssc.CHECK, 1))
        self.assertTrue(self.one("- win_reboot:\n", "ANSIBLE_REBOOT_ALWAYS"))
        self.assertEqual(self.one("- name: r\n  reboot:\n  when: x\n", "ANSIBLE_REBOOT_ALWAYS"), [])

    def test_secret_no_log(self):
        # uri masks its own password argument; a password in the body is logged
        self.assertEqual(self.one("- name: a\n  ansible.builtin.uri:\n    url: x\n    password: abc\n",
                                  "ANSIBLE_SECRET_NO_LOG"), [])
        text = "- name: a\n  ansible.builtin.uri:\n    url: x\n    body:\n      password: abc\n"
        found = self.one(text, "ANSIBLE_SECRET_NO_LOG")
        self.assertEqual(codes(found), [(5, "ANSIBLE_SECRET_NO_LOG")])
        self.assertEqual(found[0][3], "task with password has no no_log: true.")

    def test_secret_no_log_not_for_nested_when_no_module(self):
        text = "- name: a\n  vars:\n    password: abc\n"
        self.assertEqual(self.one(text, "ANSIBLE_SECRET_NO_LOG"), [])

    def test_secret_no_log_ok(self):
        for log in ("no_log: true", "no_log: yes", "no_log: 'true'", "no_log: \"{{ hide }}\""):
            text = "- name: a\n  ansible.builtin.uri:\n    body:\n      password: abc\n  " + log + "\n"
            self.assertEqual(self.one(text, "ANSIBLE_SECRET_NO_LOG"), [], log)
        self.assertTrue(self.one("- name: a\n  ansible.builtin.uri:\n    body:\n      password: abc\n  no_log: false\n",
                                 "ANSIBLE_SECRET_NO_LOG"))

    def test_secret_no_log_booleans_and_block_scalar(self):
        text = "- name: a\n  ansible.builtin.uri:\n    secret: true\n"
        self.assertEqual(self.one(text, "ANSIBLE_SECRET_NO_LOG"), [])
        text = "- name: a\n  ansible.builtin.shell: |\n    password: abc\n"
        self.assertEqual(self.one(text, "ANSIBLE_SECRET_NO_LOG"), [])
        text = "- name: a\n  ansible.builtin.uri:\n    password:\n"
        self.assertEqual(self.one(text, "ANSIBLE_SECRET_NO_LOG"), [])

    def test_only_changed_items(self):
        text = "- name: a\n  win_shell: echo x\n  loop: [1]\n- name: b\n  win_shell: echo y\n  loop: [1]\n"
        self.assertEqual(codes(self.one(text, "ANSIBLE_SHELL_IN_LOOP", changed={6})), [(4, "ANSIBLE_SHELL_IN_LOOP")])

    def test_empty(self):
        self.assertEqual(an(""), [])

    def test_crlf(self):
        found = run_checks(ssc.check_ansible_file, "validate_certs: false\r\n", "x/tasks/m.yml", False)
        self.assertEqual(codes(found), [(1, "ANSIBLE_NO_CERT_CHECK")])


class AnsibleHelperTests(unittest.TestCase):
    def test_yaml_items(self):
        lines = ["- a: 1", "  b: 2", "", "  # c", "- d: 3", "x: 1"]
        self.assertEqual(ssc.yaml_items(lines), [(0, 1, 0), (4, 4, 0)])

    def test_yaml_items_nested(self):
        lines = ["- a: 1", "  l:", "    - b: 2", "      c: 3", "- d: 4"]
        self.assertEqual(ssc.yaml_items(lines), [(0, 3, 0), (2, 3, 4), (4, 4, 0)])

    def test_item_keys(self):
        lines = ["- name: a", "  copy:", "    src: x", "  when: y"]
        keys = ssc.item_keys(lines, 0, 3, 0)
        self.assertEqual(set(keys), {"name", "copy", "when"})
        self.assertEqual(keys["name"], (0, "a"))
        self.assertEqual(keys["when"], (3, "y"))

    def test_item_keys_skips_lines_without_key(self):
        lines = ["- name: a", "  tags:", "    - x", "    - y z", "  when: y"]
        self.assertEqual(set(ssc.item_keys(lines, 0, 4, 0)), {"name", "tags", "when"})

    def test_item_keys_first_wins(self):
        lines = ["- a: 1", "  a: 2"]
        self.assertEqual(ssc.item_keys(lines, 0, 1, 0)["a"], (0, "1"))

    def test_is_yaml_boolean(self):
        for value in ("true", "False", "YES", "no", "On", "off"):
            self.assertTrue(ssc.is_yaml_boolean(value), value)
        for value in ("1", "'yes'", "maybe", ""):
            self.assertFalse(ssc.is_yaml_boolean(value), value)

    def test_is_secret_key(self):
        for key in ("password", "db_password", "secret", "api_key", "token", "client_secret", "private_key", "pass"):
            self.assertTrue(ssc.is_secret_key(key), key)
        for key in ("update_password", "password_expired", "pass_through", "name", "passport", "token_url"):
            self.assertFalse(ssc.is_secret_key(key), key)

    def test_block_scalar_lines(self):
        lines = ["- a: |", "    x: 1", "    y", "", "  b: 2", "  c: >-", "    z"]
        self.assertEqual(ssc.block_scalar_lines(lines, 0, 6), {1, 2, 6})

    def test_section_of_line(self):
        lines = ["collections:", "  - a.b", "roles:", "  - c"]
        self.assertEqual(ssc.section_of_line(lines, 1), "collections")
        self.assertEqual(ssc.section_of_line(lines, 3), "roles")
        self.assertIsNone(ssc.section_of_line(["  - a"], 0))


class CollectionVersionTests(unittest.TestCase):
    def pins(self, text, path="requirements.yml", changed=None):
        return [item for item in an(text, path=path, changed=changed) if item[2] == "ANSIBLE_UNPINNED_COLLECTION"]

    def test_unpinned_name_item(self):
        text = "collections:\n  - name: community.general\n  - name: ansible.posix\n    version: 1.0.0\n"
        found = self.pins(text)
        self.assertEqual(codes(found), [(2, "ANSIBLE_UNPINNED_COLLECTION")])
        self.assertEqual(found[0][3], "collection community.general without a version.")
        self.assertEqual(found[0][0], ssc.BLOCKING)

    def test_bare_item(self):
        found = self.pins("collections:\n  - community.general\n")
        self.assertEqual(codes(found), [(2, "ANSIBLE_UNPINNED_COLLECTION")])
        self.assertEqual(found[0][3], "collection community.general without a version.")

    def test_dir_type_ok(self):
        self.assertEqual(self.pins("collections:\n  - name: a.b\n    type: dir\n"), [])
        # a tarball URL names the file (ansible-galaxy ignores version for it); a git source without one is HEAD
        self.assertEqual(self.pins("collections:\n  - source: https://x/a-b-1.0.tar.gz\n    type: url\n"), [])
        self.assertEqual(codes(self.pins("collections:\n  - name: https://git/x.git\n    type: git\n")),
                         [(2, "ANSIBLE_UNPINNED_COLLECTION")])

    def test_other_sections_ignored(self):
        self.assertEqual(self.pins("other:\n  - name: a.b\n"), [])
        self.assertEqual(self.pins("other:\n  - a.b\n"), [])
        self.assertEqual(self.pins("collections:\n  - name: a.b\n    version: 1\nextra:\n  - name: c.d\n"), [])

    def test_roles_section_ignored(self):
        self.assertEqual(self.pins("roles:\n  - name: a.b\n"), [])

    def test_only_for_requirements_file(self):
        self.assertEqual(self.pins("collections:\n  - name: a.b\n", path="roles/x/tasks/main.yml"), [])
        self.assertEqual(len(self.pins("collections:\n  - name: a.b\n", path="dir/requirements.yaml")), 1)

    def test_only_changed(self):
        text = "collections:\n  - name: a.b\n  - name: c.d\n"
        self.assertEqual(codes(self.pins(text, changed={3})), [(3, "ANSIBLE_UNPINNED_COLLECTION")])

    def test_name_missing_in_message(self):
        findings = ssc.StandaloneFindings()
        checker = ssc.ScriptChecker("requirements.yml", {1, 2}, True, findings)
        ssc.check_collection_versions(checker, ["collections:", "  - name: a.b", "    foo: 1"])
        self.assertEqual(findings.findings[0][3], "ANSIBLE_UNPINNED_COLLECTION")
        self.assertEqual(findings.findings[0][4], "collection a.b without a version.")


    def test_source_item_names_the_source_not_the_key(self):
        found = self.pins("collections:\n  - source: https://galaxy.example/x.tar.gz\n")
        self.assertEqual(found[0][3], "collection https://galaxy.example/x.tar.gz without a version.")
        found = self.pins("collections:\n  - source: git+https://h/r.git\n    name: my.coll\n")
        self.assertEqual(found[0][3], "collection my.coll without a version.")
        found = self.pins("collections:\n  - source: 'https://h/a.tar.gz'\n")
        self.assertEqual(found[0][3], "collection https://h/a.tar.gz without a version.")
        found = self.pins("collections:\n  - name: \"a.b\"  # main\n")
        self.assertEqual(found[0][3], "collection a.b without a version.")

class ShellcheckTests(TempCase):
    def run_it(self, output, blocking_only=False, changed=None, own=None, program="/bin/shellcheck"):
        findings = ssc.StandaloneFindings()
        checker = ssc.ScriptChecker("a.sh", {1, 2, 3} if changed is None else changed, True, findings)
        checker.own_codes = set(own or ())
        notes = []
        with mock.patch.object(ssc, "find_program", return_value=program) as finder, \
                mock.patch.object(ssc, "run_program", return_value=(1, output, "")) as runner:
            ssc.run_shellcheck(checker, blocking_only, notes)
        return findings.findings, notes, finder, runner

    def test_missing_program(self):
        findings, notes, _, runner = self.run_it("", program=None)
        self.assertEqual(findings, [])
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].startswith("shellcheck not found"))
        runner.assert_not_called()

    def test_command_line(self):
        _, _, finder, runner = self.run_it("")
        finder.assert_called_once_with(["shellcheck"])
        runner.assert_called_once_with(["/bin/shellcheck", "-f", "gcc", "-x", "a.sh"], 60)

    def test_error_and_warning(self):
        output = ("a.sh:1:5: error: Bad thing. [SC1000]\n"
                  "a.sh:2:1: warning: Quote this to prevent word splitting. [SC2086]\n")
        findings, notes, _, _ = self.run_it(output)
        self.assertEqual(notes, [])
        self.assertEqual(findings[0], (ssc.BLOCKING, "a.sh", 1, "shellcheck SC1000", "Bad thing.",
                                       "follow the shellcheck rule"))
        self.assertEqual(findings[1][:4], (ssc.CHECK, "a.sh", 2, "shellcheck SC2086"))
        self.assertEqual(findings[1][4], "Quote this to prevent word splitting.")

    def test_note_and_style_ignored(self):
        output = "a.sh:1:1: note: x [SC2001]\na.sh:2:1: style: y [SC2002]\n"
        self.assertEqual(self.run_it(output)[0], [])

    def test_malformed_lines_ignored(self):
        output = "garbage\n\na.sh:x:1: error: m [SC1]\na.sh:1:1: error: no rule\na.sh:1:1: fatal: m [SC1]\n"
        self.assertEqual(self.run_it(output)[0], [])
        self.assertEqual(self.run_it("")[0], [])

    def test_unchanged_line_skipped(self):
        output = "a.sh:1:1: error: m [SC1000]\n"
        self.assertEqual(self.run_it(output, changed={2})[0], [])

    def test_blocking_only_drops_warnings(self):
        output = "a.sh:1:1: error: m [SC1000]\na.sh:2:1: warning: w [SC2086]\n"
        findings = self.run_it(output, blocking_only=True)[0]
        self.assertEqual([item[3] for item in findings], ["shellcheck SC1000"])

    def test_covered_by_own_check(self):
        output = "a.sh:1:1: warning: rm [SC2115]\n"
        self.assertEqual(self.run_it(output, own=[(1, "SH_RM_RF_VARIABLE")])[0], [])
        self.assertEqual(len(self.run_it(output, own=[(2, "SH_RM_RF_VARIABLE")])[0]), 1)
        self.assertEqual(len(self.run_it(output)[0]), 1)

    def test_other_rule_not_covered(self):
        output = "a.sh:1:1: warning: w [SC2086]\n"
        self.assertEqual(len(self.run_it(output, own=[(1, "SH_RM_RF_VARIABLE")])[0]), 1)

    def test_message_dot_normalized_and_path_with_colon(self):
        output = "C:/x/a.sh:3:2: warning: Word... [SC2086]\n"
        findings = self.run_it(output)[0]
        self.assertEqual(findings[0][2], 3)
        self.assertEqual(findings[0][4], "Word.")

    def test_duplicate_finding_deduplicated(self):
        output = "a.sh:1:1: error: m [SC1000]\na.sh:1:9: error: m [SC1000]\n"
        self.assertEqual(len(self.run_it(output)[0]), 1)


class AnsibleLintTests(unittest.TestCase):
    def run_it(self, output, changed=None, program="/bin/ansible-lint"):
        findings = ssc.StandaloneFindings()
        checker = ssc.ScriptChecker("p.yml", {1, 2} if changed is None else changed, True, findings)
        notes = []
        with mock.patch.object(ssc, "find_program", return_value=program), \
                mock.patch.object(ssc, "run_program", return_value=(2, output, "")) as runner:
            ssc.run_ansible_lint(checker, notes)
        return findings.findings, notes, runner

    def test_missing_program(self):
        findings, notes, runner = self.run_it("", program=None)
        self.assertEqual(findings, [])
        self.assertTrue(notes[0].startswith("ansible-lint not found"))
        runner.assert_not_called()

    def test_command_line(self):
        runner = self.run_it("")[2]
        runner.assert_called_once_with(["/bin/ansible-lint", "--nocolor", "-p", "p.yml"], 60)

    def test_findings(self):
        output = ("p.yml:1: fqcn[action-core]: Use FQCN for builtin module actions (shell).\n"
                  "p.yml:2:5: no-changed-when Commands should not change things.\n")
        findings, notes, _ = self.run_it(output)
        self.assertEqual(notes, [])
        self.assertEqual(findings[0], (ssc.CHECK, "p.yml", 1, "ansible-lint fqcn[action-core]",
                                       "Use FQCN for builtin module actions (shell).", "follow the ansible-lint rule"))
        self.assertEqual(findings[1][2:5], (2, "ansible-lint no-changed-when", "Commands should not change things."))

    def test_unchanged_and_malformed(self):
        output = "p.yml:9: fqcn: x\nnonsense\n\n"
        self.assertEqual(self.run_it(output)[0], [])


class EntryPointTests(TempCase):
    def run_file(self, name, text, new=True, blocking_only=False, changed=None, lint=None):
        self.write(name, text)
        findings = ssc.StandaloneFindings()
        notes = []
        lines = changed if changed is not None else {1, 2, 3, 4, 5, 6}
        with mock.patch.object(ssc, "run_shellcheck") as shellcheck, mock.patch.object(ssc, "run_ansible_lint") as lint:
            known = ssc.check_script_file(name, lines, new, findings, notes, blocking_only)
        return known, findings.findings, shellcheck, lint

    def test_unknown_kind(self):
        known, findings, shellcheck, lint = self.run_file("a.txt", "chmod 777 a\n")
        self.assertFalse(known)
        self.assertEqual(findings, [])
        shellcheck.assert_not_called()
        lint.assert_not_called()

    def test_powershell_no_linters(self):
        known, findings, shellcheck, lint = self.run_file("a.ps1", "$password = 'abc'\n")
        self.assertTrue(known)
        self.assertIn("PS_SECRET_LITERAL", [item[3] for item in findings])
        shellcheck.assert_not_called()
        lint.assert_not_called()

    def test_bash_runs_shellcheck(self):
        known, findings, shellcheck, lint = self.run_file("a.sh", "chmod 777 a\n", blocking_only=True)
        self.assertTrue(known)
        self.assertIn("SH_WORLD_WRITABLE", [item[3] for item in findings])
        self.assertEqual(shellcheck.call_count, 1)
        self.assertTrue(shellcheck.call_args.args[1])
        lint.assert_not_called()

    def test_ansible_runs_lint_unless_blocking_only(self):
        text = "validate_certs: false\n"
        known, findings, shellcheck, lint = self.run_file("roles/a/tasks/m.yml", text)
        self.assertTrue(known)
        self.assertIn("ANSIBLE_NO_CERT_CHECK", [item[3] for item in findings])
        self.assertEqual(lint.call_count, 1)
        shellcheck.assert_not_called()
        _, _, _, lint = self.run_file("roles/a/tasks/m.yml", text, blocking_only=True)
        lint.assert_not_called()

    def test_missing_file_is_unknown(self):
        findings = ssc.StandaloneFindings()
        self.assertFalse(ssc.check_script_file("none.sh", {1}, True, findings, [], False) and False)

    def test_unique_notes(self):
        self.assertEqual(ssc.unique_notes(["a", "b", "a", "c", "b"]), ["a", "b", "c"])
        self.assertEqual(ssc.unique_notes([]), [])

    def test_standalone_findings_deduplicate(self):
        findings = ssc.StandaloneFindings()
        findings.add("CHECK", "f", 1, "C", "m", "h")
        findings.add("BLOCKING", "f", 1, "C", "other", "h")
        findings.add("CHECK", "f", 2, "C", "m", "h")
        self.assertEqual(len(findings.findings), 2)
        self.assertEqual(findings.findings[0], ("CHECK", "f", 1, "C", "m", "h"))

    def test_marks_turn_off_standalone_findings(self):
        """A mark (false_findings.py) with the line and the one it is under, a mark of the whole file; a mark under another line turns nothing off."""
        script = "#!/bin/bash\nset -euo pipefail\nfor f in /etc/*; do\n  cp \"$f\" /tmp/x\ndone\ncp a /tmp/x\n" \
                 "curl https://example.invalid/a -o a\n"
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "deploy"))
            os.mkdir(os.path.join(root, ".git"))
            path = os.path.join(root, "deploy", "run.sh")
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(script)
            marks = [{"rule": "SH_FIXED_TMP", "file": "deploy/run.sh", "under": "for f in /etc/*; do",
                      "line": 'cp "$f" /tmp/x', "reason": "a fixed lock path of the team"},
                     {"rule": "SH_CURL_FLAGS", "file": "deploy/run.sh", "under": "", "line": "",
                      "reason": "the whole file: curl output is checked below"}]

            def codes(marks):
                with passed_file("RACCODE_FALSE_FINDINGS", marks):
                    findings, _, _ = ssc.check_standalone_files([path])
                return sorted((finding[2], finding[3]) for finding in findings)

            before = codes([])
            self.assertIn((4, "SH_FIXED_TMP"), before)
            self.assertIn((6, "SH_FIXED_TMP"), before)
            self.assertIn((7, "SH_CURL_FLAGS"), before)
            after = codes(marks)
            self.assertNotIn((4, "SH_FIXED_TMP"), after)
            self.assertIn((6, "SH_FIXED_TMP"), after)   # the same code on a line the mark does not name
            self.assertNotIn((7, "SH_CURL_FLAGS"), after)
            moved = [dict(marks[0], under="while true; do")]
            self.assertIn((4, "SH_FIXED_TMP"), codes(moved))

    def test_is_allowed_by_comment(self):
        lines = ["# review-check: allow SH_EVAL reason", "eval x", "eval y"]
        self.assertTrue(ssc.is_allowed_by_comment(lines, 2, "SH_EVAL"))
        self.assertTrue(ssc.is_allowed_by_comment(lines, 1, "SH_EVAL"))
        self.assertFalse(ssc.is_allowed_by_comment(lines, 3, "SH_EVAL"))
        self.assertFalse(ssc.is_allowed_by_comment(lines, 2, "SH_CURL_FLAGS"))

    def test_is_allowed_multiple_codes_and_linter_code(self):
        lines = ["x # review-check: allow SH_EVAL,SH_FIXED_TMP because"]
        self.assertTrue(ssc.is_allowed_by_comment(lines, 1, "SH_FIXED_TMP"))
        self.assertTrue(ssc.is_allowed_by_comment(["# review-check: allow SC2086 ok"], 1, "shellcheck SC2086"))

    def test_is_allowed_needs_reason_and_range(self):
        self.assertFalse(ssc.is_allowed_by_comment(["# review-check: allow SH_EVAL"], 1, "SH_EVAL"))
        self.assertFalse(ssc.is_allowed_by_comment([], 1, "SH_EVAL"))
        self.assertFalse(ssc.is_allowed_by_comment(["x"], 0, "SH_EVAL"))
        self.assertFalse(ssc.is_allowed_by_comment(["x"], 5, "SH_EVAL"))


class StandaloneTests(TempCase):
    def check(self, names):
        with mock.patch.object(ssc, "run_shellcheck"), mock.patch.object(ssc, "run_ansible_lint"):
            return ssc.check_standalone_files(names)

    def test_missing_file_note(self):
        findings, notes, count = self.check(["nope.sh"])
        self.assertEqual((findings, notes, count), ([], ["nope.sh: file not found."], 0))

    def test_not_a_script(self):
        self.write("a.txt", "x\n")
        findings, notes, count = self.check(["a.txt"])
        self.assertEqual(count, 0)
        self.assertEqual(notes, ["a.txt: not a PowerShell, bash or Ansible file, not checked."])

    def test_all_lines_checked_and_new_file(self):
        self.write("a.sh", "#!/bin/bash\nchmod 777 x\n" + BashStrictModeTests.STEPS)
        findings, notes, count = self.check(["a.sh"])
        self.assertEqual(count, 1)
        self.assertEqual([(item[2], item[3]) for item in findings], [(1, "SH_NO_STRICT"), (2, "SH_WORLD_WRITABLE")])

    def test_allow_comment_removes_finding(self):
        self.write("a.sh", "set -euo pipefail\n# review-check: allow SH_WORLD_WRITABLE shared dir\nchmod 777 x\n")
        self.assertEqual(self.check(["a.sh"])[0], [])

    def test_relative_path_normalized(self):
        self.write("d/a.sh", "set -euo pipefail\nchmod 777 x\n")
        findings = self.check([str(self.root / "d" / "a.sh")])[0]
        self.assertEqual(findings[0][1], "d/a.sh")

    def test_relpath_value_error_falls_back_to_absolute(self):
        self.write("a.sh", "set -euo pipefail\nchmod 777 x\n")
        with mock.patch.object(ssc.os.path, "relpath", side_effect=ValueError):
            findings = self.check(["a.sh"])[0]
        self.assertEqual(findings[0][1], os.path.abspath("a.sh").replace(os.sep, "/"))

    def test_report_format(self):
        findings = [(ssc.BLOCKING, "b.sh", 2, "SH_EVAL", "m2", "f2"), (ssc.BLOCKING, "a.sh", 5, "X", "m1", "f1"),
                    (ssc.CHECK, "a.sh", 1, "Y", "m3", "f3")]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ssc.print_standalone_report(findings, ["n1", "n1", "n2"], 2)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "Script standard checks: 2 blocking, 1 to check, in 2 files.")
        self.assertEqual(lines[2], "BLOCKING (fix before giving the script):")
        self.assertEqual(lines[3], "  a.sh:5 [X] m1 Fix: f1.")
        self.assertEqual(lines[4], "  b.sh:2 [SH_EVAL] m2 Fix: f2.")
        self.assertEqual(lines[6], "CHECK (decide; a wrong finding: mark-wrong <CODE> <file>:<line> \"<why the finding is wrong here>\"):")
        self.assertEqual(lines[7], "  a.sh:1 [Y] m3 Fix: f3.")
        self.assertEqual(lines[8:], ["Note: n1", "Note: n2"])

    def test_report_no_findings(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ssc.print_standalone_report([], [], 0)
        self.assertEqual(out.getvalue().splitlines(),
                         ["Script standard checks: 0 blocking, 0 to check, in 0 files.",
                          "No findings from the checks."])

    def test_report_only_check_has_no_blocking_title(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ssc.print_standalone_report([(ssc.CHECK, "a", 1, "C", "m", "f")], [], 1)
        self.assertNotIn("BLOCKING (", out.getvalue())
        self.assertIn("CHECK (decide", out.getvalue())


class MainTests(TempCase):
    def main(self, arguments):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(ssc, "run_shellcheck"), \
                mock.patch.object(ssc, "run_ansible_lint"):
            code = ssc.main(arguments)
        return code, out.getvalue()

    def test_no_arguments_prints_help(self):
        code, output = self.main([])
        self.assertEqual(code, 0)
        self.assertIn("Checks of the script standard", output)

    def test_help_flags(self):
        for flag in ("-h", "--help"):
            code, output = self.main([flag, "ignored"])
            self.assertEqual(code, 0)
            self.assertIn("Checks of the script standard", output)

    def test_files_exit_code_zero_with_findings(self):
        self.write("a.sh", "chmod 777 x\n" + BashStrictModeTests.STEPS)
        code, output = self.main(["a.sh"])
        self.assertEqual(code, 0)
        self.assertIn("a.sh:1 [SH_NO_STRICT]", output)
        self.assertIn("a.sh:1 [SH_WORLD_WRITABLE]", output)

    def test_several_files_and_missing(self):
        self.write("ok.sh", "set -euo pipefail\n")
        self.write("w.ps1", "Set-StrictMode -Version 3.0\n$ErrorActionPreference = 'Stop'\n")
        code, output = self.main(["ok.sh", "w.ps1", "gone.sh"])
        self.assertEqual(code, 0)
        self.assertIn("Script standard checks: 0 blocking, 0 to check, in 2 files.", output)
        self.assertIn("Note: gone.sh: file not found.", output)

    def test_empty_script_file(self):
        self.write("e.ps1", b"")
        code, output = self.main(["e.ps1"])
        self.assertEqual(code, 0)   # no variable to read: StrictMode and Stop change nothing
        self.assertIn("Script standard checks: 0 blocking, 0 to check, in 1 files.", output)
        self.write("v.ps1", "Write-Host $name\n")
        code, output = self.main(["v.ps1"])
        self.assertEqual(code, 0)
        self.assertIn("PS_NO_STRICT_MODE", output)

    def test_bom_crlf_file(self):
        self.write("c.sh", b"\xef\xbb\xbfset -euo pipefail\r\nchmod 777 x\r\n")
        code, output = self.main(["c.sh"])
        self.assertIn("c.sh:2 [SH_WORLD_WRITABLE]", output)
        self.assertNotIn("SH_NO_STRICT", output)

    def test_run_as_script_exits_zero(self):
        import runpy
        out = io.StringIO()
        with mock.patch.object(ssc.sys, "argv", ["script_standard_checks.py", "-h"]), contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as raised:
                runpy.run_path(str(TOOLS / "script_standard_checks.py"), run_name="__main__")   # the launcher
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("Checks of the script standard", out.getvalue())

    def test_reconfigure_called_on_streams(self):
        fake = mock.Mock()
        with mock.patch.object(ssc.sys, "stdout", fake), mock.patch.object(ssc.sys, "stderr", fake):
            ssc.main(["-h"])
        self.assertEqual(fake.reconfigure.call_count, 2)
        fake.reconfigure.assert_called_with(encoding="utf-8", errors="replace")


class FindingTextsTests(unittest.TestCase):
    def test_cut_off_files_are_read(self):
        for text in ("Get-Item a `", "Write-Host \"a`", "${@{\n", "Get-Item a `\r\n", "@'\n"):
            with self.subTest(text=text):
                script = ssc.check_powershell_tree.__globals__["ScriptFacts"]("a.ps1", text).script
                self.assertTrue(all(node.end <= len(text) for node in script.nodes))

    def test_a_file_that_fails_is_named_and_the_others_go_on(self):
        notes = []
        for name in ("bad.ps1", "good.ps1"):
            with ssc.one_file(name, notes):
                if name == "bad.ps1":
                    raise IndexError("string index out of range")
                notes.append("read " + name)
        self.assertEqual(notes, ["bad.ps1: not checked to the end by the script rules, the reader failed (IndexError: string index out of range).", "read good.ps1"])

    def test_every_code_used_has_text(self):
        for code, (message, fix_hint) in ssc.FINDING_TEXTS.items():
            self.assertTrue(message.endswith("."), code)
            self.assertTrue(fix_hint, code)

    def test_add_uses_fix_hint_override(self):
        findings = ssc.StandaloneFindings()
        checker = ssc.ScriptChecker("f", {1}, True, findings)
        checker.add(ssc.CHECK, 1, "ANSIBLE_SHELL_IN_LOOP", "shell", fix_hint="custom")
        self.assertEqual(findings.findings[0], (ssc.CHECK, "f", 1, "ANSIBLE_SHELL_IN_LOOP",
                                                "shell in a loop starts a new process per item.", "custom"))
        self.assertIn((1, "ANSIBLE_SHELL_IN_LOOP"), checker.own_codes)

    def test_is_changed_range(self):
        checker = ssc.ScriptChecker("f", {5}, True, None)
        self.assertTrue(checker.is_changed(5))
        self.assertTrue(checker.is_changed(3, 5))
        self.assertFalse(checker.is_changed(1, 4))
        self.assertFalse(checker.is_changed(6))


if __name__ == "__main__":
    unittest.main()
