"""Forms of the PS_SCRIPT_CALL sub-rules (data only; ci/check_package.py checks that every sub-rule has a FLAGGED and a
NOT_FLAGGED form and that every axis is a form or "n/a: <reason>").

Form(rule_id, axis_variant, kind, code, path, other_files): code is the caller at path (caller.ps1 by default),
other_files are the started scripts ({name: text}).
A FLAGGED form is reported with rule_id on the line marked "# <-"; a NOT_FLAGGED form has no finding of rule_id.
"""
import collections

FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
Form = collections.namedtuple("Form", "rule_id axis_variant kind code path other_files",
                              defaults=("caller.ps1", None))

DEPLOY = "[CmdletBinding()]\nparam([string]$Server, [Alias('Ver')][string]$Version, [switch]$Force)\nWrite-Output $Server\n"
NEEDS = "[CmdletBinding()]\nparam([Parameter(Mandatory)][string]$Server, [string]$Version)\nWrite-Output $Server\n"
SETS = "[CmdletBinding()]\nparam([Parameter(Mandatory, ParameterSetName = 'One')][string]$Server, [Parameter(ParameterSetName = 'All')][switch]$All)\nWrite-Output $Server\n"
OPEN = "param([string]$Server)\nWrite-Output $Server $args\n"
REST = "param([string]$Server, [Parameter(ValueFromRemainingArguments)]$Rest)\nWrite-Output $Server $Rest\n"
DYNAMIC = "[CmdletBinding()]\nparam([string]$Server)\ndynamicparam { Get-MyParameters }\nprocess { Write-Output $Server }\n"
OWN_ARGS = "param([string]$Server)\nfunction Show { Write-Output $args }\nShow $Server\n"
TOOL = "tools/deploy.ps1"

FORMS = [
    Form("PS_SCRIPT_CALL/unknown-parameter", 'arguments: a name the script does not have', FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Sever srv01  # <-\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'arguments: the right names, an alias', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Server srv01 -Ver 5 -Force\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'arguments: common parameters', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Server srv01 -Verbose -ErrorAction Stop\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'arguments: a shortened name', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Serv srv01\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'arguments: the script reads $args', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Sever srv01\n", other_files={TOOL: OPEN}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'arguments: $args belongs to a function of the script', FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Sever srv01  # <-\n", other_files={TOOL: OWN_ARGS}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'arguments: ValueFromRemainingArguments', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Sever srv01\n", other_files={TOOL: REST}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'arguments: dynamic parameters', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Sever srv01\n", other_files={TOOL: DYNAMIC}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'binding: splatting', NOT_FLAGGED,
         "$options = @{ Sever = 'srv01' }\n& \"$PSScriptRoot\\tools\\deploy.ps1\" @options\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'binding: the script is in a variable', NOT_FLAGGED,
         "& $script -Sever srv01\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'naming: a script outside the repository', NOT_FLAGGED,
         "& 'C:\\Vendor\\deploy.ps1' -Sever srv01\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'naming: another folder with the same file name', NOT_FLAGGED,
         "& \"$PSScriptRoot\\vendor\\deploy.ps1\" -Sever srv01\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'strings: powershell.exe -Command', FLAGGED,
         "powershell.exe -NoProfile -Command \"& .\\tools\\deploy.ps1 -Sever srv01\"  # <-\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'strings: the call stands in a message', NOT_FLAGGED,
         "Write-Host 'Run .\\tools\\deploy.ps1 -Sever srv01'\n", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'wrapping: subprocess with a list', FLAGGED,
         "import subprocess\n\n\ndef run(name):\n    subprocess.run([\"powershell\", \"-File\", \"tools/deploy.ps1\", \"-Sever\", name], check=True)  # <-\n",
         path="run.py", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'wrapping: subprocess with the right names', NOT_FLAGGED,
         "import subprocess\n\n\ndef run(name):\n    subprocess.run([\"powershell\", \"-File\", \"tools/deploy.ps1\", \"-Server\", name], check=True)\n",
         path="run.py", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'wrapping: a program that is not PowerShell', NOT_FLAGGED,
         "import subprocess\n\n\ndef run(name):\n    subprocess.run([\"signtool\", \"tools/deploy.ps1\", \"-Sever\", name], check=True)\n",
         path="run.py", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'wrapping: Ansible script', FLAGGED,
         "- hosts: windows\n  tasks:\n    - name: Deploy\n      ansible.builtin.script: tools/deploy.ps1 -Sever srv01  # <-\n",
         path="site.yml", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'wrapping: a jinja value is no name', NOT_FLAGGED,
         "- hosts: windows\n  tasks:\n    - name: Deploy\n      ansible.builtin.script: tools/deploy.ps1 -Server {{ name }} {{ more_options }}\n",
         path="site.yml", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'receiver: -f of git and pytest is no -File', NOT_FLAGGED,
         "import subprocess\n\nsubprocess.run([\"git\", \"add\", \"-f\", \"tools/deploy.ps1\", \"-Sever\"])\nsubprocess.run([\"pytest\", \"-f\", \"tools/deploy.ps1\", \"-Sever\"])\n",
         path="run.py", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'strings: a command line that runs', FLAGGED,
         "import os\n\ncommand = \"powershell -File tools/deploy.ps1 -Sever srv01\"  # <-\nos.system(command)\n",
         path="run.py", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'strings: a command line in a log message', NOT_FLAGGED,
         "import logging\n\nlogging.info(\"powershell -File tools/deploy.ps1 -Sever srv01\")\n",
         path="run.py", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'naming: a script copied to the folder of the call', FLAGGED,
         "- hosts: windows\n  tasks:\n    - name: Copy\n      win_copy:\n        src: tools/deploy.ps1\n        dest: C:\\temp\\\n    - name: Run\n      win_shell: C:\\temp\\deploy.ps1 -Sever srv01  # <-\n",
         path="site.yml", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/unknown-parameter", 'naming: a script of the machine, ours is copied elsewhere', NOT_FLAGGED,
         "- hosts: windows\n  tasks:\n    - name: Copy\n      win_copy:\n        src: tools/deploy.ps1\n        dest: C:\\temp\\\n    - name: Run\n      win_shell: C:\\vendor\\deploy.ps1 -Sever srv01\n",
         path="site.yml", other_files={TOOL: DEPLOY}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'arguments: the mandatory parameter is not given', FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Version 5  # <-\n", other_files={TOOL: NEEDS}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'arguments: given by position', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" srv01 -Version 5\n", other_files={TOOL: NEEDS}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'arguments: mandatory in one parameter set only', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -All\n", other_files={TOOL: SETS}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'naming: a shortened name', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" -Serv srv01\n", other_files={TOOL: NEEDS}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'binding: splatting', NOT_FLAGGED,
         "& \"$PSScriptRoot\\tools\\deploy.ps1\" @options\n", other_files={TOOL: NEEDS}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'strings: powershell.exe -Command', FLAGGED,
         "powershell.exe -NoProfile -Command \"& .\\tools\\deploy.ps1 -Version 5\"  # <-\n", other_files={TOOL: NEEDS}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'wrapping: a list that grows', NOT_FLAGGED,
         "import subprocess\n\n\ndef run(name):\n    command = [\"powershell\", \"-File\", \"tools/deploy.ps1\"]\n    command += [\"-Server\", name]\n    subprocess.run(command, check=True)\n",
         path="run.py", other_files={TOOL: NEEDS}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'wrapping: subprocess with a whole list', FLAGGED,
         "import subprocess\n\n\ndef run():\n    subprocess.run([\"powershell\", \"-File\", \"tools/deploy.ps1\", \"-Version\", \"5\"], check=True)  # <-\n",
         path="run.py", other_files={TOOL: NEEDS}),
    Form("PS_SCRIPT_CALL/missing-mandatory", 'wrapping: a test that expects the error', NOT_FLAGGED,
         "Describe 'deploy' {\n    It 'asks for a server' {\n        { & \"$PSScriptRoot\\tools\\deploy.ps1\" -Version 5 } | Should -Throw\n    }\n}\n",
         path="deploy.tests.ps1", other_files={TOOL: NEEDS}),
]

AXES = {
    "PS_SCRIPT_CALL/unknown-parameter": {
                'iteration': 'n/a: a call in a loop is read as any other call',
        'async': 'n/a: asyncio.create_subprocess_exec takes the program and its arguments one by one, not in a list',
        'py2': 'n/a: the caller is read with ast, a file of Python 2 is left alone',
        'js': 'n/a: JavaScript callers are not read',
    },
    "PS_SCRIPT_CALL/missing-mandatory": {
        'receiver': 'n/a: a script is started, not a method of an object',
        'iteration': 'n/a: a call in a loop is read as any other call',
        'async': 'n/a: asyncio.create_subprocess_exec takes the program and its arguments one by one, not in a list',
        'py2': 'n/a: the caller is read with ast, a file of Python 2 is left alone',
        'js': 'n/a: JavaScript callers are not read',
    },
}
