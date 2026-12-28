"""Forms of the PS_AD_NO_SERVER sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_AD_NO_SERVER/no-pinned-controller', 'naming: New-ADUser then Get-ADUser', FLAGGED,
         ('New-ADUser -Name $name  # <-\n'
          'Get-ADUser -Identity $name\n')),
    Form('PS_AD_NO_SERVER/no-pinned-controller', 'naming: Add-ADGroupMember', FLAGGED,
         ('Add-ADGroupMember -Identity Admins -Members $u  # <-\n'
          'Get-ADGroupMember -Identity Admins\n')),
    Form('PS_AD_NO_SERVER/no-pinned-controller', 'arguments: -Server', NOT_FLAGGED,
         ('New-ADUser -Name $name -Server $dc\n'
          'Get-ADUser -Identity $name -Server $dc\n')),
    Form('PS_AD_NO_SERVER/no-pinned-controller', 'binding: PSDefaultParameterValues', NOT_FLAGGED,
         ("$PSDefaultParameterValues['*-AD*:Server'] = $dc\n"
          'New-ADUser -Name $n\n'
          'Get-ADUser -Identity $n\n')),
    Form('PS_AD_NO_SERVER/no-pinned-controller', 'naming: only reads', NOT_FLAGGED,
         'Get-ADUser -Identity $name\n'),
]

AXES = {
    'PS_AD_NO_SERVER/no-pinned-controller': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: a file-level form: the whole script, not a statement',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: reported on the first AD change line, statements are not joined',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
