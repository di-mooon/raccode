"""Forms of the PS_PROGRESS sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_PROGRESS/web-download', 'naming: Invoke-WebRequest -OutFile', FLAGGED,
         'Invoke-WebRequest -Uri https://example.com/app.zip -OutFile $zip  # <-\n'),
    Form('PS_PROGRESS/web-download', 'naming: iwr alias', FLAGGED,
         'iwr https://example.com/app-setup.exe -OutFile $setup  # <-\n'),
    Form('PS_PROGRESS/web-download', 'naming: Start-BitsTransfer has its own bar, not the slow one', NOT_FLAGGED,
         'Start-BitsTransfer -Source https://example.com/app.zip -Destination $file\n'),
    Form('PS_PROGRESS/web-download', 'wrapping: inside a function with retries', FLAGGED,
         ('function Get-File {\n'
          '    param($Url, $Out)\n'
          '    for ($a = 1; $a -le 3; $a++) {\n'
          '        try { Invoke-WebRequest -Uri $Url -OutFile $Out -ErrorAction Stop; return } catch { Start-Sleep 2 }  # <-\n'
          '    }\n'
          '}\n'
          "Get-File -Url 'https://example.com/app.iso' -Out $iso\n")),
    Form('PS_PROGRESS/web-download', 'arguments: request kept in memory', NOT_FLAGGED,
         '$null = Invoke-WebRequest -Uri $api -Method Post -Body $json\n'),
    Form('PS_PROGRESS/web-download', 'binding: splatted request without -OutFile', NOT_FLAGGED,
         ("$params = @{ Uri = $url; Method = 'POST' }\n"
          '$cmd = Get-Command -Name Invoke-WebRequest\n'
          '$null = Invoke-WebRequest @params\n')),
    Form('PS_PROGRESS/web-download', 'binding: ProgressPreference set', NOT_FLAGGED,
         ("$ProgressPreference = 'SilentlyContinue'\n"
          'Invoke-WebRequest -Uri $url -OutFile $zip\n')),
    Form('PS_PROGRESS/archive', 'naming: Expand-Archive', FLAGGED,
         'Expand-Archive -Path $zip -DestinationPath $dest  # <-\n'),
    Form('PS_PROGRESS/archive', 'naming: Compress-Archive', FLAGGED,
         'Compress-Archive -Path $src -DestinationPath $zip  # <-\n'),
    Form('PS_PROGRESS/archive', 'wrapping: #Requires -Version 7', NOT_FLAGGED,
         ('#Requires -Version 7\n'
          'Expand-Archive -Path $zip -DestinationPath $dest\n')),
    Form('PS_PROGRESS/copy-to-session', 'naming: Copy-Item -ToSession', FLAGGED,
         'Copy-Item $file -Destination C:\\Temp -ToSession $session  # <-\n'),
    Form('PS_PROGRESS/copy-to-session', 'arguments: local copy', NOT_FLAGGED,
         'Copy-Item $file -Destination C:\\Temp\n'),
]

AXES = {
    'PS_PROGRESS/web-download': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: a file-level form: the whole script, not a statement',
        'strings': 'n/a: no string carries the form',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_PROGRESS/archive': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: every Expand/Compress-Archive call is slow',
        'iteration': 'n/a: a file-level form: the whole script, not a statement',
        'binding': 'n/a: the same ProgressPreference rule as web-download',
        'strings': 'n/a: no string carries the form',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_PROGRESS/copy-to-session': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'iteration': 'n/a: a file-level form: the whole script, not a statement',
        'binding': 'n/a: the same ProgressPreference rule as web-download',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: the same file-level rules as web-download',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
