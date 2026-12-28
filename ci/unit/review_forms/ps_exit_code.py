"""Forms of the PS_EXIT_CODE sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_EXIT_CODE/result-ignored', 'naming: git', FLAGGED,
         ('git push origin $branch  # <-\n'
          "Write-Host 'pushed'\n")),
    Form('PS_EXIT_CODE/result-ignored', 'naming: & msiexec', FLAGGED,
         ('& msiexec /i $msi /qn  # <-\n'
          "Write-Host 'installed'\n")),
    Form('PS_EXIT_CODE/result-ignored', 'naming: a path to an .exe', FLAGGED,
         ('& "$tools\\dockerd.exe" --register-service  # <-\n'
          '$installed = $true\n')),
    Form('PS_EXIT_CODE/result-ignored', 'arguments: $LASTEXITCODE checked', NOT_FLAGGED,
         ('git push origin $branch\n'
          "if ($LASTEXITCODE -ne 0) { throw 'push failed' }\n")),
    Form('PS_EXIT_CODE/result-ignored', 'binding: best-effort script', NOT_FLAGGED,
         ("$ErrorActionPreference = 'SilentlyContinue'\n"
          'cmdkey.exe /delete:$target | Out-Null\n')),
    Form('PS_EXIT_CODE/output-used', 'binding: output kept', FLAGGED,
         ('$branch = git rev-parse --abbrev-ref HEAD  # <-\n'
          'git push origin $branch\n')),
    Form('PS_EXIT_CODE/output-used', 'naming: docker', FLAGGED,
         ('$id = docker create $image  # <-\n'
          'docker start $id\n')),
    Form('PS_EXIT_CODE/output-used', 'strings: output tested with -notmatch', NOT_FLAGGED,
         ('$sid = whoami.exe /user /fo csv /nh\n'
          'if ($sid -notmatch \'"S-1-5-21\') { exit 0 }\n')),
    Form('PS_EXIT_CODE/output-used', 'strings: output compared with -eq', NOT_FLAGGED,
         ("$status = & docker inspect --format '{{.State.Status}}' $cid 2>$null\n"
          "if ($status -eq 'running') { Write-Host ok }\n")),
]

AXES = {
    'PS_EXIT_CODE/result-ignored': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: a call in a loop is the same statement',
        'strings': 'n/a: the program name, not a string, carries the form',
        'wrapping': 'n/a: the check reads 5 lines after the joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_EXIT_CODE/output-used': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: the same programs as result-ignored',
        'iteration': 'n/a: a call in a loop is the same statement',
        'wrapping': 'n/a: the same statement joining as result-ignored',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
