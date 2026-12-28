"""Forms of ANSIBLE_PLAIN_SECRET (script_standard_checks.py): data only. Form(rule_id, "axis: variant", FLAGGED or
NOT_FLAGGED, file text, path); the line of the finding ends with "# <-"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis kind code path", defaults=("playbooks/site.yml",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"

FORMS = [
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "naming: short module name", FLAGGED, """- hosts: win
  tasks:
    - name: Create the user
      win_user:
        name: ansible
        password: "@ns1bl3"  # <-
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "naming: FQCN module and a *_password key", FLAGGED, """- hosts: db
  tasks:
    - community.mysql.mysql_user:
        name: drupal
        login_password: Drup4lR00t  # <-
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "receiver: tasks file of a role", FLAGGED, """- name: Create the database user
  mysql_user:
    name: drupal
    password: "1234"  # <-
    host: localhost
""", "includes/provisioning/tasks/mysql.yml"),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "arguments: key=value form", FLAGGED, """- hosts: db
  tasks:
    - mysql_user: name=drupal password=Drup4lPw priv=*.*:ALL  # <-
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "iteration: task with loop", FLAGGED, """- hosts: db
  tasks:
    - mysql_user:
        name: "{{ item }}"
        password: S3cretPw  # <-
      loop: [a, b]
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "wrapping: task inside block", FLAGGED, """- hosts: db
  tasks:
    - block:
        - mysql_user:
            name: app
            password: 'Sup3rPw'  # <-
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "strings: single-quoted value", FLAGGED, """- hosts: db
  tasks:
    - postgresql_user:
        name: app
        password: 'pg-Pa55'  # <-
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "arguments: template of a variable", NOT_FLAGGED, """- hosts: db
  tasks:
    - mysql_user:
        name: drupal
        password: "{{ drupal_db_password }}"
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "arguments: key=value with templates", NOT_FLAGGED, """- hosts: lb
  tasks:
    - netscaler: nsc_host={{nsc_host}} user={{nsc_user}} password={{nsc_pass}} action=disable
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "naming: password text of a shell command", NOT_FLAGGED, """- hosts: db
  tasks:
    - shell: mysql --password=Dummy1234 -e 'select 1'
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "strings: crypt hash of the user module", NOT_FLAGGED, """- hosts: all
  tasks:
    - user:
        name: app
        password: '$6$salt$Wb0TjS5zq0Hk1'
"""),
    Form("ANSIBLE_PLAIN_SECRET/task-argument", "binding: credentials of an example host", NOT_FLAGGED, """- hosts: lb
  tasks:
    - netscaler:
        nsc_host: nsc.example.com
        user: admin
        password: nimda
"""),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "binding: play vars", FLAGGED, """- hosts: db
  vars:
    db_password: Pr0dSecret  # <-
  tasks:
    - debug: msg=hi
"""),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "binding: vars file", FLAGGED, """mysql_replication_user:
  name: replica
  password: secret  # <-
""", "lamp-infrastructure/playbooks/db/vars.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "iteration: list of users in a variable", FLAGGED, """- hosts: db
  vars:
    mysql_users:
      - name: app
        host: "%"
        password: secret  # <-
  roles:
    - mysql
"""),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "naming: *_pass key", FLAGGED, """api_pass: Zx81-live  # <-
""", "group_vars/all.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "receiver: set_fact", FLAGGED, """- hosts: all
  tasks:
    - set_fact:
        admin_token: tkn-9f8e7d  # <-
"""),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "strings: double-quoted value", FLAGGED, """smtp_password: "mail-Pa55"  # <-
""", "group_vars/mail.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "wrapping: inventory host_vars", FLAGGED, """ansible_become_password: R00tPw!  # <-
""", "host_vars/db1.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "strings: vault value", NOT_FLAGGED, """db_password: !vault |
  $ANSIBLE_VAULT;1.1;AES256
  6162
""", "group_vars/all.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "strings: type name of a type table", NOT_FLAGGED, """type_map:
  json: 'dict'
  password: 'str'
  string: 'str'
""", "roles/generate/vars/main.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "binding: stand-in in role defaults", NOT_FLAGGED, """app_password: changeme
""", "roles/app/defaults/main.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "binding: test value in developer tools", NOT_FLAGGED, """- hosts: localhost
  vars:
    controller_password: testpass
""", "tools/ansible/init.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "wrapping: local docker-compose dev stack", NOT_FLAGGED, """vault_userpass_password: userpass123
""", "tools/docker-compose/ansible/roles/vault/defaults/main.yml"),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "binding: credentials of an example host", NOT_FLAGGED, """- hosts: lb
  vars:
    nsc_host: nsc.example.com
    nsc_user: admin
    nsc_pass: nimda
"""),
    Form("ANSIBLE_PLAIN_SECRET/variable-value", "wrapping: molecule scenario", NOT_FLAGGED, """db_password: MoleculePw1
""", "molecule/default/group_vars/all.yml"),
]

AXES = {
    "ANSIBLE_PLAIN_SECRET/task-argument": {"binding": "n/a: a task argument is bound in the task itself; vars are the variable-value sub-rule",
           "async": "n/a: async:/poll: of a task do not change its arguments",
           "py2": "n/a: YAML, no Python version", "js": "n/a: YAML, no JavaScript"},
    "ANSIBLE_PLAIN_SECRET/variable-value": {"arguments": "n/a: a variable has no module arguments; key=value is the task-argument sub-rule",
               "async": "n/a: variables are not run", "py2": "n/a: YAML, no Python version",
               "js": "n/a: YAML, no JavaScript"},
}
