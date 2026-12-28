"""Forms of the PS_SLEEP_WITHOUT_LOOP sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_SLEEP_WITHOUT_LOOP/fixed-wait', 'naming: Start-Sleep', FLAGGED,
         ('Restart-Computer -ComputerName $server\n'
          'Start-Sleep -Seconds 30  # <-\n'
          'Invoke-Command -ComputerName $server -ScriptBlock { hostname }\n')),
    Form('PS_SLEEP_WITHOUT_LOOP/fixed-wait', 'naming: Restart-Service waits itself', NOT_FLAGGED,
         ('Restart-Service Spooler\n'
          'Start-Sleep -Seconds 30\n'
          'Get-Printer\n')),
    Form('PS_SLEEP_WITHOUT_LOOP/fixed-wait', 'naming: sleep alias', FLAGGED,
         ('Start-ScheduledTask $name\n'
          'sleep 10  # <-\n'
          'Get-Content $result\n')),
    Form('PS_SLEEP_WITHOUT_LOOP/fixed-wait', 'wrapping: after ; on one line', FLAGGED,
         'Start-ScheduledTask $name; Start-Sleep 5; Get-Content $result  # <-\n'),
    Form('PS_SLEEP_WITHOUT_LOOP/fixed-wait', 'iteration: inside a poll loop', NOT_FLAGGED,
         'while (-not (Test-Path $flag)) { Start-Sleep 2 }\n'),
    Form('PS_SLEEP_WITHOUT_LOOP/fixed-wait', 'iteration: do/until', NOT_FLAGGED,
         ('do {\n'
          '    Start-Sleep -Seconds 2\n'
          "} until ((Get-Service $name).Status -eq 'Running')\n")),
    Form('PS_SLEEP_WITHOUT_LOOP/fixed-wait', 'naming: the script polls elsewhere', NOT_FLAGGED,
         ('function Wait-For($Probe) { while (-not (& $Probe)) { Start-Sleep 1 } }\n'
          'Start-Process ms-settings:\n'
          'Start-Sleep -Seconds 10\n')),
    Form('PS_SLEEP_WITHOUT_LOOP/fixed-wait', 'naming: Wait-Process in the script', NOT_FLAGGED,
         ('$p = Start-Process app -PassThru\n'
          'Start-Sleep 3\n'
          '$p | Wait-Process\n')),
]

AXES = {
    'PS_SLEEP_WITHOUT_LOOP/fixed-wait': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: -Seconds and -Milliseconds are the same wait',
        'binding': 'n/a: the wait is a command',
        'strings': 'n/a: no string carries the form',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
