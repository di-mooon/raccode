"""Forms of the PS_AD_ALL_PROPERTIES sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_AD_ALL_PROPERTIES/properties-all', 'naming: Get-ADUser', FLAGGED,
         '$users = Get-ADUser -Filter $filter -Properties *  # <-\n'),
    Form('PS_AD_ALL_PROPERTIES/properties-all', 'naming: lower case get-adcomputer', FLAGGED,
         'get-adcomputer -filter $filter -properties *  # <-\n'),
    Form('PS_AD_ALL_PROPERTIES/properties-all', "strings: '*' in quotes", FLAGGED,
         "Get-ADGroup -Filter $filter -Properties '*'  # <-\n"),
    Form('PS_AD_ALL_PROPERTIES/properties-all', 'wrapping: backtick continuation', FLAGGED,
         ('Get-ADUser -Filter $filter <# <- #> `\n'
          '    -Properties *\n')),
    Form('PS_AD_ALL_PROPERTIES/properties-all', 'arguments: one object by -Identity', NOT_FLAGGED,
         'Get-ADUser -Identity $name -Properties *\n'),
    Form('PS_AD_ALL_PROPERTIES/properties-all', 'arguments: listed properties', NOT_FLAGGED,
         'Get-ADUser -Identity $name -Properties mail, department\n'),
    Form('PS_AD_ALL_PROPERTIES/properties-all', 'strings: in a comment', NOT_FLAGGED,
         ('# Get-ADUser -Properties * is slow\n'
          'Get-ADUser -Identity $name\n')),
    Form('PS_AD_ALL_PROPERTIES/properties-all', 'iteration: one object after another in a pipeline', FLAGGED,
         "$names | ForEach-Object { Get-ADUser -Identity $_ -Properties * }  # <-\n"),
]

AXES = {
    'PS_AD_ALL_PROPERTIES/properties-all': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the form is a literal command line, a variable holds no part of it',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
