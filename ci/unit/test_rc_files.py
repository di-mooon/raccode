"""files/api.py: reading infrastructure files and the rules of Docker and compose, by forms "flagged / silent"."""
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from load_modules import load

rc_files = load("src/raccode/files/api.py")


def findings(files, only=""):
    """[(sub_rule, path, line)] of a project from a dict {path: text}."""
    with tempfile.TemporaryDirectory() as folder:
        for path, text in files.items():
            target = Path(folder, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8", newline="\n")
        subprocess.run(["git", "init", "-q", folder], check=True)   # the rules search names with git grep
        result = rc_files.check(folder, sorted(files), only)
        assert not result.failed, result.failed
        return [(one.sub_rule, one.path, one.line) for one in result.findings]


class RuleCase(unittest.TestCase):
    """flagged: files and the expected places; silent: files on which the rule is silent."""

    def flagged(self, rule, files, *places):
        self.assertEqual([(rule, path, line) for path, line in places], findings(files, rule))

    def silent(self, rule, files):
        self.assertEqual([], findings(files, rule))


class DockerRules(RuleCase):
    def test_copy_missing(self):
        self.flagged("copy-missing", {"Dockerfile": "FROM python:3.13\nCOPY requirements.txt /\n", "a.py": ""}, ("Dockerfile", 2))
        self.silent("copy-missing", {"Dockerfile": "FROM python:3.13\nCOPY requirements.txt /\n", "requirements.txt": ""})
        # the build gives the value of ARG
        self.silent("copy-missing", {"Dockerfile": "FROM a\nARG SERVICE=none\nCOPY ${SERVICE}/ /app/\n", "api/a.py": ""})
        # compose names the build folder: a file beside it does not help; without compose the folder is unknown
        away = {"backend/Dockerfile": "FROM a\nCOPY requirements.txt .\n", "backend/app.py": "", "requirements.txt": "a"}
        for build in ("./backend", "{context: backend}"):
            self.flagged("copy-missing", {**away, "compose.yml": f"services:\n  web:\n    build: {build}\n"}, ("backend/Dockerfile", 2))
        self.silent("copy-missing", {**away, "compose.yml": "services:\n  web:\n    build: {context: ., dockerfile: backend/Dockerfile}\n"})
        self.silent("copy-missing", away)
        # from another stage, by a pattern, a dump that people put there by hand
        self.silent("copy-missing", {"Dockerfile": "FROM a AS one\nFROM b\nCOPY --from=one /x.py /\nCOPY *.toml /\nCOPY data.dump /\n"})

    def test_copy_ignored(self):
        files = {"Dockerfile": "FROM a\nCOPY docs /docs\n", "docs/a.md": "x", ".dockerignore": "docs\n"}
        self.flagged("copy-ignored", files, ("Dockerfile", 2))
        self.silent("copy-ignored", {**files, ".dockerignore": "docs\n!docs/a.md\n"})
        self.silent("copy-ignored", {**files, ".dockerignore": "docs/*\n"})   # the folder itself stays, the build goes on
        # the folder is made before the image is built, but it does not get into the context anyway
        made = {"Dockerfile": "FROM a\nCOPY dist /d\n", ".gitignore": "dist/\n", "a.py": ""}
        self.flagged("copy-ignored", {**made, ".dockerignore": "dist\n"}, ("Dockerfile", 2))
        for text in ("node_modules\n", "*\n!dist\n", "dist\n!dist/app.js\n", "*\n!*\n"):
            self.silent("copy-ignored", {**made, ".dockerignore": text})

    def test_argument_not_declared(self):
        self.flagged("argument-not-declared", {"Dockerfile": "ARG V=1\nFROM a:$V\nRUN echo $V\n"}, ("Dockerfile", 3))
        self.silent("argument-not-declared", {"Dockerfile": "ARG V=1\nFROM a:$V\nARG V\nRUN echo $V\n"})
        # a stage based on another stage inherits its ARG
        self.silent("argument-not-declared", {"Dockerfile": "FROM a AS one\nARG V=1\nFROM one\nRUN echo $V\n"})
        self.flagged("argument-not-declared", {"Dockerfile": "FROM a AS one\nARG V=1\nFROM b\nRUN echo $V\n"}, ("Dockerfile", 4))

    def test_link_to_another_file(self):
        """Dockerfile is a link to docker/Dockerfile: one place, so one finding."""
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "docker").mkdir()
            Path(folder, "docker/Dockerfile").write_text("ARG V=1\nFROM a:$V\nRUN echo $V\n", encoding="utf-8")
            try:
                Path(folder, "Dockerfile").symlink_to("docker/Dockerfile")
            except OSError:
                self.skipTest("no right to make links")   # Windows without the developer mode
            subprocess.run(["git", "init", "-q", folder], check=True)
            found = rc_files.check(folder, ["Dockerfile", "docker/Dockerfile"], "argument-not-declared").findings
        self.assertEqual([("docker/Dockerfile", 3)], [(one.path, one.line) for one in found])

    def test_variable_of_other_run(self):
        self.flagged("variable-of-other-run", {"Dockerfile": "FROM a\nRUN V=1\nRUN echo $V\n"}, ("Dockerfile", 3))
        self.silent("variable-of-other-run", {"Dockerfile": "FROM a\nRUN V=1; echo $V\nENV W=2\nRUN echo $W\n"})
        for name in ("PATH", "HOME", "JAVA_HOME", "GOPATH"):   # the image gives the value
            self.silent("variable-of-other-run", {"Dockerfile": f"FROM a\nRUN {name}=/a true\nRUN export {name}=/a\nRUN echo ${name}\n"})

    def test_heredoc_status(self):
        self.flagged("heredoc-status", {"Dockerfile": "FROM a\nRUN <<EOF\napt-get update\napt-get install -y x\nEOF\n"},
                     ("Dockerfile", 3))
        self.silent("heredoc-status", {"Dockerfile": "FROM a\nRUN <<EOF\nset -e\napt-get update\napt-get install -y x\nEOF\n"})
        # SHELL of the base stage applies here too
        self.silent("heredoc-status", {"Dockerfile": 'FROM a AS base\nSHELL ["/bin/bash", "-e", "-c"]\nFROM base\nRUN <<EOF\n'
                                                     "apt-get update\napt-get install -y x\nEOF\n"})

    def test_exec_form_string(self):
        self.flagged("exec-form-string", {"Dockerfile": 'FROM python:3.13\nCMD ["python app.py"]\n'}, ("Dockerfile", 2))
        self.flagged("exec-form-string", {"Dockerfile": 'FROM a\nENTRYPOINT ["sh -c"]\n'}, ("Dockerfile", 2))
        self.silent("exec-form-string", {"Dockerfile": 'FROM a\nENTRYPOINT ["sh", "-c"]\nCMD ["python app.py"]\n'})
        self.silent("exec-form-string", {"Dockerfile": 'FROM a\nCMD ["python", "app.py"]\n'})

    def test_argument_overridden(self):
        self.flagged("argument-overridden", {"Dockerfile": "FROM a\nARG V\nENV V=dev\nRUN echo $V\n"}, ("Dockerfile", 3))
        self.silent("argument-overridden", {"Dockerfile": "FROM a\nARG V\nENV V=$V\nRUN echo $V\n"})
        # a program reads the variable, its name is not in the file; or a stage built on this one
        for rest in ("RUN pip install -r /r.txt\n", "FROM base AS app\nRUN echo $PIP_INDEX_URL\n"):
            self.flagged("argument-overridden", {"Dockerfile": f"FROM a AS base\nARG PIP_INDEX_URL\nENV PIP_INDEX_URL=x\n{rest}"}, ("Dockerfile", 3))
        # replacements in one ENV line take the value before the line: the argument is used here
        self.silent("argument-overridden", {"Dockerfile": "FROM a\nARG V\nENV V=main URL=http://a/$V\nRUN echo $URL\n"})
        self.silent("argument-overridden", {"Dockerfile": "FROM a\nARG APP_UID\nCOPY --chown=${APP_UID} . /a\nENV APP_UID=1000\n"})
        # a program in RUN reads ARG from the environment
        self.silent("argument-overridden", {"Dockerfile": "FROM node:24\nARG NODE_ENV\nRUN npm ci\nENV NODE_ENV=production\n"})

    def test_install_after_source(self):
        after = {"Dockerfile": "FROM python:3\nCOPY . /app\nRUN pip install -r requirements.txt\n", "requirements.txt": "a", "app.py": ""}
        self.flagged("install-after-source", after, ("Dockerfile", 3))
        # the dependency is the project itself; the context has nothing but the list of dependencies
        for text in ("-e .", "./libs/common", "a\n--editable ./libs/b", "-e file:libs/b"):
            self.silent("install-after-source", {**after, "requirements.txt": text})
        self.silent("install-after-source", {**after, ".dockerignore": "*\n!requirements.txt\n"})
        self.silent("install-after-source", {name: text for name, text in after.items() if name != "app.py"})
        for folder, is_found in ((".github/scan", False), (".devcontainer", True)):
            hidden = {f"{folder}/Dockerfile": after["Dockerfile"], "requirements.txt": "a", "app.py": ""}
            self.assertEqual([("install-after-source", f"{folder}/Dockerfile", 3)] if is_found else [], findings(hidden, "install-after-source"))
        main = {".docker/Dockerfile": after["Dockerfile"], "requirements.txt": "a", "app.py": "", "compose.yml":
                "services:\n  w:\n    build: {context: ., dockerfile: .docker/Dockerfile}\n"}
        self.flagged("install-after-source", main, (".docker/Dockerfile", 3))   # the image of the project itself
        away = {"docker/dev/Dockerfile": after["Dockerfile"], "requirements.txt": "a", "app.py": ""}   # the folder of the build is not known
        self.flagged("install-after-source", away, ("docker/dev/Dockerfile", 3))
        nested = {**after, "requirements.txt": "-r base.txt\n", "base.txt": "a\n-e .\n"}
        self.silent("install-after-source", nested)
        self.flagged("install-after-source", {**nested, "base.txt": "a\n"}, ("Dockerfile", 3))
        ui = {"Dockerfile": "FROM node:24\nCOPY . .\nRUN npm ci\n", "app.js": "", "package.json": '{"dependencies": {"ui": "file:./ui"}}'}
        self.silent("node-install-after-source", ui)
        # ways to write the file of dependencies
        for form in ("-rrequirements.txt", "--requirement=requirements.txt", "--no-cache-dir --requirement requirements.txt"):
            text = after["Dockerfile"].replace("-r requirements.txt", form)
            self.flagged("install-after-source", {**after, "Dockerfile": text}, ("Dockerfile", 3))
        # the project itself is not installed: the install needs no sources
        for command, manifest, is_found in (
                ("poetry install", "[tool.poetry]\npackage-mode = false\n", True), ("poetry install", "[tool.poetry]\nname = 'a'\n", False),
                ("uv sync --frozen", "[project]\nname = 'a'\n", True), ("uv sync", "[project]\nname = 'a'\n[tool.uv]\npackage = true\n", False),
                ("uv sync", "[project]\nname = 'a'\n[build-system]\nrequires = ['b']\n", False),
                ("uv sync", "[project]\nname = 'a'\n[tool.uv]\npackage = false\n[build-system]\nrequires = ['b']\n", True),
                ("uv sync", "[project]\nname = 'a'\n[tool.uv.sources]\nb = {path = 'libs/b'}\n", False)):
            project = {"Dockerfile": f"FROM python:3\nCOPY . .\nRUN {command}\n", "pyproject.toml": manifest, "app.py": ""}
            self.assertEqual([("install-after-source", "Dockerfile", 3)] if is_found else [], findings(project, "install-after-source"), manifest)
        # another package has such a dependency; an archive is copied as one file before the sources
        self.flagged("node-install-after-source", {**{f"tools/a/{name}": text for name, text in ui.items()}, "tools/a/package.json": "{}",
                                              "package.json": ui["package.json"]}, ("tools/a/Dockerfile", 3))
        self.flagged("node-install-after-source", {**ui, "package.json": '{"dependencies": {"ui": "file:vendor/ui.tgz"}}'}, ("Dockerfile", 3))
        part = {"package.json": '{"workspaces": ["apps/*"]}', "apps/web/package.json": ui["package.json"]}
        self.silent("node-install-after-source", {**ui, **part})
        self.silent("install-after-source", {
            "Dockerfile": "FROM python:3\nCOPY requirements.txt .\nRUN pip install -r requirements.txt\nCOPY . /app\n",
            "requirements.txt": "a"})
        for run in ("yarn --version", "pnpm install --offline", "--mount=type=cache,target=/root/.npm npm ci"):
            self.silent("node-install-after-source", {"Dockerfile": f"FROM node:24\nCOPY . .\nRUN {run}\n", "package.json": "{}"})
        for run, rule in (("npm ci --prefer-offline", "node-install-after-source"), ("yarn --frozen-lockfile", "node-install-after-source"),
                          ("pip install -v -r requirements.txt", "install-after-source")):
            self.flagged(rule, {"Dockerfile": f"FROM node:24\nCOPY . .\nRUN {run}\n", "package.json": "{}",
                                                  "requirements.txt": "a", "app.py": ""}, ("Dockerfile", 3))
        self.silent("node-install-after-source", {"Dockerfile": "FROM node:24 AS deps\nFROM node:24\nCOPY --from=deps /a/node_modules ./node_modules\n"
                                                           "COPY . .\nRUN pnpm install\n", "package.json": "{}"})

    def test_server_without_exec(self):
        inline = 'FROM {}\nCMD ["{}", "-c", "python manage.py migrate && gunicorn app"]\n'
        self.flagged("server-without-exec", {"Dockerfile": inline.format("python:3", "sh")}, ("Dockerfile", 2))
        # bash -c replaces itself with the last command, in fedora sh is the same program
        for base, shell in (("python:3", "bash"), ("fedora:43", "sh")):
            self.silent("server-without-exec", {"Dockerfile": inline.format(base, shell)})
        self.silent("server-without-exec", {"Dockerfile": inline.format("python:3", "sh"), "compose.yml":
                                            "services:\n  web:\n    init: true\n    build: .\n"})
        node = "FROM node:24\nCOPY start.sh /start.sh\nENTRYPOINT [\"/start.sh\"]\n"
        for script, is_found in (("node scripts/report.js", False), ("node dist/migrate.js", False), ("node -e 1", False), ("node build/server/main.js", True),
                                 ("node server.js --port 3000", True), ('node -r dotenv/config server.js "$@"', True), ("node .", True),
                                 ("node dist/apps/gateway/bootstrap.js", True)):
            files = {"Dockerfile": node, "start.sh": f"#!/bin/sh\nnpx prisma migrate deploy\n{script}\n"}
            self.assertEqual([("server-without-exec", "start.sh", 3)] if is_found else [], findings(files, "server-without-exec"), script)
        # a container of a GitHub action does one job and ends
        for command in ("node dist/index.js", "python main.py"):
            self.silent("server-without-exec", {"Dockerfile": node, "start.sh": f"#!/bin/sh\necho 1\n{command}\n",
                                                "action.yml": "runs:\n  using: docker\n  image: Dockerfile\n"})
        python = {"Dockerfile": "FROM python:3\nCOPY start.sh .\nCMD ./start.sh\n", "start.sh": "#!/bin/sh\npython -u src/main.py\n"}
        self.flagged("server-without-exec", python, ("start.sh", 2))
        for job in ("src/import_users.py", "jobs/main.py"):
            self.silent("server-without-exec", {**python, "start.sh": f"#!/bin/sh\npython {job}\n"})
        self.silent("server-without-exec", {**python, "Dockerfile": python["Dockerfile"].replace("./start.sh", "./start.sh && sleep 1")})
        sample = {"sample.override.yml": "services:\n  web:\n    init: true\n    build: .\n"}   # the image is not started this way everywhere
        self.flagged("server-without-exec", {"Dockerfile": inline.format("python:3", "sh"), **sample}, ("Dockerfile", 2))
        tini = 'FROM a\nCOPY start.sh /start.sh\nENTRYPOINT ["tini", "--", "/start.sh"]\n'
        self.silent("server-without-exec", {"Dockerfile": tini, "start.sh": "#!/bin/sh\ngunicorn app:app\n"})
        dockerfile = 'FROM a\nCOPY start.sh /start.sh\nENTRYPOINT ["/start.sh"]\n'
        self.flagged("server-without-exec", {"Dockerfile": dockerfile, "start.sh": "#!/bin/sh\ngunicorn app:app\n"}, ("start.sh", 2))
        self.silent("server-without-exec", {"Dockerfile": dockerfile, "start.sh": "#!/bin/sh\nexec gunicorn app:app\n"})

    def test_download_not_verified(self):
        self.flagged("download-not-verified", {
            "Dockerfile": "FROM a\nRUN curl -o /t.tgz https://x.org/t.tgz && tar xf /t.tgz -C /\n"}, ("Dockerfile", 2))
        self.silent("download-not-verified", {
            "Dockerfile": "FROM a\nRUN curl -o /t.tgz https://x.org/t.tgz && echo \"1  /t.tgz\" | sha256sum -c && tar xf /t.tgz\n"})

    def test_build_references(self):
        compose = "services:\n  web:\n    build:\n      context: .\n      dockerfile: {}\n      target: {}\n      args:\n        {}: 1\n"
        files = {"Dockerfile": "FROM a AS app\nARG V\nRUN echo $V\n"}
        self.flagged("dockerfile-missing", {**files, "compose.yml": compose.format("Dockerfile.web", "app", "V")}, ("compose.yml", 5))
        self.flagged("target-missing", {**files, "compose.yml": compose.format("Dockerfile", "prod", "V")}, ("compose.yml", 6))
        self.flagged("build-argument-unknown", {**files, "compose.yml": compose.format("Dockerfile", "app", "W")}, ("compose.yml", 8))
        self.assertEqual([], findings({**files, "compose.yml": compose.format("Dockerfile", "app", "V")}))
        # a service of the same name of another project in another folder is not a part of this one
        web = "services:\n  web:\n    build:\n      context: .\n"
        for rule in ("target-missing", "build-argument-unknown"):
            other = {"examples/other/Dockerfile": "FROM b AS dev\nARG THEME\nRUN echo $THEME\n",
                     "examples/other/compose.yml": web + "      target: dev\n      args: {THEME: dark}\n"}
            self.silent(rule, {**files, "compose.yml": web, **other})
        # a part without an image and a build folder adds to the main file from another folder too
        part = {"docker/compose.extend.yml": "services:\n  web:\n    build:\n      target: prod\n"}
        self.flagged("target-missing", {**files, "compose.yml": web, **part}, ("docker/compose.extend.yml", 4))
        # the build path of the main file starts from its folder
        away = {"app/Dockerfile": "FROM b AS dev\n", "app/compose.yml": "services:\n  web:\n    build: {context: .}\n",
                "deploy/compose.override.yml": "services:\n  web:\n    build:\n      target: prod\n"}
        self.flagged("target-missing", away, ("deploy/compose.override.yml", 4))
        self.silent("target-missing", {**away, "app/Dockerfile": "FROM b AS prod\n"})
        # these names are not build arguments; the same name in environment reaches the container
        named = "services:\n  web:\n    build:\n      context: .\n      args: {{{}: 1}}\n{}"
        for name, tail, is_found in (("DOCKER_BUILDKIT", "", False), ("socks_proxy", "", False), ("THEME", "", True), ("THEME", "    environment: {THEME: 1}\n", False)):
            project = {"Dockerfile": "FROM b\n", "compose.yml": named.format(name, tail)}
            self.assertEqual([("build-argument-unknown", "compose.yml", 5)] if is_found else [], findings(project, "build-argument-unknown"), name)
        # the build needed the value before the container got environment
        project = {"Dockerfile": "FROM b\nRUN npm run build\n", "compose.yml": named.format("THEME", "    environment: {THEME: 1}\n")}
        self.flagged("build-argument-unknown", project, ("compose.yml", 5))
        # BuildKit also takes dockerfile in lower case
        self.silent("dockerfile-missing", {"compose.yml": "services:\n  web:\n    build: .\n", "dockerfile": "FROM a\n"})
        # override adds to the main file
        self.assertEqual([], findings({**files, "compose.yml": compose.format("Dockerfile", "app", "V"),
                                       "compose.override.yml": "services:\n  web:\n    build:\n      target: app\n"}))


class ComposeRules(RuleCase):
    def test_name_undefined(self):
        text = "services:\n  web:\n    image: a\n    depends_on: [db]\n    volumes: ['data:/d']\n"
        self.flagged("name-undefined", {"compose.yml": text}, ("compose.yml", 4), ("compose.yml", 5))
        self.silent("name-undefined", {"compose.yml": text + "  db:\n    image: b\nvolumes:\n  data:\n"})
        self.silent("name-undefined", {"compose.yml": "services:\n  web:\n    image: a\n    volumes: ['C:/data:/d']\n"})
        # a main file with any name
        self.silent("name-undefined", {"compose.yml": text, "docker/default.yml": "services:\n  db:\n    image: b\nvolumes:\n  data:\n"})

    def test_mount_missing(self):
        text = "services:\n  web:\n    image: a\n    volumes: ['./conf/app.conf:/etc/app.conf']\n"
        self.flagged("mount-missing", {"compose.yml": text}, ("compose.yml", 4))
        self.silent("mount-missing", {"compose.yml": text, "conf/app.conf": ""})

    def test_env_file_missing(self):
        files = {"compose.yml": "services:\n  web:\n    image: a\n    env_file: web.env\n"}
        self.flagged("env-file-missing", files, ("compose.yml", 4))
        self.silent("env-file-missing", {**files, "README.md": "Create web.env with KEY=value.\n"})

    def test_starts_too_early(self):
        web = "services:\n  web:\n    build: .\n    depends_on: {}\n{}  db:\n    image: postgres:17\n"
        files = {"Dockerfile": 'FROM a\nCMD python manage.py migrate && gunicorn app\n', "manage.py": "import x\n"}
        self.flagged("starts-too-early", {**files, "compose.yml": web.format("[db]", "")}, ("compose.yml", 4))
        self.silent("starts-too-early", {**files, "compose.yml": web.format("[db]", "    restart: always\n")})
        self.silent("starts-too-early", {**files, ".devcontainer/compose.yml": web.format("[db]", "")})
        # the program may wait for the database itself, the rule does not read its code
        self.silent("starts-too-early", {"Dockerfile": 'FROM a\nCMD ["python", "app.py"]\n', "app.py": "import x\n",
                                         "compose.yml": web.format("[db]", "")})

    def test_healthcheck_missing(self):
        text = "services:\n  web:\n    image: a\n    depends_on:\n      db:\n        condition: service_healthy\n  db:\n    image: postgres:17\n"
        self.flagged("healthcheck-missing", {"compose.yml": text}, ("compose.yml", 5))
        self.silent("healthcheck-missing", {"compose.yml": text + "    healthcheck:\n      test: pg_isready\n"})
        check = text + "    healthcheck:\n      test: pg_isready\n"
        self.flagged("healthcheck-missing", {"a/compose.yml": text, "b/compose.yml": check}, ("a/compose.yml", 5))   # another project
        self.silent("healthcheck-missing", {"e2e/compose.yml": text, "compose.yml": check})   # -f compose.yml -f e2e/compose.yml
        self.silent("healthcheck-missing", {"compose.yml": text, "ci/compose.extend.yml":
                                            "services:\n  db:\n    healthcheck:\n      test: pg_isready\n"})
        self.silent("healthcheck-missing", {"compose.yml": text.replace("postgres:17", "myapi")})   # the image is built in place

    def test_probe_without_fail(self):
        text = "services:\n  web:\n    image: a\n    healthcheck:\n      test: curl {}http://localhost/\n"
        self.flagged("probe-without-fail", {"compose.yml": text.format("")}, ("compose.yml", 5))
        # the next command checks the answer
        for check in ("http://localhost/ | grep -q ok", "http://localhost/ -o /tmp/f && grep -q ok /tmp/f"):
            self.silent("probe-without-fail", {"compose.yml": text.replace("http://localhost/", check).format("-s ")})
            self.silent("probe-without-fail", {"compose.yml": text.replace("curl {}http://localhost/", f"[CMD, sh, -c, 'curl -s {check}']")})
        self.silent("probe-without-fail", {"compose.yml": text.format("-f ")})

    def test_port_not_listened(self):
        files = {"Dockerfile": 'FROM python:3\nCMD ["gunicorn", "-b", "0.0.0.0:8000", "app"]\n'}
        text = "services:\n  web:\n    build: .\n    ports: ['80:{}']\n"
        self.flagged("port-not-listened", {**files, "compose.yml": text.format(8080)}, ("compose.yml", 4))
        self.silent("port-not-listened", {**files, "compose.yml": text.format(8000)})
        database = "services:\n  db:\n    image: {}\n    ports: ['5433:5433']\n"
        self.flagged("port-not-listened", {"compose.yml": database.format("postgres:17").replace("['", "['5432:5432', '")}, ("compose.yml", 4))
        # a file beside, lower, can be given together with the main one, and in the neighbour folder there is another project
        main, more = "services:\n  db:\n    image: postgres:17\n    command: postgres -p 5433\n", database.format("postgres:18")
        self.silent("port-not-listened", {"compose.yml": main, "deploy/compose.prod.yml": more})
        self.flagged("port-not-listened", {"a/compose.yml": main, "b/compose.yml": more}, ("b/compose.yml", 4))
        self.flagged("port-not-listened", {"compose.yml": main.split("    command")[0], "deploy/compose.prod.yml": more}, ("deploy/compose.prod.yml", 4))
        for image in ("opensearchproject/opensearch:2", "elasticsearch:8.17.0"):   # a variable in lower case sets the port
            service = f"services:\n  a:\n    image: {image}\n    environment: [http.port=9201]\n    ports: ['9201:9201']\n"
            self.silent("port-not-listened", {"compose.yml": service})
            self.flagged("port-not-listened", {"compose.yml": service.replace("http.port=9201", "a=b")}, ("compose.yml", 5))
        # only the configuration of nginx changes its port
        web = "services:\n  web:\n    image: {}\n    ports: ['8080:8080']\n"
        self.flagged("port-not-listened", {"compose.yml": web.format("nginx:1.29\n    volumes: ['./html:/usr/share/nginx/html']")}, ("compose.yml", 5))
        for more in ("nginxinc/nginx-unprivileged:1", "nginx:1\n    volumes: ['./a:/etc/nginx/conf.d']", "nginx:1\n    configs: [a]",
                     "nginx:1\n    command: sh -c /run.sh", "example/nginx:1"):
            self.silent("port-not-listened", {"compose.yml": web.format(more)})
        for more in ("postgres:17\n    command: postgres -c max_connections=1000", "docker.io/pgvector/pgvector:pg18\n    command: [-c, fsync=off]"):
            self.assertEqual(1, len(findings({"compose.yml": database.format(more)}, "port-not-listened")), more)
        for more in ("postgres:17\n    command: postgres -c port=5433", "postgres:17\n    command: postgres -p 5433",
                     "postgres:17\n    command: postgres -c config_file=/etc/pg.conf", "postgres:17\n    environment: {PGPORT: 5433}",
                     "postgres:17\n    volumes: ['./pg.conf:/pg/postgresql.conf']", "postgres:17\n    command: sh -c ./start",
                     "example/postgres:17"):
            self.silent("port-not-listened", {"compose.yml": database.format(more)})
        # the main file or env_file sets the port, and ports are in the adding file
        base = "services:\n  db:\n    image: postgres:17\n    {}\n"
        more = {"compose.override.yml": "services:\n  db:\n    ports: ['5433:5433']\n"}
        self.flagged("port-not-listened", {"compose.yml": base.format("restart: always"), **more}, ("compose.override.yml", 3))
        self.silent("port-not-listened", {"compose.yml": base.format("environment: {PGPORT: 5433}"), **more})
        self.silent("port-not-listened", {"compose.yml": base.format("env_file: db.env"), "db.env": "PGPORT=5433\n", **more})
        # only a neighbour in the same network of the container can listen on this port
        neighbour = database.format("postgres:17") + "  other:\n    image: b\n    network_mode: {}\n"
        self.silent("port-not-listened", {"compose.yml": neighbour.format("service:db")})
        self.flagged("port-not-listened", {"compose.yml": neighbour.format("host")}, ("compose.yml", 4))

    def test_service_hosts(self):
        text = "services:\n  web:\n    image: a\n    environment:\n      DB_URL: postgres://u:p@{}/x\n  database:\n    image: postgres:17\n"
        self.flagged("host-not-a-service", {"compose.yml": text.format("databse:5432")}, ("compose.yml", 5))
        self.flagged("service-port-differs", {"compose.yml": text.format("database:5433")}, ("compose.yml", 5))
        self.assertEqual([], findings({"compose.yml": text.format("database:5432")}))
        self.assertEqual([], findings({"compose.yml": text.format("db.example.org:5433")}))

    def test_host_and_port_apart(self):
        text = ("services:\n  web:\n    image: a\n    environment:\n      DB_HOST: {}\n      DB_PORT: {}\n"
                "  database:\n    image: postgres:17\n    ports: ['5433:5432']\n")
        self.flagged("service-port-differs", {"compose.yml": text.format("database", 5433)}, ("compose.yml", 6))
        self.flagged("service-port-differs", {"compose.yml": text.format("database", "${DB_PORT:-5433}")}, ("compose.yml", 6))
        for host, port in (("database", 5432), ("database", "${DB_PORT}"), ("db.example.org", 5433), ("localhost", 5433)):
            self.silent("service-port-differs", {"compose.yml": text.format(host, port)})
        for host, port in (("HOST", "PORT"), ("SERVER", "PORT"), ("HOSTNAME", "PORT")):   # PORT is the port of the program itself
            bare = text.format("database", 5433).replace("DB_HOST", host).replace("DB_PORT", port)
            self.silent("service-port-differs", {"compose.yml": bare})
        named = text.format("database", 5433).replace("DB_HOST", "DB_HOST_NAME")
        self.flagged("service-port-differs", {"compose.yml": named}, ("compose.yml", 6))

    def test_name_of_a_service_leads_elsewhere(self):
        text = "services:\n  web:\n    image: a\n    environment: {DB_URL: 'postgres://db:5433/x'}\n%s  db:\n    image: postgres:17\n"
        self.flagged("service-port-differs", {"compose.yml": text % ""}, ("compose.yml", 4))
        for more in ("    extra_hosts: ['db:host-gateway']\n", "    extra_hosts: {db: 10.0.0.1}\n", "    links: ['pgbouncer:db']\n",
                     "    external_links: ['pgbouncer:db']\n", "  other:\n    image: b\n    container_name: ${DB_NAME:-db}\n",
                     "  other:\n    image: b\n    networks: {default: {aliases: [db]}}\n", "  other:\n    image: b\n    hostname: db\n"):
            self.silent("service-port-differs", {"compose.yml": text % more})
        for more in ("    links: [db]\n", "    links: ['db:database']\n", "    extra_hosts: ['db2:10.0.0.1']\n"):   # the name stayed its own
            self.flagged("service-port-differs", {"compose.yml": text % more}, ("compose.yml", 4))
        self.silent("service-port-differs", {"compose.yml": text % "", "compose.override.yml": "services:\n  web:\n    network_mode: host\n"})
        proxy = ("services:\n  proxy:\n    image: nginx:1\n%s    volumes: ['./nginx.conf:/etc/nginx/nginx.conf']\n"
                 "  web:\n    image: a\n    command: gunicorn -b 0.0.0.0:8000 app\n")
        config = "http {\n  server {\n    location / { proxy_pass http://web:8001; }\n  }\n}\n"
        self.flagged("proxy-port-differs", {"compose.yml": proxy % "", "nginx.conf": config}, ("nginx.conf", 3))
        for more in ("    network_mode: host\n", "    extra_hosts: ['web:127.0.0.1']\n"):
            self.silent("proxy-port-differs", {"compose.yml": proxy % more, "nginx.conf": config})

    def test_proxy_targets(self):
        compose = "services:\n  proxy:\n    image: nginx:1\n    volumes: ['./nginx.conf:/etc/nginx/nginx.conf']\n  web:\n    build: .\n"
        config = "http {\n  upstream app { server %s; }\n  server {\n    location / { proxy_pass http://app; }\n  }\n}\n"
        files = {"compose.yml": compose, "Dockerfile": 'FROM python:3\nCMD ["gunicorn", "-b", "0.0.0.0:8000", "app"]\n'}
        self.flagged("proxy-target-unknown", {**files, "nginx.conf": config % "backend:8000"}, ("nginx.conf", 2))
        self.flagged("proxy-port-differs", {**files, "nginx.conf": config % "web:8080"}, ("nginx.conf", 2))
        self.assertEqual([], findings({**files, "nginx.conf": config % "web:8000"}, "COMPOSE"))
        self.silent("proxy-target-unknown", {**files, "nginx.conf": config % "backend.example.org:80"})
        # upstream from a neighbour file of the same folder
        folder = {**files, "compose.yml": compose.replace("./nginx.conf:/etc/nginx/nginx.conf", "./conf.d:/etc/nginx/conf.d")}
        self.silent("proxy-target-unknown", {**folder, "conf.d/a.conf": "upstream app_one { server web:8000; }\n",
                                             "conf.d/b.conf": "server { location / { proxy_pass http://app_one; } }\n"})
        # the image copies web/nginx.conf, and k8s/nginx.conf has nothing to do with it
        built = {"compose.yml": "services:\n  web:\n    build: ./web\n", "web/Dockerfile": "FROM nginx:1\nCOPY nginx.conf /etc/nginx/\n"}
        self.silent("proxy-target-unknown", {**built, "web/nginx.conf": "events {}\n", "k8s/nginx.conf": config % "backend:8000"})
        self.flagged("proxy-target-unknown", {**built, "web/nginx.conf": config % "backend:8000"}, ("web/nginx.conf", 2))
        self.silent("proxy-target-unknown", {"nginx.conf": config % "backend:8000", "compose.yml": "services:\n  web:\n    image: a\n"})

    def test_image_variable_unknown(self):
        text = "services:\n  db:\n    image: postgres:17\n    environment:\n      {}: x\n"
        self.flagged("image-variable-unknown", {"compose.yml": text.format("POSTGRES_PASWORD")}, ("compose.yml", 5))
        self.silent("image-variable-unknown", {"compose.yml": text.format("POSTGRES_DBS"), "init.sh": "for db in $POSTGRES_DBS; do x; done\n"})
        self.silent("image-variable-unknown", {"compose.yml": text.format("POSTGRES_PASSWORD")})

    def test_variable_not_documented(self):
        text = "services:\n  web:\n    image: a\n    environment:\n      KEY: ${}\n"
        self.flagged("variable-not-documented", {"compose.yml": text.format("{WEB_KEY}")}, ("compose.yml", 5))
        self.silent("variable-not-documented", {"compose.yml": text.format("{WEB_KEY:-}")})
        self.silent("variable-not-documented", {"compose.yml": text.format("{COMPOSE_PROJECT_NAME}")})   # compose itself sets it
        self.silent("variable-not-documented", {"compose.yml": text.replace("${}", "a   # was ${WEB_KEY}")})
        self.silent("variable-not-documented", {"compose.yml": text.format("{WEB_KEY:?set it}")})
        self.silent("variable-not-documented", {"compose.yml": text.format("{WEB_KEY}"), ".env.example": "WEB_KEY=\n"})
        self.silent("variable-not-documented", {"compose.yml": text.format("{WEB_KEY}"), "README.md": "Export WEB_KEY first.\n"})


if __name__ == "__main__":
    unittest.main()
