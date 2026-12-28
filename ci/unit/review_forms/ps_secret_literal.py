"""Forms of the PS_SECRET_LITERAL sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_SECRET_LITERAL/variable-literal', 'naming: $password', FLAGGED,
         "$password = 'P@ssw0rd!'  # <-\n"),
    Form('PS_SECRET_LITERAL/variable-literal', 'naming: $apiToken', FLAGGED,
         '$apiToken = "ghp_1234567890abcdef"  # <-\n'),
    Form('PS_SECRET_LITERAL/variable-literal', 'binding: $script: scope', FLAGGED,
         "$script:ClientSecret = 'abc123secret'  # <-\n"),
    Form('PS_SECRET_LITERAL/variable-literal', 'binding: from the environment', NOT_FLAGGED,
         '$apiToken = $env:API_TOKEN\n'),
    Form('PS_SECRET_LITERAL/variable-literal', 'naming: a file name', NOT_FLAGGED,
         "$passwordFile = 'secret.txt'\n"),
    Form('PS_SECRET_LITERAL/variable-literal', 'strings: a placeholder', NOT_FLAGGED,
         "$password = '<password>'\n"),
    Form('PS_SECRET_LITERAL/parameter-literal', 'naming: -Password', FLAGGED,
         "Connect-Thing -Password 'Winter2024!'  # <-\n"),
    Form('PS_SECRET_LITERAL/parameter-literal', 'naming: -Token', FLAGGED,
         'Connect-Service -Token "abc123secret"  # <-\n'),
    Form('PS_SECRET_LITERAL/parameter-literal', 'binding: a variable', NOT_FLAGGED,
         'Connect-Service -Token $token\n'),
    Form('PS_SECRET_LITERAL/secure-string-literal', 'naming: ConvertTo-SecureString', FLAGGED,
         "$secure = ConvertTo-SecureString 'Winter2024!' -AsPlainText -Force  # <-\n"),
    Form('PS_SECRET_LITERAL/secure-string-literal', 'arguments: -String', FLAGGED,
         '$secure = ConvertTo-SecureString -String "Winter2024!" -AsPlainText -Force  # <-\n'),
    Form('PS_SECRET_LITERAL/secure-string-literal', 'binding: Read-Host', NOT_FLAGGED,
         "$secure = Read-Host -AsSecureString 'Password'\n"),
]

AXES = {
    'PS_SECRET_LITERAL/variable-literal': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: the form has no parameters',
        'iteration': 'n/a: the form does not depend on a loop',
        'wrapping': 'n/a: the assignment is one statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_SECRET_LITERAL/parameter-literal': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: -Password/-Token/-ApiKey/-Secret are the naming axis',
        'iteration': 'n/a: the form does not depend on a loop',
        'strings': 'n/a: the same quote forms as variable-literal',
        'wrapping': 'n/a: the same statement joining as variable-literal',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_SECRET_LITERAL/secure-string-literal': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'strings': 'n/a: the same quote forms as variable-literal',
        'wrapping': 'n/a: the same statement joining as variable-literal',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
