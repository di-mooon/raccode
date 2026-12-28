"""Forms of ANSIBLE_LEGACY_MODULE (script_standard_checks.py): data only. Form(rule_id, "axis: variant", FLAGGED or
NOT_FLAGGED, file text, path); the line of the finding ends with "# <-"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis kind code path", defaults=("playbooks/site.yml",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("ANSIBLE_LEGACY_MODULE/win-domain-module", "naming: short name", FLAGGED, """- hosts: dc
  tasks:
    - win_domain_user:  # <-
        name: bob
"""),
    Form("ANSIBLE_LEGACY_MODULE/win-domain-module", "naming: FQCN of ansible.windows", FLAGGED, """- hosts: dc
  tasks:
    - ansible.windows.win_domain_group:  # <-
        name: admins
"""),
    Form("ANSIBLE_LEGACY_MODULE/win-domain-module", "naming: community.windows", FLAGGED, """- hosts: dc
  tasks:
    - community.windows.win_domain_computer:  # <-
        name: pc1
"""),
    Form("ANSIBLE_LEGACY_MODULE/win-domain-module", "arguments: key=value form", FLAGGED, """- hosts: dc
  tasks:
    - win_domain_membership: dns_domain_name=corp.example state=domain  # <-
"""),
    Form("ANSIBLE_LEGACY_MODULE/win-domain-module", "iteration: with loop", FLAGGED, """- hosts: dc
  tasks:
    - win_domain_user:  # <-
        name: "{{ item }}"
      loop: [a, b]
"""),
    Form("ANSIBLE_LEGACY_MODULE/win-domain-module", "wrapping: inside block", FLAGGED, """- hosts: dc
  tasks:
    - block:
        - win_domain:  # <-
            dns_domain_name: corp.example
"""),
    Form("ANSIBLE_LEGACY_MODULE/win-domain-module", "naming: microsoft.ad module", NOT_FLAGGED, """- hosts: dc
  tasks:
    - microsoft.ad.user:
        name: bob
"""),
    Form("ANSIBLE_LEGACY_MODULE/win-domain-module", "naming: other win_ module", NOT_FLAGGED, """- hosts: dc
  tasks:
    - win_user:
        name: bob
"""),
]

AXES = {
    "ANSIBLE_LEGACY_MODULE/win-domain-module": {"receiver": "n/a: a module has no receiver",
             "binding": "n/a: a module name is not bound to a variable",
             "strings": "n/a: the module is a key, not a string value",
             "async": "n/a: async:/poll: do not change the module", "py2": "n/a: YAML, no Python version",
             "js": "n/a: YAML, no JavaScript"},
}
