"""Forms of the PS_ARRAY_PLUS_EQUALS sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'iteration: foreach', FLAGGED,
         ('$result = @()\n'
          'foreach ($line in $lines) {\n'
          '    $result += $line.Trim()  # <-\n'
          '}\n')),
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'iteration: ForEach-Object', FLAGGED,
         ('$names = @()\n'
          'Get-ChildItem | ForEach-Object {\n'
          '    $names += $_.Name  # <-\n'
          '}\n')),
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'iteration: for', FLAGGED,
         ('$items = @()\n'
          'for ($i = 0; $i -lt 10; $i++) {\n'
          '    $items += $i  # <-\n'
          '}\n')),
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'iteration: while', FLAGGED,
         ('$items = @()\n'
          'while ($queue.Count) {\n'
          '    $items += $queue.Dequeue()  # <-\n'
          '}\n')),
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'iteration: % alias', FLAGGED,
         ('$out = @()\n'
          '$list | % {\n'
          '    $out += $_  # <-\n'
          '}\n')),
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'binding: number, not an array', NOT_FLAGGED,
         ('$total = 0\n'
          'foreach ($x in $xs) {\n'
          '    $total += $x\n'
          '}\n')),
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'iteration: outside a loop', NOT_FLAGGED,
         ('$items = @()\n'
          "$items += 'one'\n")),
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'binding: output of the loop', NOT_FLAGGED,
         '$names = foreach ($item in $items) { $item.Name }\n'),
    Form('PS_ARRAY_PLUS_EQUALS/append-in-loop', 'binding: lines of a file written back', NOT_FLAGGED,
         ('$lines = Get-Content $Path\n'
          '$result = @()\n'
          'foreach ($line in $lines) {\n'
          '    $result += $line.Trim()\n'
          '}\n'
          'Set-Content -Path $Path -Value $result -Encoding UTF8\n')),
]

AXES = {
    'PS_ARRAY_PLUS_EQUALS/append-in-loop': {
        'naming': 'n/a: += is an operator, it has no other name',
        'receiver': 'n/a: the array is a variable, not an object member',
        'arguments': 'n/a: the form has no parameters',
        'strings': 'n/a: no string carries the form',
        'wrapping': 'n/a: the loop forms cover the blocks around it',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
