"""Forms of ANSIBLE_SECRET_NO_LOG (script_standard_checks.py): data only. Form(rule_id, "axis: variant", FLAGGED or
NOT_FLAGGED, file text, path); the line of the finding ends with "# <-"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis kind code path", defaults=("playbooks/site.yml",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "naming: short module name", FLAGGED, """- hosts: all
  tasks:
    - debug:
        msg: "{{ x }}"
        api_token: "{{ vault_api_token }}"  # <-
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "naming: FQCN module", FLAGGED, """- hosts: all
  tasks:
    - ansible.builtin.template:
        src: app.conf.j2
        dest: /etc/app.conf
        secret: "{{ app_secret }}"  # <-
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "iteration: task with loop", FLAGGED, """- hosts: all
  tasks:
    - ansible.builtin.copy:
        content: "{{ item }}"
        dest: /etc/app/key
        private_key: "{{ item }}"  # <-
      loop: "{{ keys }}"
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "wrapping: task inside block without no_log", FLAGGED, """- hosts: all
  tasks:
    - block:
        - ansible.builtin.debug:
            password: "{{ db_password }}"  # <-
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "receiver: environment variable of the task", NOT_FLAGGED, """- hosts: all
  tasks:
    - ansible.builtin.shell: ./deploy.sh
      environment:
        API_TOKEN: "{{ api_token }}"
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "arguments: url_password of uri (masked by the module)", NOT_FLAGGED, """- hosts: all
  tasks:
    - ansible.builtin.uri:
        url: https://api.internal
        url_password: "{{ api_password }}"
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "wrapping: no_log on the block", NOT_FLAGGED, """- hosts: all
  tasks:
    - block:
        - ansible.builtin.debug:
            password: "{{ db_password }}"
      no_log: true
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "strings: no_log as a template", NOT_FLAGGED, """- hosts: all
  tasks:
    - ansible.builtin.debug:
        password: "{{ db_password }}"
      no_log: '{{ debops__no_log | d(True) }}'
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "strings: type name of a type table", NOT_FLAGGED, """- name: Map the types
  ansible.builtin.template:
    src: module.py.j2
    dest: out.py
  vars:
    type_map:
      json: 'dict'
      password: 'str'
""", "roles/generate/tasks/main.yml"),
    Form("ANSIBLE_SECRET_NO_LOG/secret-argument", "strings: a flag, not a value", NOT_FLAGGED, """- hosts: all
  tasks:
    - ansible.builtin.debug:
        secret: true
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "naming: short set_fact", FLAGGED, """- hosts: all
  tasks:
    - set_fact:
        person_password: '{{ lookup("password", "/dev/null length=42") }}'  # <-
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "naming: FQCN set_fact", FLAGGED, """- name: Load the token
  ansible.builtin.set_fact:
    service_account_token: '{{ secret_info.resources[0].data.token | b64decode }}'  # <-
""", "roles/k8s/tasks/main.yml"),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "binding: value of a registered result", FLAGGED, """- hosts: all
  tasks:
    - command: cat /etc/app/pw
      register: pw
    - ansible.builtin.set_fact:
        app_password: "{{ pw.stdout }}"  # <-
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "iteration: list of users inside the fact", FLAGGED, """- hosts: db
  pre_tasks:
    - set_fact:
        mysql_users:
          - name: app
            password: secret  # <-
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "strings: multi-line template", FLAGGED, """- hosts: all
  tasks:
    - ansible.builtin.set_fact:
        person_password: '{{ given.user_input  # <-
                             if given.user_input | d()
                             else lookup("password", "/dev/null") }}'
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "binding: fact that holds a folder path", NOT_FLAGGED, """- name: Define the variables of the roles
  ansible.builtin.set_fact:
    secret: '{{ secret }}'

- name: Create the secret directories
  ansible.builtin.file:
    path: '{{ secret + "/" + item }}'
    state: directory
  loop: [a, b]
""", "roles/secret/tasks/main.yml"),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "strings: random per-run nonce", NOT_FLAGGED, """- name: Generate the session token
  ansible.builtin.set_fact:
    pki_fact_session_token: '{{ 9999999999 | random | string | hash("sha256") }}'
""", "roles/pki/tasks/main.yml"),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "strings: a password hash", NOT_FLAGGED, """- hosts: all
  tasks:
    - ansible.builtin.set_fact:
        root_password: "{{ plain | password_hash('sha512') }}"
"""),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "wrapping: CI test role", NOT_FLAGGED, """- name: Read the test password
  set_fact:
    test_proxysql_password: "{{ passwords.proxysql }}"
""", "roles/kolla-ansible-test-proxysql/tasks/main.yml"),
    Form("ANSIBLE_SECRET_NO_LOG/secret-fact", "wrapping: local minikube dev stack", NOT_FLAGGED, """- name: Load the bearer token
  ansible.builtin.set_fact:
    service_account_token: '{{ sa["data"]["token"] | b64decode }}'
""", "tools/docker-compose-minikube/minikube/tasks/main.yml"),
]

AXES = {
    "ANSIBLE_SECRET_NO_LOG/secret-argument": {"binding": "n/a: the argument is the binding; set_fact is the secret-fact sub-rule",
               "async": "n/a: async:/poll: of a task do not change its arguments or the log",
               "py2": "n/a: YAML, no Python version", "js": "n/a: YAML, no JavaScript"},
    "ANSIBLE_SECRET_NO_LOG/secret-fact": {"receiver": "n/a: set_fact has no other receiver (a vars: key is not logged)",
           "arguments": "n/a: set_fact key=value form is parsed as one line of text, a value per key only",
           "async": "n/a: set_fact runs on the controller, async is ignored",
           "py2": "n/a: YAML, no Python version", "js": "n/a: YAML, no JavaScript"},
}
