"""files/api.py: the rules of shell scripts and Ansible, by forms "flagged / silent"."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_rc_files import RuleCase, findings, rc_files


class ShellRules(RuleCase):
    def test_failure_not_seen(self):
        self.flagged("failure-not-seen", {"a.sh": "#!/bin/sh\nnpm ci\nnpm run build\n"}, ("a.sh", 2))
        self.flagged("failure-not-seen", {"a.sh": "#!/bin/sh\npython manage.py migrate\nexec gunicorn app\n"}, ("a.sh", 2))
        self.flagged("failure-not-seen", {"a.sh": "#!/bin/sh\npg_dump x > y\necho \"backup is done\"\n"}, ("a.sh", 2))
        for text in ("#!/bin/sh\nset -e\nnpm ci\nnpm run build\n", "#!/bin/sh -e\nnpm ci\nnpm run build\n",
                     "#!/bin/bash\nset -o errexit\nnpm ci\nnpm run build\n", "#!/bin/sh\nnpm ci && npm run build\n",
                     "#!/bin/sh\nnpm ci || exit 1\nnpm run build\n", "#!/bin/sh\nnpm ci\nif [ $? -ne 0 ]; then exit 1; fi\nnpm run build\n",
                     "#!/bin/sh\nnpm ci\n", "#!/bin/sh\ndocker pull a\ndocker pull b\n"):
            self.silent("failure-not-seen", {"a.sh": text})
        # a file that is read with source cannot switch on set -e in its reader
        self.silent("failure-not-seen", {"a.sh": "npm ci\nnpm run build\n", "b.sh": "set -e\n. ./a.sh\n"})

    def test_error_exits_with_zero(self):
        self.flagged("error-exits-with-zero", {"a.sh": "if [ -z \"$1\" ]; then\n  echo \"error: no name\"\n  exit\nfi\n"}, ("a.sh", 3))
        self.silent("error-exits-with-zero", {"a.sh": "if [ -z \"$1\" ]; then\n  echo \"error: no name\"\n  exit 1\nfi\n"})
        self.silent("error-exits-with-zero", {"a.sh": "if [ -z \"$1\" ]; then\n  echo \"nothing to do\"\n  exit\nfi\n"})

        for text in ("No upgrade required", "No missing migrations"):
            self.silent("error-exits-with-zero", {"a.sh": f"if x; then\n  echo \"{text}\"\n  exit\nfi\n"})

    def test_failure_seen(self):
        work = "npm ci\nnpm run build\n"
        self.flagged("failure-not-seen", {"a.sh": "#!/bin/bash\n" + work}, ("a.sh", 2))
        for start in ("#!/bin/bash -e", "#!/usr/bin/env -S bash -ex", "set -x -e", "set -u -e -o pipefail", "set -euo pipefail",
                      "set -o errexit", "set -uo errexit", "#!/bin/sh -eu", "trap 'exit 1' ERR"):
            self.silent("failure-not-seen", {"a.sh": f"{start}\n{work}"})
        for start in ("#!/bin/bash", "set -x", "set -o pipefail", "set +e", "#!/usr/bin/env bash"):
            self.flagged("failure-not-seen", {"a.sh": f"{start}\n{work}"}, ("a.sh", 2))
        check = "check() {\n  if [ $? -ne 0 ]; then exit 1; fi\n}\nnpm ci\ncheck\nnpm run build\n"
        self.silent("failure-not-seen", {"a.sh": check})
        self.flagged("failure-not-seen", {"a.sh": "#!/bin/bash\n# set -e\n" + work}, ("a.sh", 3))
        # set -e comes from a library or from the one who starts the script
        self.silent("failure-not-seen", {"a.sh": 'source "$(dirname "$0")/lib/common.sh"\n' + work, "lib/common.sh": "set -euo pipefail\n"})
        self.silent("failure-not-seen", {"a.sh": work, ".github/workflows/a.yml": "on: push\njobs:\n  a:\n    steps:\n      - run: bash -euo pipefail a.sh\n"})
        self.silent("failure-not-seen", {"a.sh": "make clean\nsudo make -C src distclean\nnpm run clean\nmake\n"})
        # the finding names the step that needs the packages, not the second install
        both = "sudo apt install -y a\nsudo apt-get install -y b\n"
        for script, line in ((both, 2), (both + "make\n", 3), ("npm ci\npip install a\n./b.sh\npython manage.py migrate\n", 4)):
            with tempfile.TemporaryDirectory() as folder:
                Path(folder, "a.sh").write_text(script, encoding="utf-8")
                found = rc_files.check(folder, ["a.sh"], "failure-not-seen").findings
            self.assertEqual([(1, True)], [(one.line, f"(line {line})" in one.message) for one in found])
        self.flagged("failure-not-seen", {".devcontainer/a.sh": both}, (".devcontainer/a.sh", 1))
        step = {".github/workflows/a.yml": "on: push\njobs:\n  a:\n    steps:\n      - run: bash a.sh\n"}
        # -e after the name of the script is its own argument
        for command, is_found in (("bash a.sh -e production", True), ("bash -e a.sh", False), ("bash -o errexit a.sh", False), ("bash -xo pipefail a.sh", True)):
            project = {"a.sh": both + "make\n", ".github/workflows/a.yml": step[".github/workflows/a.yml"].replace("bash a.sh", command)}
            self.assertEqual([("failure-not-seen", "a.sh", 1)] if is_found else [], findings(project, "failure-not-seen"), command)
        for upload in ("aws s3 cp a.sql s3://b/", "gsutil -m cp a.sql gs://b/", "rclone copy a.sql b:c"):
            self.flagged("failure-not-seen", {"a.sh": f"pg_dump db > a.sql\n{upload}\n"}, ("a.sh", 1))
        self.silent("failure-not-seen", {"a.sh": "pg_dump db > a.sql\naws s3 ls\n"})
        self.flagged("failure-not-seen", {"a.sh": "mvn clean install\ndocker push a\n"}, ("a.sh", 1))
        # all the work is in main
        body = "main() {\n  npm ci\n  npm run build\n}\n"
        self.flagged("failure-not-seen", {"a.sh": body + 'main "$@"\n'}, ("a.sh", 2))
        self.silent("failure-not-seen", {"a.sh": body + 'main "$@" || exit 1\n'})
        # the script itself asks about the result
        later = "#!/bin/bash\npython manage.py migrate\nif ! python manage.py {}; then\n  exit 1\nfi\npython manage.py collectstatic\n"
        self.silent("failure-not-seen", {"a.sh": later.format("migrate --check")})
        self.flagged("failure-not-seen", {"a.sh": later.format("check")}, ("a.sh", 2))
        # one of the branches starts the server
        branch = "python manage.py {}\nif [ \"$DEBUG\" = 1 ]; then\n  python manage.py runserver\nelse\n  exec gunicorn app\nfi\n"
        for command in ("collectstatic --noinput", "createcachetable"):
            self.flagged("failure-not-seen", {"a.sh": branch.format(command)}, ("a.sh", 1))
        self.silent("failure-not-seen", {"a.sh": branch.format("collectstatic || exit 1")})
        self.silent("failure-not-seen", {"a.sh": "python manage.py migrate\nusage() {\n  gunicorn --help\n}\n"})
        # a fallback of the next install is not a check of this one; an own function reports success too
        self.flagged("failure-not-seen", {"a.sh": "sudo apt install -y gcc\nsudo apt install -y unrar || true\nsudo apt install -y git\n"}, ("a.sh", 1))
        info = 'info() { echo "$*"; }\npg_dump db > a.sql\ninfo "backup completed to a.sql"\n'
        self.flagged("failure-not-seen", {"a.sh": info}, ("a.sh", 2))

    def test_poll_without_pause(self):
        self.silent("poll-without-pause", {"a.sh": "until kubectl wait --timeout=30s pod/a; do\n  echo waiting\ndone\n"})
        self.flagged("poll-without-pause", {"a.sh": "until curl -f http://a/; do\n  echo waiting\ndone\n"}, ("a.sh", 1))
        self.silent("poll-without-pause", {"a.sh": "until curl -f http://a/; do\n  sleep 1\ndone\n"})

    def test_counter_stops_script(self):
        self.flagged("counter-stops-script", {"a.sh": "set -e\nn=0\n((n++))\n"}, ("a.sh", 3))
        self.silent("counter-stops-script", {"a.sh": "trap 'echo x' ERR\nn=0\n((n++))\n"})   # without set -e the script goes on
        self.silent("counter-stops-script", {"a.sh": "set -e\nn=0\nn=$(wc -l < f)\n((n++))\n"})
        self.silent("counter-stops-script", {"a.sh": "set -e\nn=0\n((n++)) || true\n"})
        self.silent("counter-stops-script", {"a.sh": "n=0\n((n++))\n"})

    def test_empty_test_never_runs(self):
        text = "set -e\nx=$(grep a b{})\nif [ -z \"$x\" ]; then\n  echo none\nfi\n"
        self.flagged("empty-test-never-runs", {"a.sh": text.format("")}, ("a.sh", 3))
        self.silent("empty-test-never-runs", {"a.sh": text.format(" || true")})
        self.silent("empty-test-never-runs", {"a.sh": text.format(" | head -1")})   # without pipefail only head matters

    def test_script_file_missing(self):
        text = "DIR=\"$(cd \"$(dirname \"$0\")\" && pwd)\"\nsource \"$DIR/lib.sh\"\n"
        self.flagged("script-file-missing", {"ci/a.sh": text}, ("ci/a.sh", 2))
        self.silent("script-file-missing", {"ci/a.sh": text, "ci/lib.sh": ""})


class AnsibleRules(RuleCase):
    def setUp(self):
        super().setUp()
        switched_on = mock.patch.dict(os.environ, RACCODE_OPS="on")
        switched_on.start()
        self.addCleanup(switched_on.stop)

    def test_handler_unknown(self):
        files = {"roles/web/handlers/main.yml": "- name: Restart nginx\n  service: name=nginx\n"}
        task = "- name: a\n  template:\n    src: a.j2\n    dest: /a\n  notify: {}\n"
        self.flagged("handler-unknown", {**files, "roles/web/templates/a.j2": "", "roles/web/tasks/main.yml": task.format("restart nginx")},
                     ("roles/web/tasks/main.yml", 5))
        self.silent("handler-unknown", {**files, "roles/web/templates/a.j2": "", "roles/web/tasks/main.yml": task.format("Restart nginx")})

    def test_source_missing(self):
        task = "- name: a\n  ansible.builtin.template:\n    src: {}\n    dest: /a\n"
        self.flagged("source-missing", {"roles/web/tasks/main.yml": task.format("b.j2"), "roles/web/templates/a.j2": ""},
                     ("roles/web/tasks/main.yml", 3))
        self.silent("source-missing", {"roles/web/tasks/main.yml": task.format("a.j2"), "roles/web/templates/a.j2": ""})
        self.silent("source-missing", {"roles/web/tasks/main.yml": task.format("'{{ name }}.j2'"), "roles/web/templates/a.j2": ""})

    def test_variable_undefined(self):
        def role(task, **files):
            return {"roles/web/tasks/main.yml": task, "roles/web/defaults/main.yml": "web_port: 80\n",
                    **{path.replace("__", "/").replace("_yml", ".yml").replace("_md", ".md"): text for path, text in files.items()}}
        read = "- name: a\n  command: 'run {{ web_prot }}'\n"
        self.flagged("variable-undefined", role(read), ("roles/web/tasks/main.yml", 2))
        self.silent("variable-undefined", role(read.replace("prot", "port")))
        self.silent("variable-undefined", role(read.replace("web_prot", "web_prot | default(1)")))
        self.silent("variable-undefined", role("- name: a\n  command: run\n#  when: web_prot\n"))   # a YAML comment
        self.silent("variable-undefined", role(read, inventory__group_vars__all__vault_yml="$ANSIBLE_VAULT;1.1;AES256\n3132\n"))   # anything can be there
        self.silent("variable-undefined", role("- getent: {database: group}\n- command: \"{{ getent_group }}\"\n"))
        self.silent("variable-undefined", role("- include_vars:\n    file: a.yml\n    name: web_prot\n" + read))
        self.silent("variable-undefined", role(read, group_vars__all_yml="web_prot: 1\n"))
        self.silent("variable-undefined", role(read, README_md="Set `web_prot` on the command line.\n"))
        self.silent("variable-undefined", role(read + "- set_fact:\n    \"{{ item }}_prot\": 1\n"))   # the name is computed
        self.silent("variable-undefined", role(read + "- assert:\n    that: x\n    fail_msg: Set web_prot first.\n"))
        self.flagged("variable-undefined", role(read + "- set_fact:\n    \"{{ item }}_other\": 1\n"), ("roles/web/tasks/main.yml", 2))
        for guard in ("- command: run\n  when: web_prot is defined\n", "- assert:\n    that: web_prot is defined\n"):
            self.silent("variable-undefined", role("- command: x\n", roles__web__tasks__b_yml=guard,
                                                   roles__web__templates__a_j2="{{ web_prot }}\n"))
        self.silent("variable-undefined", {**role("- command: x\n"), "roles/web/templates/a.j2": "{% raw %}{{ web_prot }}{% endraw %}\n"})
        cloud = {"inventory/aws_ec2.yml": "plugin: amazon.aws.aws_ec2\n"}   # the cloud gives the variables of the host
        self.silent("variable-undefined", {**role(read.replace("web_prot", "private_ip")), **cloud})
        self.flagged("variable-undefined", {**role(read), **cloud}, ("roles/web/tasks/main.yml", 2))
        template = {"roles/web/templates/a.j2": "{% macro one(web_name) %}{{ web_name }}{% endmacro %}{% block web_body %}{% endblock %}"
                                                "{# {{ web_old }} #}{% set web_x = 1 %}{{ web_x }}"}
        self.silent("variable-undefined", {**role("- command: run\n"), **template})

    def test_ansible_looks_next_to_the_playbook(self):
        files = {"site.yml": "- hosts: all\n  roles: [web]\n", "roles/web/tasks/main.yml": "- copy:\n    src: app.conf\n    dest: /a\n"}
        self.flagged("source-missing", files, ("roles/web/tasks/main.yml", 2))
        self.silent("source-missing", {**files, "files/app.conf": ""})

    def test_handlers_from_other_places(self):
        play = "- hosts: all\n{}  tasks:\n    - command: x\n      notify: restart web\n  handlers:\n    {}\n"
        own = "- name: reload web\n      command: y"
        self.flagged("handler-unknown", {"site.yml": play.format("", own)}, ("site.yml", 4))
        self.silent("handler-unknown", {"site.yml": play.format("", "- import_tasks: more.yml\n    " + own),
                                        "more.yml": "- name: restart web\n  command: y\n"})
        self.silent("handler-unknown", {"site.yml": play.format("  roles: [outside.role]\n", own)})
        role = {"roles/web/tasks/main.yml": "- command: x\n", "roles/web/meta/main.yml": "dependencies:\n  - role: outside\n"}
        self.silent("handler-unknown", {"site.yml": play.format("  roles: [web]\n", own), **role})
        # an outer role in another playbook and the list of collections do not help this handler
        self.flagged("handler-unknown", {"site.yml": play.format("", own), **role, "other.yml": "- hosts: b\n  roles: [outside.role]\n",
                                         "requirements.yml": "collections:\n  - name: community.general\n"}, ("site.yml", 4))
        # the role is reached through a dependency of another role or through a name from a variable
        deep = {"roles/b/tasks/main.yml": "- command: x\n  notify: restart web\n", "roles/b/handlers/main.yml": "- name: reload web\n  command: y\n",
                "roles/a/tasks/main.yml": "- command: x\n", "roles/a/meta/main.yml": "dependencies:\n  - role: b\n"}
        plays = "- hosts: all\n  roles:\n    - {}\n    - a\n"
        self.silent("handler-unknown", {**deep, "site.yml": plays.format("outside.nginx")})
        self.flagged("handler-unknown", {**deep, "site.yml": plays.format("a")}, ("roles/b/tasks/main.yml", 2))
        tasks = {"tasks/common.yml": "- import_role:\n    name: outside.nginx\n"}
        play = "- hosts: all\n  pre_tasks:\n    - {}\n  roles:\n    - b\n"
        self.silent("handler-unknown", {**deep, **tasks, "site.yml": play.format("import_tasks: tasks/common.yml")})
        self.flagged("handler-unknown", {**deep, **tasks, "site.yml": play.format("command: x")}, ("roles/b/tasks/main.yml", 2))
        loop = "- hosts: all\n  roles:\n    - outside.nginx\n  tasks:\n    - include_role:\n        name: \"{{ item }}\"\n      loop: [b]\n"
        self.silent("handler-unknown", {**deep, "site.yml": loop})
        # handlers of a role: in the role itself and in its tasks/
        task = "- command: x\n  notify: restart web\n"
        web = {"roles/web/tasks/main.yml": task, "roles/web/handlers/main.yml": "- name: reload web\n  include_tasks: more.yml\n",
               "roles/web/tasks/more.yml": "- name: stop web\n  command: y\n"}
        self.flagged("handler-unknown", web, ("roles/web/tasks/main.yml", 2))
        self.silent("handler-unknown", {**web, "site.yml": "- hosts: a\n  roles: [web, outside.role]\n"})


if __name__ == "__main__":
    unittest.main()
