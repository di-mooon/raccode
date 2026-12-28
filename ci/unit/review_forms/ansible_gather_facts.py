"""Forms of ANSIBLE_GATHER_FACTS (script_standard_checks.py): data only. Form(rule_id, "axis: variant", FLAGGED or
NOT_FLAGGED, file text, path, other files of the repository {path: text}); the line of the finding ends with "# <-"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis kind code path other_files", defaults=("playbooks/site.yml", None))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "naming: hosts of a group", FLAGGED, """- hosts: web  # <-
  tasks:
    - shell: echo hi
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "naming: name before hosts", FLAGGED, """- name: Example play
  hosts: all  # <-
  tasks:
    - ansible.builtin.service:
        name: nginx
        state: restarted
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "receiver: second play of the file", FLAGGED, """- hosts: all
  gather_facts: false
  tasks:
    - ping:

- hosts: app  # <-
  tasks:
    - service: name=app state=started
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "arguments: serial play with pre_tasks", FLAGGED, """- hosts: app  # <-
  serial: 1
  pre_tasks:
    - haproxy: state=disabled host={{ inventory_hostname }}
  tasks:
    - pause: seconds=5
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "binding: connection variables only (not facts)", FLAGGED, """- hosts: all  # <-
  tasks:
    - debug:
        msg: "{{ ansible_host }} {{ ansible_user }}"
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "strings: quoted group pattern", FLAGGED, """- hosts: "kube_node:kube_control_plane"  # <-
  tasks:
    - file:
        path: /etc/kubernetes/cloud_config
        state: absent
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "wrapping: tasks inside block", FLAGGED, """- hosts: all  # <-
  tasks:
    - block:
        - command: cloud-init status --wait
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "iteration: loop over items", FLAGGED, """- hosts: all  # <-
  tasks:
    - file:
        path: "/opt/{{ item }}"
        state: directory
      loop: [a, b]
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "binding: gather_facts set", NOT_FLAGGED, """- hosts: all
  gather_facts: false
  tasks:
    - shell: echo hi
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "naming: facts read by a task", NOT_FLAGGED, """- hosts: all
  tasks:
    - debug:
        msg: "{{ ansible_distribution }}"
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "receiver: roles of the play may read facts", NOT_FLAGGED, """- hosts: all
  roles:
    - nginx
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "wrapping: import_role inside a Jinja-templated playbook", NOT_FLAGGED, """---
- hosts: all
  become: yes
  tasks:
    - name: Create the group
      group:
{% verbatim %}
        name: "{{ receptor_group }}"
{% endverbatim %}
        state: present
{% if node_type == "execution" %}
    - import_role:
        name: ansible.receptor.podman
{% endif %}
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "naming: play on localhost", FLAGGED, """- hosts: localhost  # <-
  tasks:
    - openstack.cloud.server:
        name: ci-vm
        state: absent
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "arguments: the first host of a group", FLAGGED, """- hosts: kube_control_plane[0]  # <-
  tasks:
    - command: kubectl get pv
"""),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "wrapping: tests playbook", NOT_FLAGGED, """- hosts: all
  tasks:
    - shell: echo hi
""", "tests/test.yml"),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "wrapping: CI playbook in .forgejo/", NOT_FLAGGED, """- name: Tear down VM
  hosts: localhost
  tasks:
    - openstack.cloud.server:
        name: ci-vm
        state: absent
""", ".forgejo/playbooks/delete-ci-vm.yml"),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "wrapping: playbooks/ folder outside CI", FLAGGED, """- name: Tear down VM
  hosts: localhost  # <-
  tasks:
    - openstack.cloud.server:
        name: ci-vm
        state: absent
""", "deploy/playbooks/delete-vm.yml"),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "wrapping: repository of examples (README says so)", NOT_FLAGGED, """- hosts: webservers
  tasks:
    - get_url: url=http://code.jquery.com/jquery.min.js dest=/var/www/js mode=0444
""", "language_features/get_url.yml", {"README.md": "Ansible Examples\n----------------\n\n"
                                                    "This repository contains examples and best practices for "
                                                    "building Ansible Playbooks.\n"}),
    Form("ANSIBLE_GATHER_FACTS/play-without-facts", "wrapping: README that mentions examples elsewhere", FLAGGED, """- hosts: webservers  # <-
  tasks:
    - get_url: url=http://code.jquery.com/jquery.min.js dest=/var/www/js mode=0444
""", "playbooks/get_url.yml", {"README.md": "# Deploy\n\nPlaybooks that deploy the web tier.\n\n"
                                            "See docs/ for examples of inventory files.\n"}),
]

AXES = {
    "ANSIBLE_GATHER_FACTS/play-without-facts": {"async": "n/a: async:/poll: of tasks do not change fact gathering of the play",
           "py2": "n/a: YAML, no Python version", "js": "n/a: YAML, no JavaScript"},
}
