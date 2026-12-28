"""Forms of the PS_FIXED_TEMP_NAME sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_FIXED_TEMP_NAME/fixed-temp-name', 'naming: Join-Path $env:TEMP', FLAGGED,
         "$zip = Join-Path $env:TEMP 'app.zip'  # <-\n"),
    Form('PS_FIXED_TEMP_NAME/fixed-temp-name', 'strings: "$env:TEMP\\name"', FLAGGED,
         'Expand-Archive "$env:TEMP\\setup.zip" -DestinationPath $dest  # <-\n'),
    Form('PS_FIXED_TEMP_NAME/fixed-temp-name', 'naming: $env:TMP', FLAGGED,
         '$log = "$env:TMP\\install.log"  # <-\n'),
    Form('PS_FIXED_TEMP_NAME/fixed-temp-name', 'receiver: GetTempPath()', FLAGGED,
         "$path = Join-Path ([IO.Path]::GetTempPath()) 'cache.json'  # <-\n"),
    Form('PS_FIXED_TEMP_NAME/fixed-temp-name', 'arguments: NewGuid', NOT_FLAGGED,
         '$dir = Join-Path $env:TEMP ([guid]::NewGuid())\n'),
    Form('PS_FIXED_TEMP_NAME/fixed-temp-name', 'binding: name from a variable', NOT_FLAGGED,
         '$zip = Join-Path $env:TEMP "$name-$PID.zip"\n'),
    Form('PS_FIXED_TEMP_NAME/fixed-temp-name', 'wrapping: removed a few lines later', NOT_FLAGGED,
         ("$zip = Join-Path $env:TEMP 'docker.zip'\n"
          'Invoke-WebRequest -Uri $url -OutFile $zip\n'
          'Expand-Archive -Path $zip -DestinationPath $dest\n'
          'Remove-Item -Force $zip\n')),
]

AXES = {
    'PS_FIXED_TEMP_NAME/fixed-temp-name': {
        'iteration': 'n/a: the form does not depend on a loop',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
