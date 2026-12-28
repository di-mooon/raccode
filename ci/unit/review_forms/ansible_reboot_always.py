"""Forms of ANSIBLE_REBOOT_ALWAYS (script_standard_checks.py): data only. Form(rule_id, "axis: variant", FLAGGED or
NOT_FLAGGED, file text, path); the line of the finding ends with "# <-"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis kind code path", defaults=("playbooks/site.yml",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("ANSIBLE_REBOOT_ALWAYS/reboot-without-when", "naming: win_reboot", FLAGGED, """- hosts: win
  tasks:
    - win_reboot:  # <-
"""),
    Form("ANSIBLE_REBOOT_ALWAYS/reboot-without-when", "naming: FQCN reboot with name", FLAGGED, """- hosts: all
  tasks:
    - name: Reboot  # <-
      ansible.builtin.reboot:
        reboot_timeout: 600
"""),
    Form("ANSIBLE_REBOOT_ALWAYS/reboot-without-when", "wrapping: inside block", FLAGGED, """- hosts: all
  tasks:
    - block:
        - reboot:  # <-
"""),
    Form("ANSIBLE_REBOOT_ALWAYS/reboot-without-when", "arguments: key=value form", FLAGGED, """- hosts: all
  tasks:
    - reboot: reboot_timeout=600  # <-
"""),
    Form("ANSIBLE_REBOOT_ALWAYS/reboot-without-when", "binding: when on the task", NOT_FLAGGED, """- hosts: win
  tasks:
    - win_reboot:
      when: install.reboot_required
"""),
    Form("ANSIBLE_REBOOT_ALWAYS/reboot-without-when", "naming: reboot of another collection", NOT_FLAGGED, """- hosts: all
  tasks:
    - community.general.shutdown:
"""),
]

AXES = {
    "ANSIBLE_REBOOT_ALWAYS/reboot-without-when": {"receiver": "n/a: a module has no receiver",
             "iteration": "n/a: a reboot in a loop is the same task form",
             "strings": "n/a: the condition is when:, its text is not parsed",
             "async": "n/a: async:/poll: do not make a reboot conditional", "py2": "n/a: YAML, no Python version",
             "js": "n/a: YAML, no JavaScript"},
}
