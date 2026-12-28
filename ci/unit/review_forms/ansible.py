"""Forms of ANSIBLE sub-rules: data for ci/unit/test_review_checks__forms.py. A role against the files of the repository."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis_variant expected code files", defaults=({},))   # files: the base commit
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
TEMPLATE = "- name: a\n  ansible.builtin.template:\n    src: {}\n    dest: /a\n"
NOTIFY = "- name: a\n  command: x\n  notify: {}\n"
HANDLERS = {"roles/web/handlers/main.yml": "- name: Restart nginx\n  service: name=nginx\n"}
ROLE = {"site.yml": "- hosts: all\n  roles: [web]\n", "roles/web/defaults/main.yml": "web_port: 80\n"}

FORMS = [
    Form("ANSIBLE/source-missing", "naming: the template has another name", FLAGGED,
         {"roles/web/tasks/main.yml": TEMPLATE.format("b.j2  # <-")}, {"roles/web/templates/a.j2": "x\n"}),
    Form("ANSIBLE/source-missing", "naming: it is there", NOT_FLAGGED,
         {"roles/web/tasks/main.yml": TEMPLATE.format("a.j2")}, {"roles/web/templates/a.j2": "x\n"}),
    Form("ANSIBLE/source-missing", "strings: a name with a variable", NOT_FLAGGED,
         {"roles/web/tasks/main.yml": TEMPLATE.format("'{{ web_kind }}.j2'")}, {"roles/web/templates/a.j2": "x\n"}),
    Form("ANSIBLE/source-missing", "binding: a task on the machine of the playbook makes it", NOT_FLAGGED,
         {"roles/web/tasks/main.yml": "- name: a\n  get_url:\n    url: https://example.org/b.j2\n    dest: files/b.j2\n  delegate_to: localhost\n" + TEMPLATE.format("b.j2")}),
    Form("ANSIBLE/source-missing", "binding: a task writes that name on the host", FLAGGED,
         {"roles/web/tasks/main.yml": "- name: a\n  get_url:\n    url: https://example.org/b.j2\n    dest: /tmp/b.j2\n" + TEMPLATE.format("b.j2  # <-")}),
    Form("ANSIBLE/handler-unknown", "naming: the case of a letter differs", FLAGGED,
         {"roles/web/tasks/main.yml": NOTIFY.format("restart nginx  # <-")}, HANDLERS),
    Form("ANSIBLE/handler-unknown", "naming: the name of the handler", NOT_FLAGGED,
         {"roles/web/tasks/main.yml": NOTIFY.format("Restart nginx")}, HANDLERS),
    Form("ANSIBLE/variable-undefined", "naming: nothing sets the variable", FLAGGED,
         {"roles/web/tasks/main.yml": "- name: a\n  command: 'run {{ web_prot }}'  # <-\n"}, ROLE),
    Form("ANSIBLE/variable-undefined", "naming: a default of the role, default()", NOT_FLAGGED,
         {"roles/web/tasks/main.yml": "- name: a\n  command: 'run {{ web_port }} {{ web_prot | default(1) }}'\n"}, ROLE),

    Form("ANSIBLE/source-missing", "binding: a task on this machine only looks at the file", FLAGGED,
         {"roles/web/tasks/main.yml": TEMPLATE.format("a.j2  # <-"),
          "roles/web/tasks/check.yml": "- ansible.builtin.stat:\n    path: \"{{ role_path }}/templates/a.j2\"\n- delegate_to: localhost\n  command: j2lint check templates/a.j2\n"},
         {"roles/web/templates/b.j2": ""}),
]

# the axes are ways to write one thing in a program; the files here are configuration and shell commands
NO_PROGRAM = {
    "naming": "n/a: the rule compares values, not names", "receiver": "n/a: no objects and methods",
    "arguments": "n/a: the rule reads no options", "iteration": "n/a: nothing is repeated",
    "binding": "n/a: one place gives the value", "strings": "n/a: a value is written in one way only",
    "wrapping": "n/a: no functions around it", "async": "n/a: no async", "py2": "n/a: not Python", "js": "n/a: not JavaScript",
}
AXES = {
    "ANSIBLE/source-missing": NO_PROGRAM,
    "ANSIBLE/handler-unknown": NO_PROGRAM,
    "ANSIBLE/variable-undefined": NO_PROGRAM,
}
