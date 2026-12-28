"""Forms of the PS_UNNEEDED_FUNCTION sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
NOT_FLAGGED form and that every axis is a form or "n/a: <reason>").

Form(rule_id, axis_variant, kind, code, path, other_files): code is the PowerShell file at path (script.ps1 by
default), other_files are more tracked files of the same repository ({name: text}).
A FLAGGED form is reported with rule_id on the line marked "# <-"; a NOT_FLAGGED form has no finding of rule_id.
"""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path other_files",
                              defaults=("script.ps1", None))

BODY = ("    param([string]$ComputerName, [string]$Drive = 'C:')\n"
        "    $disk = Get-CimInstance Win32_LogicalDisk -ComputerName $ComputerName -Filter \"DeviceID='$Drive'\"\n"
        "    if (-not $disk) { throw \"no disk $Drive on $ComputerName\" }\n"
        "    $free = [math]::Round($disk.FreeSpace / 1GB, 1)\n"
        "    [pscustomobject]@{ Computer = $ComputerName; Drive = $Drive; FreeGB = $free }\n"
        "}\n")
SPACE = "function Get-FreeSpace {\n" + BODY

FORMS = [
    Form("PS_UNNEEDED_FUNCTION/copied-function", 'naming: the same function in another script', FLAGGED,
         ". $PSScriptRoot/lib/common.ps1\nfunction Get-FreeSpace {  # <-\n" + BODY + "Get-FreeSpace srv01\n", other_files={"lib/disk.ps1": SPACE}),
    Form("PS_UNNEEDED_FUNCTION/copied-function", 'wrapping: a script that loads nothing stands alone', NOT_FLAGGED,
         "function Get-FreeSpace {\n" + BODY + "Get-FreeSpace srv01\n", other_files={"lib/disk.ps1": SPACE}),
    Form("PS_UNNEEDED_FUNCTION/copied-function", 'wrapping: twice in one file', FLAGGED,
         "function Get-FreeSpace {  # <-\n" + BODY + "function Start-Check {\n    function Get-FreeSpace {\n" + BODY + "    Get-FreeSpace srv01\n}\nStart-Check\n"),
    Form("PS_UNNEEDED_FUNCTION/copied-function", 'naming: the same name, another body', NOT_FLAGGED,
         "function Get-FreeSpace {\n" + BODY.replace("FreeSpace", "Size") + "Get-FreeSpace srv01\n", other_files={"lib/disk.ps1": SPACE}),
    Form("PS_UNNEEDED_FUNCTION/copied-function", 'wrapping: other comments, spaces and capital letters', FLAGGED,
         ". $PSScriptRoot/lib/common.ps1\nfunction Get-FreeSpace {  # <-\n    # free space of a disk\n" + BODY.replace("$disk", "$Disk") + "Get-FreeSpace srv01\n",
         other_files={"lib/disk.ps1": SPACE}),
    Form("PS_UNNEEDED_FUNCTION/copied-function", 'wrapping: one module kept for two versions', NOT_FLAGGED, SPACE, path="v2/Disk.psm1", other_files={"v1/Disk.psm1": SPACE}),
    Form("PS_UNNEEDED_FUNCTION/copied-function", 'arguments: a short function', NOT_FLAGGED,
         "function Get-Now { Get-Date }\nGet-Now\n", other_files={"lib/now.ps1": "function Get-Now { Get-Date }\n"}),
    Form("PS_UNNEEDED_FUNCTION/uncalled-function", 'naming: no other place has the name', FLAGGED,
         "function Get-OldReport {  # <-\n    Get-Service\n}\nWrite-Output 'done'\n"),
    Form("PS_UNNEEDED_FUNCTION/uncalled-function", 'naming: called in the same script', NOT_FLAGGED,
         "function Get-OldReport {\n    Get-Service\n}\nGet-OldReport\n"),
    Form("PS_UNNEEDED_FUNCTION/uncalled-function", 'wrapping: called from another file', NOT_FLAGGED,
         "function Get-OldReport {\n    Get-Service\n}\nWrite-Output 'done'\n", other_files={"run.ps1": ". ./script.ps1\nGet-OldReport\n"}),
    Form("PS_UNNEEDED_FUNCTION/uncalled-function", 'wrapping: an exported function of a module', NOT_FLAGGED,
         "function Get-OldReport {\n    Get-Service\n}\n", path="Tools.psm1"),
    Form("PS_UNNEEDED_FUNCTION/uncalled-function", 'strings: the name is put together at run time', NOT_FLAGGED,
         "function Install-Agent {\n    Get-Service\n}\n& \"Install-$Name\"\n"),
    Form("PS_UNNEEDED_FUNCTION/uncalled-function", 'strings: the name in a text has a computed end', NOT_FLAGGED,
         "function Send-TeamMail {\n    Get-Service\n}\n$command = Get-Item \"function:Send-Team$Kind\"\nWrite-Output \"Send-Team$Kind\"\n"),
]

AXES = {
    "PS_UNNEEDED_FUNCTION/copied-function": {
        'receiver': 'n/a: a function definition, not a call on an object',
        'iteration': 'n/a: the rule looks at definitions, a loop changes nothing',
        'binding': 'n/a: a function is not bound to a name by an assignment',
        'async': 'n/a: PowerShell has no async/await',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
        'strings': 'n/a: the text of the function is compared as a whole',
    },
    "PS_UNNEEDED_FUNCTION/uncalled-function": {
        'receiver': 'n/a: a function definition, not a call on an object',
        'iteration': 'n/a: the rule looks at definitions, a loop changes nothing',
        'binding': 'n/a: a function is not bound to a name by an assignment',
        'async': 'n/a: PowerShell has no async/await',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
        'arguments': 'n/a: the arguments of a call are not read',
    },
}
