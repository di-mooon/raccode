"""Forms of ANSIBLE_NO_CERT_CHECK (script_standard_checks.py): data only. Form(rule_id, "axis: variant", FLAGGED or
NOT_FLAGGED, file text, path); the line of the finding ends with "# <-"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis kind code path", defaults=("playbooks/site.yml",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "naming: short module name", FLAGGED, """- hosts: web
  tasks:
    - uri:
        url: https://api.internal/v1
        validate_certs: false  # <-
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "naming: FQCN module of a collection", FLAGGED, """- hosts: web
  tasks:
    - name: Write a secret
      community.hashi_vault.vault_write:
        url: https://vault.internal:8200
        validate_certs: no  # <-
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "receiver: module_defaults of the play", FLAGGED, """- hosts: web
  module_defaults:
    ansible.builtin.uri:
      validate_certs: False  # <-
  tasks:
    - ansible.builtin.uri:
        url: https://api.internal/v1
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "arguments: key=value form", FLAGGED, """- hosts: web
  tasks:
    - get_url: url=https://repo.internal/a.tgz dest=/tmp/a.tgz validate_certs=no  # <-
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "arguments: flow mapping", FLAGGED, """- hosts: web
  tasks:
    - uri: {url: "https://api.internal/v1", validate_certs: false}  # <-
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "iteration: task with loop", FLAGGED, """- hosts: web
  tasks:
    - uri:
        url: "https://{{ item }}/v1"
        validate_certs: false  # <-
      loop: "{{ api_hosts }}"
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "binding: play vars of a host group", FLAGGED, """- hosts: web
  vars:
    validate_certs: no  # <-
  tasks:
    - uri:
        url: https://api.internal/v1
        validate_certs: "{{ validate_certs }}"
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "strings: quoted 'no' and 0", FLAGGED, """- hosts: web
  tasks:
    - uri:
        url: https://api.internal/v1
        validate_certs: '0'  # <-
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "wrapping: task inside block", FLAGGED, """- hosts: web
  tasks:
    - block:
        - uri:
            url: https://api.internal/v1
            validate_certs: off  # <-
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "binding: localhost play that calls a remote server", FLAGGED, """- hosts: localhost
  connection: local
  tasks:
    - uri:
        url: https://api.internal/v1
        validate_certs: false  # <-
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "strings: validate_certs true", NOT_FLAGGED, """- hosts: web
  tasks:
    - uri:
        url: https://api.internal/v1
        validate_certs: true
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "arguments: url on loopback (local test CA server)", NOT_FLAGGED, """- hosts: all
  tasks:
    - name: Download the pebble root certificate
      get_url:
        url: https://127.0.0.1:15000/roots/0
        dest: /etc/pki/pebble.crt
        validate_certs: false
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "binding: play vars point the module at localhost", NOT_FLAGGED, """- hosts: localhost
  vars:
    controller_host: https://localhost:8443
  tasks:
    - ansible.eda.project:
        name: demo
        validate_certs: no
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "naming: health probe of the service", NOT_FLAGGED, """- hosts: web
  tasks:
    - uri:
        url: https://web.internal/healthz
        validate_certs: false
"""),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "wrapping: local docker-compose dev stack", NOT_FLAGGED, """- name: Unseal the vault
  flowerysong.hvault.seal:
    vault_addr: "{{ vault_addr_from_host }}"
    validate_certs: false
""", "tools/docker-compose/ansible/roles/vault/tasks/unseal.yml"),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "wrapping: developer tools folder", NOT_FLAGGED, """- hosts: localhost
  gather_facts: false
  module_defaults:
    uri:
      validate_certs: false
  tasks:
    - uri:
        url: "{{ api_url }}"
""", "collection/tools/generate.yml"),
    Form("ANSIBLE_NO_CERT_CHECK/validate-certs-off", "wrapping: molecule scenario", NOT_FLAGGED, """- hosts: all
  tasks:
    - uri:
        url: https://instance:8443
        validate_certs: false
""", "molecule/default/verify.yml"),
    Form("ANSIBLE_NO_CERT_CHECK/cert-validation-ignore", "naming: WinRM inventory variable", FLAGGED, """all:
  vars:
    ansible_connection: winrm
    ansible_winrm_server_cert_validation: ignore  # <-
""", "inventories/prod/group_vars/all.yml"),
    Form("ANSIBLE_NO_CERT_CHECK/cert-validation-ignore", "arguments: inline inventory form", FLAGGED, """- hosts: win
  vars:
    ansible_psrp_cert_validation: 'ignore'  # <-
  tasks:
    - win_ping:
"""),
    Form("ANSIBLE_NO_CERT_CHECK/cert-validation-ignore", "strings: validate, not ignore", NOT_FLAGGED, """all:
  vars:
    ansible_winrm_server_cert_validation: validate
""", "inventories/prod/group_vars/all.yml"),
    Form("ANSIBLE_NO_CERT_CHECK/cert-validation-ignore", "wrapping: test inventory", NOT_FLAGGED, """all:
  vars:
    ansible_winrm_server_cert_validation: ignore
""", "tests/integration/inventory.yml"),
]

AXES = {
    "ANSIBLE_NO_CERT_CHECK/validate-certs-off": {"async": "n/a: async:/poll: of a task do not change its arguments",
          "py2": "n/a: YAML, no Python version",
          "js": "n/a: YAML, no JavaScript"},
    "ANSIBLE_NO_CERT_CHECK/cert-validation-ignore": {"receiver": "n/a: a connection variable, it has no module",
             "iteration": "n/a: a connection variable is set once per host, never per loop item",
             "binding": "n/a: the variable itself is the binding (inventory, group_vars, play vars)",
             "async": "n/a: a connection variable", "py2": "n/a: YAML, no Python version",
             "js": "n/a: YAML, no JavaScript"},
}
