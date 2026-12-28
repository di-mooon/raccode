"""Forms of the PS_CREDSSP sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_CREDSSP/credssp-auth', 'naming: Enable-WSManCredSSP', FLAGGED,
         'Enable-WSManCredSSP -Role Client -DelegateComputer $server  # <-\n'),
    Form('PS_CREDSSP/credssp-auth', 'arguments: -Authentication CredSSP', FLAGGED,
         'Invoke-Command -ComputerName $s -Authentication CredSSP -ScriptBlock { hostname }  # <-\n'),
    Form('PS_CREDSSP/credssp-auth', "strings: 'CredSSP' in quotes", FLAGGED,
         "New-PSSession -ComputerName $s -Authentication 'CredSSP'  # <-\n"),
    Form('PS_CREDSSP/credssp-auth', 'arguments: Kerberos', NOT_FLAGGED,
         'Invoke-Command -ComputerName $s -Authentication Kerberos -ScriptBlock { hostname }\n'),
    Form('PS_CREDSSP/credssp-auth', 'strings: in a comment', NOT_FLAGGED,
         ('# CredSSP is not used here\n'
          'Invoke-Command -ComputerName $s -ScriptBlock { hostname }\n')),
    Form('PS_CREDSSP/credssp-auth', 'wrapping: winrm started through cmd.exe', FLAGGED,
         "cmd.exe /c winrm set \"winrm/config/service/auth\" '@{CredSSP=\"true\"}'  # <-\n"),
]

AXES = {
    'PS_CREDSSP/credssp-auth': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': "n/a: a word of the code; a variable holding 'CredSSP' is not followed",
        'wrapping': 'n/a: the word is found in the whole joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
