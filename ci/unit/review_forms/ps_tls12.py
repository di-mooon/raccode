"""Forms of the PS_TLS12 sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_TLS12/tls-not-set', 'naming: Invoke-RestMethod', FLAGGED,
         'Invoke-RestMethod -Uri https://api.example.com/v1  # <-\n'),
    Form('PS_TLS12/tls-not-set', 'receiver: WebClient', FLAGGED,
         "(New-Object Net.WebClient).DownloadString('https://example.com/a.json')  # <-\n"),
    Form('PS_TLS12/tls-not-set', 'naming: iwr alias', FLAGGED,
         ("$url = 'https://example.com/list'\n"
          'iwr $url -UseBasicParsing  # <-\n')),
    Form('PS_TLS12/tls-not-set', 'binding: an address nothing is known about', NOT_FLAGGED,
         'Invoke-RestMethod -Uri $api\n'),
    Form('PS_TLS12/tls-not-set', 'binding: SecurityProtocol set', NOT_FLAGGED,
         ('[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12\n'
          'Invoke-RestMethod -Uri https://api.example.com/v1\n')),
    Form('PS_TLS12/tls-not-set', 'wrapping: #Requires -Version 7', NOT_FLAGGED,
         ('#Requires -Version 7\n'
          'Invoke-RestMethod -Uri https://api.example.com/v1\n')),
]

AXES = {
    'PS_TLS12/tls-not-set': {
        'arguments': 'n/a: any web command parameters',
        'iteration': 'n/a: a file-level form: the whole script, not a statement',
        'strings': 'n/a: no string carries the form',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
