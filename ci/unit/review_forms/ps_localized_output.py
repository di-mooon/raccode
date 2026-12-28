"""Forms of the PS_LOCALIZED_OUTPUT sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_LOCALIZED_OUTPUT/wmic', 'naming: wmic', FLAGGED,
         'wmic logicaldisk get size,freespace  # <-\n'),
    Form('PS_LOCALIZED_OUTPUT/wmic', 'naming: wmic.exe in a subexpression', FLAGGED,
         '$disks = (wmic.exe logicaldisk get size)  # <-\n'),
    Form('PS_LOCALIZED_OUTPUT/wmic', 'naming: Get-CimInstance', NOT_FLAGGED,
         'Get-CimInstance Win32_LogicalDisk | Select-Object Size\n'),
    Form('PS_LOCALIZED_OUTPUT/parsed-output', 'binding: kept in a variable', FLAGGED,
         ('$tasks = schtasks /query /fo list  # <-\n'
          "if ($tasks -match 'Running') { exit 1 }\n")),
    Form('PS_LOCALIZED_OUTPUT/parsed-output', 'binding: kept and only printed', NOT_FLAGGED,
         ('$tasks = schtasks /query /fo list\n'
          'Write-Host $tasks\n')),
    Form('PS_LOCALIZED_OUTPUT/parsed-output', 'naming: piped', FLAGGED,
         "ipconfig /all | Select-String 'Default Gateway'  # <-\n"),
    Form('PS_LOCALIZED_OUTPUT/parsed-output', 'naming: whoami /groups', FLAGGED,
         ('$groups = whoami /groups  # <-\n'
          "if ($groups -like '*Enabled group*') { Write-Host ok }\n")),
    Form('PS_LOCALIZED_OUTPUT/parsed-output', 'arguments: whoami /user /fo csv /nh (SID)', NOT_FLAGGED,
         '$sid = whoami.exe /user /fo csv /nh\n'),
    Form('PS_LOCALIZED_OUTPUT/parsed-output', 'arguments: net start without a report', NOT_FLAGGED,
         '$x = net start w32time\n'),
]

AXES = {
    'PS_LOCALIZED_OUTPUT/wmic': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: every wmic subcommand',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the form is a literal command line, a variable holds no part of it',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: the same statement joining as parsed-output',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_LOCALIZED_OUTPUT/parsed-output': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: = and | forms are the binding and naming axes',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
