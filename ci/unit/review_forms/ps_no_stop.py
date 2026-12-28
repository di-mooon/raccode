"""Forms of the PS_NO_STOP sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
NOT_FLAGGED form and that every axis is a form or "n/a: <reason>").

Form(rule_id, axis_variant, kind, code, path, other_files): code is the PowerShell file at path (script.ps1 by
default), other_files are more tracked files of the same repository ({name: text}: the project convention forms).
A FLAGGED form is reported with rule_id on the line marked "# <-"; a NOT_FLAGGED form has no finding of rule_id.
"""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path other_files",
                              defaults=("script.ps1", None))

FORMS = [
    Form('PS_NO_STOP/new-script', 'binding: variables used', FLAGGED,
         ('# <-\n'
          'param([string]$Path)\n'
          '$files = Get-ChildItem $Path\n'
          'Remove-Item $files\n')),
    Form('PS_NO_STOP/new-script', 'naming: Stop only in a comment', FLAGGED,
         ("# <- $ErrorActionPreference = 'Stop' is planned\n"
          '$cfg = Get-Content $path\n')),
    Form('PS_NO_STOP/new-script', 'strings: Stop set', NOT_FLAGGED,
         ("$ErrorActionPreference = 'Stop'\n"
          '$cfg = Get-Content $path\n')),
    Form('PS_NO_STOP/new-script', 'strings: double quotes', NOT_FLAGGED,
         ('$ErrorActionPreference = "Stop"\n'
          '$cfg = Get-Content $path\n')),
    Form('PS_NO_STOP/new-script', 'binding: no variables', NOT_FLAGGED,
         "Write-Host 'Hello World!'\n"),
    Form('PS_NO_STOP/new-script', 'arguments: -ErrorAction Stop with try/catch', NOT_FLAGGED,
         ("$params = @{ Uri = $url; ErrorAction = 'Stop' }\n"
          'try { Invoke-WebRequest @params } catch { exit 1 }\n')),
    Form('PS_NO_STOP/new-script', 'naming: library of functions', NOT_FLAGGED,
         ('function Get-Thing {\n'
          '    param($x)\n'
          '    $x\n'
          '}\n'), path='lib.ps1'),
    Form('PS_NO_STOP/new-script', 'wrapping: project convention', NOT_FLAGGED,
         '$v = Get-Content $path\n', path='new.ps1', other_files={'old.ps1': '$x = Get-Item .\n'}),
]

AXES = {
    'PS_NO_STOP/new-script': {
        'receiver': 'n/a: a file-level form',
        'iteration': 'n/a: a file-level form: the whole script, not a statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
