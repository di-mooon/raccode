"""Forms of the PS_REMOVE_RECURSE sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_REMOVE_RECURSE/root-folder', "strings: 'C:\\'", FLAGGED,
         "Remove-Item 'C:\\' -Recurse -Force  # <-\n"),
    Form('PS_REMOVE_RECURSE/root-folder', 'naming: rd alias', FLAGGED,
         "rd 'C:\\Users' -Recurse  # <-\n"),
    Form('PS_REMOVE_RECURSE/root-folder', 'strings: a project folder', NOT_FLAGGED,
         "Remove-Item 'C:\\Temp\\build' -Recurse -Force\n"),
    Form('PS_REMOVE_RECURSE/computed-path', 'binding: Join-Path of two variables', FLAGGED,
         ('param([string]$Name)\n'
          '$target = Join-Path $base $Name\n'
          'Remove-Item $target -Recurse -Force  # <-\n')),
    Form('PS_REMOVE_RECURSE/computed-path', 'arguments: -r abbreviation', FLAGGED,
         ('param([string]$Dir)\n'
          'Remove-Item -r -fo $Dir  # <-\n')),
    Form('PS_REMOVE_RECURSE/computed-path', 'receiver: [IO.Directory]::Delete', FLAGGED,
         ('param([string]$Dir)\n'
          '[IO.Directory]::Delete($Dir, $true)  # <-\n')),
    Form('PS_REMOVE_RECURSE/computed-path', 'strings: variable in a string', FLAGGED,
         ('param([string]$Name)\n'
          'Remove-Item -Recurse -Force "$root\\$Name"  # <-\n')),
    Form('PS_REMOVE_RECURSE/computed-path', 'binding: a value nothing is known about', NOT_FLAGGED,
         'Remove-Item -Recurse -Force "$root\\$name"\n'),
    Form('PS_REMOVE_RECURSE/computed-path', 'binding: a folder the environment names', NOT_FLAGGED,
         ("$script:InstallRoot = if ($env:INSTALL_PREFIX) { $env:INSTALL_PREFIX } else { 'data' }\n"
          'Remove-Item -Recurse -Force $script:InstallRoot\n')),
    Form('PS_REMOVE_RECURSE/computed-path', 'binding: fixed path from a root and a literal name', NOT_FLAGGED,
         ("$DataName = 'com.example.viewer'\n"
          '$Installer = Join-Path $env:LOCALAPPDATA $DataName\n'
          'Remove-Item -Recurse -Force $Installer\n')),
    Form('PS_REMOVE_RECURSE/computed-path', 'binding: path checked before', NOT_FLAGGED,
         ('$full = [IO.Path]::GetFullPath($dir)\n'
          "if (-not $full.StartsWith($root + '\\')) { throw 'outside' }\n"
          'Remove-Item $full -Recurse\n')),
    Form('PS_REMOVE_RECURSE/computed-path', 'arguments: no -Recurse', NOT_FLAGGED,
         'Remove-Item $file -Force\n'),
]

AXES = {
    'PS_REMOVE_RECURSE/root-folder': {
        'receiver': 'n/a: the same [IO.Directory]::Delete form as computed-path',
        'arguments': 'n/a: the same -Recurse forms as computed-path',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: a literal root; a variable is computed-path',
        'wrapping': 'n/a: the same statement joining as computed-path',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_REMOVE_RECURSE/computed-path': {
        'naming': 'n/a: rm, ri, rd, rmdir, del, erase are read as Remove-Item (root-folder shows rd)',
        'iteration': 'n/a: the form does not depend on a loop',
        'wrapping': 'n/a: the delete is searched in the whole joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
