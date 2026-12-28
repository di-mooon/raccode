"""Forms of the PS_WIN32_PRODUCT sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_WIN32_PRODUCT/win32-product-query', 'naming: Get-WmiObject', FLAGGED,
         "Get-WmiObject -Class Win32_Product | Where-Object Name -like '*Agent*'  # <-\n"),
    Form('PS_WIN32_PRODUCT/win32-product-query', 'strings: WQL query', FLAGGED,
         'Get-CimInstance -Query "SELECT * FROM Win32_Product WHERE Name LIKE \'%Java%\'"  # <-\n'),
    Form('PS_WIN32_PRODUCT/win32-product-query', 'naming: gwmi alias', FLAGGED,
         'gwmi win32_product  # <-\n'),
    Form('PS_WIN32_PRODUCT/win32-product-query', 'naming: Uninstall registry keys', NOT_FLAGGED,
         "Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*'\n"),
    Form('PS_WIN32_PRODUCT/win32-product-query', 'strings: in a comment', NOT_FLAGGED,
         ('# never use Win32_Product\n'
          'Get-Package\n')),
]

AXES = {
    'PS_WIN32_PRODUCT/win32-product-query': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: any parameters',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the form is a literal command line, a variable holds no part of it',
        'wrapping': 'n/a: the class name is searched in the whole joined statement',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
