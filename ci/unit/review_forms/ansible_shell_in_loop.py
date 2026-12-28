"""Forms of ANSIBLE_SHELL_IN_LOOP (script_standard_checks.py): data only. Form(rule_id, "axis: variant", FLAGGED or
NOT_FLAGGED, file text, path); the line of the finding ends with "# <-"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis kind code path", defaults=("playbooks/site.yml",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("ANSIBLE_SHELL_IN_LOOP/command-per-item", "naming: short win_shell", FLAGGED, """- hosts: win
  tasks:
    - win_shell: Set-Service {{ item }} -StartupType Disabled  # <-
      loop: "{{ services }}"
"""),
    Form("ANSIBLE_SHELL_IN_LOOP/command-per-item", "naming: FQCN win_command", FLAGGED, """- hosts: win
  tasks:
    - ansible.windows.win_command: sc.exe stop {{ item }}  # <-
      with_items: "{{ names }}"
"""),
    Form("ANSIBLE_SHELL_IN_LOOP/command-per-item", "receiver: shell on a WinRM target", FLAGGED, """- hosts: win
  vars:
    ansible_connection: winrm
  tasks:
    - name: Stop  # <-
      shell: Stop-Service {{ item }}
      loop: [a, b]
"""),
    Form("ANSIBLE_SHELL_IN_LOOP/command-per-item", "iteration: with_dict", FLAGGED, """- hosts: win
  tasks:
    - win_powershell:  # <-
        script: Set-Item {{ item.key }} {{ item.value }}
      with_dict: "{{ settings }}"
"""),
    Form("ANSIBLE_SHELL_IN_LOOP/command-per-item", "wrapping: inside block", FLAGGED, """- hosts: win
  tasks:
    - block:
        - win_shell: Remove-Item {{ item }}  # <-
          loop: [a, b]
"""),
    Form("ANSIBLE_SHELL_IN_LOOP/command-per-item", "receiver: shell on Linux", NOT_FLAGGED, """- hosts: linux
  tasks:
    - shell: pg_ctlcluster {{ item }} start
      loop: [main]
"""),
    Form("ANSIBLE_SHELL_IN_LOOP/command-per-item", "arguments: delegate_to per item", NOT_FLAGGED, """- hosts: win
  tasks:
    - win_shell: hostname
      delegate_to: "{{ item }}"
      loop: "{{ groups.win }}"
"""),
    Form("ANSIBLE_SHELL_IN_LOOP/command-per-item", "wrapping: tests", NOT_FLAGGED, """- hosts: win
  tasks:
    - win_shell: echo {{ item }}
      loop: [a, b]
""", "tests/test.yml"),
]

AXES = {
    "ANSIBLE_SHELL_IN_LOOP/command-per-item": {"arguments": "n/a: the command text is not parsed; delegate_to is the argument axis (negative form)",
              "binding": "n/a: the loop list is bound by loop:/with_*: in the task",
              "strings": "n/a: the command text is not parsed",
              "async": "n/a: async: still starts one process per item", "py2": "n/a: YAML, no Python version",
              "js": "n/a: YAML, no JavaScript"},
}
