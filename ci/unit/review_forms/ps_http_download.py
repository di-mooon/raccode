"""Forms of the PS_HTTP_DOWNLOAD sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_HTTP_DOWNLOAD/plain-http-url', 'naming: Invoke-WebRequest', FLAGGED,
         "Invoke-WebRequest -Uri 'http://downloads.example.com/agent.msi' -OutFile $msi  # <-\n"),
    Form('PS_HTTP_DOWNLOAD/plain-http-url', 'naming: irm alias', FLAGGED,
         'irm "http://repo.example.com/install.ps1" | iex  # <-\n'),
    Form('PS_HTTP_DOWNLOAD/plain-http-url', 'receiver: WebClient.DownloadString', FLAGGED,
         "(New-Object Net.WebClient).DownloadString('http://example.com/x')  # <-\n"),
    Form('PS_HTTP_DOWNLOAD/plain-http-url', 'strings: localhost', NOT_FLAGGED,
         "Invoke-RestMethod -Uri 'http://localhost:8080/health'\n"),
    Form('PS_HTTP_DOWNLOAD/plain-http-url', 'naming: not a web command', NOT_FLAGGED,
         "Write-Host 'see http://example.com'\n"),
    Form('PS_HTTP_DOWNLOAD/plain-http-url', 'strings: https', NOT_FLAGGED,
         "Invoke-WebRequest -Uri 'https://downloads.example.com/agent.msi' -OutFile $msi\n"),
]

AXES = {
    'PS_HTTP_DOWNLOAD/plain-http-url': {
        'arguments': 'n/a: the URL is any string of a web command',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: a URL held in a variable set elsewhere is not followed',
        'wrapping': 'n/a: every string of the joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
