"""Forms of the PS_NO_STRICT_MODE sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_NO_STRICT_MODE/new-script', 'binding: a variable read before it is set', FLAGGED,
         ('# <-\n'
          'param([string]$Name)\n'
          'Write-Host "Hello $UserName"\n')),
    Form('PS_NO_STRICT_MODE/new-script', 'strings: misspelled variable in a string', FLAGGED,
         ('# <-\n'
          "$name = Read-Host 'Name'\n"
          'Remove-Item "C:\\Data\\$nmae" -Recurse\n')),
    Form('PS_NO_STRICT_MODE/new-script', 'naming: Set-StrictMode', NOT_FLAGGED,
         ('Set-StrictMode -Version 3.0\n'
          'Write-Host $x\n')),
    Form('PS_NO_STRICT_MODE/new-script', 'naming: Set-PSDebug -Strict', NOT_FLAGGED,
         ('set-psdebug -strict\n'
          'Write-Host $x\n')),
    Form('PS_NO_STRICT_MODE/new-script', 'binding: every variable set before use', NOT_FLAGGED,
         ('param([string]$Name)\n'
          '$greeting = "Hello $Name"\n'
          'foreach ($i in 1..3) { Write-Host $greeting $i }\n')),
    Form('PS_NO_STRICT_MODE/new-script', 'binding: no variables', NOT_FLAGGED,
         "Write-Host 'Hello World!'\n"),
    Form('PS_NO_STRICT_MODE/new-script', 'wrapping: project convention', NOT_FLAGGED,
         'Write-Host $x\n', path='new.ps1', other_files={'old.ps1': 'Write-Host $y\n'}),
    Form('PS_NO_STRICT_MODE/new-script', 'naming: module file', NOT_FLAGGED,
         'function Get-X { $y }\n', path='tools.psm1'),
]

AXES = {
    'PS_NO_STRICT_MODE/new-script': {
        'receiver': 'n/a: a file-level form',
        'arguments': 'n/a: Set-StrictMode -Version any is the naming axis',
        'iteration': 'n/a: a file-level form: the whole script, not a statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
