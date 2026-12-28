"""Forms of the PS_AD_FILTER_INJECTION sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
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
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'strings: double quotes with $value', FLAGGED,
         ('param([string]$Name)\n'
          'Get-ADUser -Filter "displayName -eq \'$Name\'"  # <-\n')),
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'strings: subexpression $()', FLAGGED,
         ('foreach ($user in Import-Csv $list) {\n'
          '    Get-ADUser -Filter "displayName -eq \'$($user.Title)\'"  # <-\n'
          '}\n')),
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'binding: expression in parentheses', FLAGGED,
         ('param([string]$Group)\n'
          'Get-ADGroup -Filter ("Name -eq \'" + $Group + "\'")  # <-\n')),
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'strings: single quotes, AD reads the variable', NOT_FLAGGED,
         "Get-ADUser -Filter 'sAMAccountName -eq $name'\n"),
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'arguments: -Identity', NOT_FLAGGED,
         'Get-ADUser -Identity $name\n'),
    Form('PS_AD_FILTER_INJECTION/ldap-filter-unescaped', 'strings: double quotes with $value', FLAGGED,
         ('param([string]$Name)\n'
          'Get-ADObject -LDAPFilter "(cn=$Name)"  # <-\n')),
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'naming: a computer name cannot hold a quote', NOT_FLAGGED,
         ('param([string]$ComputerName)\n'
          'Get-ADComputer -Filter "Name -eq \'$ComputerName\'"\n')),
    Form('PS_AD_FILTER_INJECTION/ldap-filter-unescaped', 'naming: escape function', NOT_FLAGGED,
         'Get-ADObject -LDAPFilter "(cn=$(ConvertTo-LdapEscaped $name))"\n'),
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'wrapping: backtick continuation', FLAGGED,
         ('param([string]$Title)\n'
          'Get-ADUser <# <- #> `\n'
          '    -Filter "Name -eq \'$Title\'"\n')),
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'binding: a part cut from a parameter', FLAGGED,
         ("param([string]$Group)\n"
          "$short = $Group.Split('\\')\n"
          "$short = $short[$short.Length - 1]\n"
          "Get-ADGroup -Filter \"Name -like '$short'\"  # <-\n")),
    Form('PS_AD_FILTER_INJECTION/filter-expanded', 'binding: a part cut from a fixed text', NOT_FLAGGED,
         ("$short = 'corp\\admins'.Split('\\')[1]\n"
          "Get-ADGroup -Filter \"Name -like '$short'\"\n")),
    Form('PS_AD_FILTER_INJECTION/ldap-filter-unescaped', 'binding: a parameter of an Ansible module', FLAGGED,
         ("#AnsibleRequires -CSharpUtil Ansible.Basic\n"
          "$module = [Ansible.Basic.AnsibleModule]::Create($args, $spec)\n"
          "$name = $module.Params.name\n"
          "Get-ADObject -LDAPFilter \"(cn=$name)\"  # <-\n")),
    Form('PS_AD_FILTER_INJECTION/ldap-filter-unescaped', 'binding: a parameter of an Ansible module that is a number', NOT_FLAGGED,
         ("#AnsibleRequires -CSharpUtil Ansible.Basic\n"
          "$spec = @{ options = @{ id = @{ type = 'int' } } }\n"
          "$module = [Ansible.Basic.AnsibleModule]::Create($args, $spec)\n"
          "$id = $module.Params.id\n"
          "Get-ADObject -LDAPFilter \"(id=$id)\"\n")),
]

AXES = {
    'PS_AD_FILTER_INJECTION/filter-expanded': {
        'naming': 'n/a: every AD command takes -Filter the same way',
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: -Filter is the only parameter of the form',
        'iteration': 'n/a: the form does not depend on a loop',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
    'PS_AD_FILTER_INJECTION/ldap-filter-unescaped': {
        'receiver': 'n/a: a command with parameters, not a method of an object',
        'arguments': 'n/a: -LDAPFilter is the only parameter of the form',
        'iteration': 'n/a: the form does not depend on a loop',
        'binding': 'n/a: the same string forms as filter-expanded',
        'wrapping': 'n/a: the same statement joining as filter-expanded',
        'async': 'n/a: PowerShell has no async/await; a Start-Job or -Parallel script block is the same text, read the same way',
        'py2': 'n/a: PowerShell file, no Python 2 or 3.8 syntax',
        'js': 'n/a: PowerShell file, no JavaScript',
    },
}
