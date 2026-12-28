"""Forms of the PS_SESSION_IN_LOOP sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_SESSION_IN_LOOP/session-per-item', 'iteration: foreach', FLAGGED,
         ('foreach ($server in $servers) {\n'
          '    $s = New-PSSession -ComputerName $server  # <-\n'
          '}\n')),
    Form('PS_SESSION_IN_LOOP/session-per-item', 'iteration: ForEach-Object', FLAGGED,
         ('$servers | ForEach-Object {\n'
          '    New-CimSession -ComputerName $_  # <-\n'
          '}\n')),
    Form('PS_SESSION_IN_LOOP/session-per-item', 'iteration: do/while', FLAGGED,
         ('do {\n'
          '    $s = New-PSSession $next  # <-\n'
          '} while ($more)\n')),
    Form('PS_SESSION_IN_LOOP/session-per-item', 'naming: one call before the loop', NOT_FLAGGED,
         ('$sessions = New-PSSession -ComputerName $servers\n'
          'foreach ($s in $sessions) { Invoke-Command -Session $s { hostname } }\n')),
]

AXES = {
    'PS_SESSION_IN_LOOP/session-per-item': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: any parameters',
        'binding': 'n/a: the session command itself, kept or not',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: the loop forms cover the blocks around it',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
