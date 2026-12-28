"""Forms of the PS_UNPINNED_INSTALL sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_UNPINNED_INSTALL/gallery-module', 'naming: Install-Module', FLAGGED,
         'Install-Module -Name Pester -Force  # <-\n'),
    Form('PS_UNPINNED_INSTALL/gallery-module', 'naming: Update-Module', FLAGGED,
         'Update-Module -Name Az  # <-\n'),
    Form('PS_UNPINNED_INSTALL/gallery-module', 'arguments: Update-Module to a named version', NOT_FLAGGED,
         'Update-Module -Name Az -RequiredVersion 11.0.0\n'),
    Form('PS_UNPINNED_INSTALL/gallery-module', 'naming: Save-Module', FLAGGED,
         'Save-Module -Name PSScriptAnalyzer -Path $dir  # <-\n'),
    Form('PS_UNPINNED_INSTALL/gallery-module', 'naming: in a product installer', FLAGGED,
         'Install-Module -Name DockerMsftProvider -Repository PSGallery -Force  # <-\n', path='install.ps1'),
    Form('PS_UNPINNED_INSTALL/gallery-module', 'arguments: -RequiredVersion', NOT_FLAGGED,
         'Install-Module -Name Pester -RequiredVersion 5.5.0\n'),
    Form('PS_UNPINNED_INSTALL/package-provider', 'naming: Install-Package', FLAGGED,
         'Install-Package -Name docker -ProviderName DockerMsftProvider -Force  # <-\n'),
    Form('PS_UNPINNED_INSTALL/package-provider', 'binding: own function named Install-Package', NOT_FLAGGED,
         ('function Install-Package {\n'
          '    Add-AppxPackage -Path $signed\n'
          '}\n'
          '$installed = Install-Package\n')),
    Form('PS_UNPINNED_INSTALL/package-provider', 'naming: in a product installer', NOT_FLAGGED,
         'Install-Package -Name docker -ProviderName DockerMsftProvider -Force\n', path='install.ps1'),
    Form('PS_UNPINNED_INSTALL/package-manager', 'naming: choco install', FLAGGED,
         'choco install git -y  # <-\n'),
    Form('PS_UNPINNED_INSTALL/package-manager', 'naming: winget install', FLAGGED,
         'winget install Docker.DockerDesktop --accept-package-agreements  # <-\n'),
    Form('PS_UNPINNED_INSTALL/package-manager', 'arguments: --version', NOT_FLAGGED,
         'choco install git --version 2.44.0 -y\n'),
    Form('PS_UNPINNED_INSTALL/package-manager', 'naming: in a product installer', NOT_FLAGGED,
         'winget install Docker.DockerDesktop --accept-package-agreements\n', path='install.ps1'),
]

AXES = {
    'PS_UNPINNED_INSTALL/gallery-module': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the form is a literal command line, a variable holds no part of it',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: the command is searched in the whole joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_UNPINNED_INSTALL/package-provider': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: the same -RequiredVersion rule as gallery-module',
        'iteration': 'n/a: the form does not depend on a loop',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: the same statement joining as gallery-module',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_UNPINNED_INSTALL/package-manager': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the form is a literal command line, a variable holds no part of it',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: the same statement joining as gallery-module',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
