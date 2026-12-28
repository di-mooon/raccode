"""Forms of the PS_NO_SHOULDPROCESS sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_NO_SHOULDPROCESS/system-change', 'naming: Stop-Service', FLAGGED,
         ('[CmdletBinding()]\n'
          'param([string]$Name)\n'
          "$ErrorActionPreference = 'Stop'\n"
          'Stop-Service -Name $Name -Force  # <-\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'naming: Remove-LocalUser', FLAGGED,
         ('param([string]$User)\n'
          'Remove-LocalUser -Name $User  # <-\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'naming: sc.exe', FLAGGED,
         ('param([string]$Path)\n'
          'sc.exe create svc binPath= $Path  # <-\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'naming: reg add', FLAGGED,
         ('param([string]$Value)\n'
          'reg add HKLM\\Software\\App /v Mode /d $Value /f  # <-\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'arguments: SupportsShouldProcess', NOT_FLAGGED,
         ('[CmdletBinding(SupportsShouldProcess = $true)]\n'
          'param([string]$Name)\n'
          'if ($PSCmdlet.ShouldProcess($Name)) { Stop-Service -Name $Name }\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'binding: own started process', NOT_FLAGGED,
         ('param([string]$App)\n'
          '$p = Start-Process $App -PassThru\n'
          'Stop-Process -Id $p.Id -Force\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'iteration: own processes in a loop', NOT_FLAGGED,
         ('param([string]$Py)\n'
          '$children = @()\n'
          '$children += Start-Process -FilePath $Py -PassThru\n'
          'foreach ($child in $children) { Stop-Process -Id $child.Id -Force }\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'naming: session only (Set-Clipboard)', NOT_FLAGGED,
         ('param([string]$Text)\n'
          'Set-Clipboard -Value $Text\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'arguments: own -DryRun switch', NOT_FLAGGED,
         ('param([switch]$DryRun)\n'
          'if (-not $DryRun) { Stop-Service docker }\n')),
    Form('PS_NO_SHOULDPROCESS/system-change', 'wrapping: no param() block', NOT_FLAGGED,
         'Add-AppPackage -path $Args[0]\n'),
    Form('PS_NO_SHOULDPROCESS/system-change', 'naming: smoke test', NOT_FLAGGED,
         ('param([string]$Pkg)\n'
          'Add-AppxPackage -Path $Pkg\n'), path='smoke-msix.ps1'),
]

AXES = {
    'PS_NO_SHOULDPROCESS/system-change': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'strings': 'n/a: a command name, not a string, carries the form',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
