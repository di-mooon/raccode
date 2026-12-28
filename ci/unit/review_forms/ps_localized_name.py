"""Forms of the PS_LOCALIZED_NAME sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_LOCALIZED_NAME/account-name', 'naming: Add-LocalGroupMember', FLAGGED,
         "Add-LocalGroupMember -Group 'Administrators' -Member $user  # <-\n"),
    Form('PS_LOCALIZED_NAME/account-name', 'strings: Russian name', FLAGGED,
         'Add-LocalGroupMember -Group "Администраторы" -Member $user  # <-\n'),
    Form('PS_LOCALIZED_NAME/account-name', 'receiver: FileSystemAccessRule', FLAGGED,
         "$rule = New-Object Security.AccessControl.FileSystemAccessRule('Everyone', 'Read', 'Allow')  # <-\n"),
    Form('PS_LOCALIZED_NAME/account-name', 'arguments: -SID', NOT_FLAGGED,
         "Add-LocalGroupMember -SID 'S-1-5-32-544' -Member $user\n"),
    Form('PS_LOCALIZED_NAME/account-name', 'naming: not an account command', NOT_FLAGGED,
         "Write-Host 'Administrators'\n"),
    Form('PS_LOCALIZED_NAME/account-name', 'wrapping: a cast to NTAccount', FLAGGED,
         "$person = [System.Security.Principal.NTAccount]\"Administrators\"  # <-\n"),
    Form('PS_LOCALIZED_NAME/account-name', 'binding: a counter has no value to look at', NOT_FLAGGED, "$count++\n$count--\n"),
]

AXES = {
    'PS_LOCALIZED_NAME/account-name': {
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: a name held in a variable set elsewhere is not followed',
        'wrapping': 'n/a: every string of the joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
