"""Forms of the PS_AD_FILTER_ALL sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_AD_FILTER_ALL/filter-all', 'naming: Get-ADComputer', FLAGGED,
         '$all = Get-ADComputer -Filter *  # <-\n'),
    Form('PS_AD_FILTER_ALL/filter-all', "strings: '*' in quotes", FLAGGED,
         "$all = Get-ADUser -Filter '*'  # <-\n"),
    Form('PS_AD_FILTER_ALL/filter-all', 'arguments: condition in -Filter', NOT_FLAGGED,
         '$all = Get-ADUser -Filter "Department -eq \'IT\'"\n'),
    Form('PS_AD_FILTER_ALL/filter-all-then-where', 'naming: Where-Object', FLAGGED,
         'Get-ADUser -Filter * | Where-Object { $_.Enabled }  # <-\n'),
    Form('PS_AD_FILTER_ALL/filter-all-then-where', 'naming: ? alias', FLAGGED,
         'Get-ADUser -Filter * | ? { $_.Enabled }  # <-\n'),
    Form('PS_AD_FILTER_ALL/filter-all-then-where', 'wrapping: pipeline on the next line', FLAGGED,
         ('Get-ADUser -Filter * |  # <-\n'
          '    Where-Object { $_.Enabled }\n')),
    Form('PS_AD_FILTER_ALL/filter-all-then-where', 'arguments: filter on the server', NOT_FLAGGED,
         "Get-ADUser -Filter 'Enabled -eq $true' | Select-Object Name\n"),
    Form('PS_AD_FILTER_ALL/filter-all', 'wrapping: backtick continuation', FLAGGED,
         ('Get-ADUser <# <- #> `\n'
          '    -Filter *\n')),
]

AXES = {
    'PS_AD_FILTER_ALL/filter-all': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the form is a literal command line, a variable holds no part of it',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_AD_FILTER_ALL/filter-all-then-where': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the form is a literal command line, a variable holds no part of it',
        'strings': 'n/a: the same -Filter forms as filter-all',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
