"""Forms of the PS_DEFAULT_ENCODING sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_DEFAULT_ENCODING/write-cmdlet', 'naming: Out-File', FLAGGED,
         '$report | Out-File report.txt  # <-\n'),
    Form('PS_DEFAULT_ENCODING/write-cmdlet', 'naming: Set-Content', FLAGGED,
         'Set-Content -Path $file -Value $text  # <-\n'),
    Form('PS_DEFAULT_ENCODING/write-cmdlet', 'naming: Export-Csv', FLAGGED,
         '$rows | Export-Csv -Path $csv -NoTypeInformation  # <-\n'),
    Form('PS_DEFAULT_ENCODING/write-cmdlet', 'strings: non-ASCII literal', FLAGGED,
         "Set-Content -Path $file -Value 'Привет'  # <-\n"),
    Form('PS_DEFAULT_ENCODING/write-cmdlet', 'arguments: -Encoding UTF8', NOT_FLAGGED,
         'Set-Content -Path $file -Value $text -Encoding UTF8\n'),
    Form('PS_DEFAULT_ENCODING/write-cmdlet', 'strings: ASCII literal, ANSI writes the same bytes', NOT_FLAGGED,
         "Set-Content -LiteralPath $file -Value '{}'\n"),
    Form('PS_DEFAULT_ENCODING/write-cmdlet', 'naming: test script', NOT_FLAGGED,
         'Add-Content -LiteralPath $log -Value $args[0]\n', path='delete-data.test.ps1'),
    Form('PS_DEFAULT_ENCODING/write-cmdlet', 'wrapping: #Requires -Version 7', NOT_FLAGGED,
         ('#Requires -Version 7\n'
          '$report | Out-File report.txt\n')),
    Form('PS_DEFAULT_ENCODING/redirect', 'naming: > redirect', FLAGGED,
         'git log --oneline > changes.txt  # <-\n'),
    Form('PS_DEFAULT_ENCODING/redirect', 'naming: >> append', FLAGGED,
         'Write-Output $line >> $log  # <-\n'),
    Form('PS_DEFAULT_ENCODING/redirect', 'arguments: > $null', NOT_FLAGGED,
         'git fetch > $null\n'),
    Form('PS_DEFAULT_ENCODING/redirect', 'arguments: 2>&1', NOT_FLAGGED,
         '$out = git fetch 2>&1\n'),
]

AXES = {
    'PS_DEFAULT_ENCODING/write-cmdlet': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the value of -Value is read only for ASCII literals',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_DEFAULT_ENCODING/redirect': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the form is a literal command line, a variable holds no part of it',
        'strings': 'n/a: a > inside a string is blanked before the check',
        'wrapping': 'n/a: the same file-level rules as write-cmdlet',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
