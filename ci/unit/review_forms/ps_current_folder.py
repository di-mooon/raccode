"""Forms of the PS_CURRENT_FOLDER sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_CURRENT_FOLDER/relative-path', 'naming: Get-Content', FLAGGED,
         "$cfg = Get-Content '.\\settings.json'  # <-\n"),
    Form('PS_CURRENT_FOLDER/relative-path', 'naming: dot-sourcing', FLAGGED,
         '. .\\common.ps1  # <-\n'),
    Form('PS_CURRENT_FOLDER/relative-path', 'arguments: -Path ..\\', FLAGGED,
         "Copy-Item -Path '..\\build\\app.zip' -Destination $dest  # <-\n"),
    Form('PS_CURRENT_FOLDER/relative-path', 'strings: bare path', FLAGGED,
         'Test-Path ./out/report.txt  # <-\n'),
    Form('PS_CURRENT_FOLDER/relative-path', 'binding: $PSScriptRoot', NOT_FLAGGED,
         "$cfg = Get-Content (Join-Path $PSScriptRoot 'settings.json')\n"),
    Form('PS_CURRENT_FOLDER/relative-path', 'naming: not a file command', NOT_FLAGGED,
         "Write-Host '.\\settings.json is read later'\n"),
]

AXES = {
    'PS_CURRENT_FOLDER/relative-path': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'wrapping': 'n/a: the path is searched in the whole joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
