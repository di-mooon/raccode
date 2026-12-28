"""Forms of the PS_DOWNLOAD_NO_HASH sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_DOWNLOAD_NO_HASH/file-not-verified', 'naming: Invoke-WebRequest -OutFile', FLAGGED,
         ('Invoke-WebRequest -Uri $url -OutFile $zip  # <-\n'
          'Expand-Archive $zip $dest\n')),
    Form('PS_DOWNLOAD_NO_HASH/file-not-verified', 'receiver: WebClient.DownloadFile', FLAGGED,
         ('(New-Object Net.WebClient).DownloadFile($url, "$env:TEMP\\setup.exe")  # <-\n'
          'Start-Process "$env:TEMP\\setup.exe" -Wait\n')),
    Form('PS_DOWNLOAD_NO_HASH/file-not-verified', 'naming: Start-BitsTransfer', FLAGGED,
         ('Start-BitsTransfer -Source $url -Destination $msi  # <-\n'
          'msiexec /i $msi /qn\n')),
    Form('PS_DOWNLOAD_NO_HASH/file-not-verified', 'binding: the file is only kept, nothing runs it', NOT_FLAGGED,
         '(New-Object Net.WebClient).DownloadFile($url, $report)\n'),
    Form('PS_DOWNLOAD_NO_HASH/file-not-verified', 'naming: Get-FileHash in the script', NOT_FLAGGED,
         ('Invoke-WebRequest -Uri $url -OutFile $zip\n'
          "if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected) { throw 'bad hash' }\n")),
    Form('PS_DOWNLOAD_NO_HASH/file-not-verified', 'arguments: no -OutFile', NOT_FLAGGED,
         '$answer = Invoke-RestMethod -Uri $api\n'),
    Form('PS_DOWNLOAD_NO_HASH/file-not-verified', 'binding: the path was copied from another variable', FLAGGED,
         ("param([string]$Url, [string]$Setup)\n"
          "$file = $Setup\n"
          "Invoke-WebRequest -Uri $Url -OutFile $file  # <-\n"
          "Start-Process -FilePath $Setup -Wait\n")),
]

AXES = {
    'PS_DOWNLOAD_NO_HASH/file-not-verified': {
        'iteration': 'n/a: a file-level form: the whole script, not a statement',
        'binding': 'n/a: the download is found by its command, any variable',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: reported on the first download line of the file',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
        'arguments': 'n/a: -OutFile, DownloadFile and BITS are the naming axis',
    },
}
