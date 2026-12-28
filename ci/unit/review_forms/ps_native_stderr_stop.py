"""Forms of the PS_NATIVE_STDERR_STOP sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_NATIVE_STDERR_STOP/stderr-merged', 'naming: & docker', FLAGGED,
         ("$ErrorActionPreference = 'Stop'\n"
          '$output = & docker pull $image 2>&1  # <-\n')),
    Form('PS_NATIVE_STDERR_STOP/stderr-merged', 'binding: & $exe', FLAGGED,
         ("$ErrorActionPreference = 'Stop'\n"
          "$git = 'C:\\Program Files\\Git\\cmd\\git.exe'\n"
          '& $git fetch origin 2>&1  # <-\n')),
    Form('PS_NATIVE_STDERR_STOP/stderr-merged', 'naming: git without &', FLAGGED,
         ("$ErrorActionPreference = 'Stop'\n"
          'git fetch 2>&1  # <-\n')),
    Form('PS_NATIVE_STDERR_STOP/stderr-merged', 'wrapping: Continue just around the call', NOT_FLAGGED,
         ("$ErrorActionPreference = 'Stop'\n"
          "$prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'\n"
          '$output = & docker info 2>&1\n'
          '$ErrorActionPreference = $prev\n')),
    Form('PS_NATIVE_STDERR_STOP/stderr-merged', 'arguments: no Stop', NOT_FLAGGED,
         '$output = & docker info 2>&1\n'),
    Form('PS_NATIVE_STDERR_STOP/stderr-merged', 'wrapping: #Requires -Version 7', NOT_FLAGGED,
         ('#Requires -Version 7\n'
          "$ErrorActionPreference = 'Stop'\n"
          '$output = & docker info 2>&1\n')),
    Form('PS_NATIVE_STDERR_STOP/stderr-merged', 'arguments: a probe whose failure the script handles', FLAGGED,
         ("$ErrorActionPreference = 'Stop'\n"
          "$null = docker image inspect $Image 2>&1  # <-\n"
          "if ($LASTEXITCODE -ne 0) { docker pull $Image }\n")),
    Form('PS_NATIVE_STDERR_STOP/stderr-merged', 'arguments: a probe whose failure ends the script', NOT_FLAGGED,
         ("$ErrorActionPreference = 'Stop'\n"
          "$null = docker image inspect $Image 2>&1\n"
          "if ($LASTEXITCODE -ne 0) { throw 'no image' }\n")),
]

AXES = {
    'PS_NATIVE_STDERR_STOP/stderr-merged': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'strings': 'n/a: no string carries the form',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
