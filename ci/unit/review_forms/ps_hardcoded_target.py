"""Forms of the PS_HARDCODED_TARGET sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_HARDCODED_TARGET/ad-path', 'strings: OU=...,DC=...', FLAGGED,
         "Get-ADUser -SearchBase 'OU=Staff,DC=corp,DC=local' -Filter 'Enabled -eq $true'  # <-\n"),
    Form('PS_HARDCODED_TARGET/ad-path', 'strings: DC=... only', FLAGGED,
         '$root = "DC=corp,DC=local"  # <-\n'),
    Form('PS_HARDCODED_TARGET/ad-path', 'binding: default of param()', NOT_FLAGGED,
         ("param([string]$TargetOu = 'OU=Disabled,DC=corp,DC=local')\n"
          'Move-ADObject $user -TargetPath $TargetOu\n')),
    Form('PS_HARDCODED_TARGET/unc-share', 'strings: \\\\server\\share', FLAGGED,
         "Copy-Item $file '\\\\fs01\\deploy\\'  # <-\n"),
    Form('PS_HARDCODED_TARGET/unc-share', 'strings: \\\\localhost', NOT_FLAGGED,
         "Copy-Item $file '\\\\localhost\\c$\\temp'\n"),
    Form('PS_HARDCODED_TARGET/unc-share', 'naming: tests file', NOT_FLAGGED,
         "Copy-Item $file '\\\\fs01\\deploy\\'\n", path='copy.tests.ps1'),
]

AXES = {
    'PS_HARDCODED_TARGET/ad-path': {
        'naming': 'n/a: the value is a string of any command',
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: any parameter or assignment',
        'iteration': 'n/a: the form does not depend on a loop',
        'wrapping': 'n/a: every string of the joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_HARDCODED_TARGET/unc-share': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: any parameter or assignment',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the same param() rule as ad-path',
        'wrapping': 'n/a: every string of the joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
