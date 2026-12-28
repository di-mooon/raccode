"""Facts the rules of files/api.py compare: services of compose files, image builds, CI jobs and steps, shell texts.
Python 3.10+, needs PyYAML.

    facts = Facts(project)
    facts.services()      # Service of every compose file
    facts.builds()        # Build: which Dockerfile is built with which context, target and arguments
    facts.jobs()          # Job of every workflow and GitLab pipeline, with its steps
"""
import re

from raccode.files import made
from raccode.files.docker import expand
from raccode.files.made import CONTAINER_TOOLS
from raccode.files.project import join
from raccode.files.shell import read_shell
from raccode.files.yaml import MAPPING, SCALAR, Node

CI_EXPRESSION = re.compile(r"\$\{\{.*?\}\}", re.DOTALL)
COMPOSE_VARIABLE = re.compile(r"\$\$|\$(?:([A-Za-z_]\w*)|\{([A-Za-z_]\w*)(?:(:?[-+?])([^{}]*(?:\{[^{}]*\}[^{}]*)*))?\})")
BUILD_OPTIONS_WITH_VALUE = frozenset((
    "-t", "--tag", "-f", "--file", "--target", "--build-arg", "--platform", "--cache-from", "--cache-to", "--label",
    "--network", "--progress", "--secret", "--ssh", "-o", "--output", "--iidfile", "--metadata-file", "--builder",
    "--add-host", "--annotation", "--build-context", "--provenance", "--sbom", "--shm-size", "--ulimit", "-m", "--memory",
    "--isolation", "--cpuset-cpus", "--allow", "--attest", "--call", "--no-cache-filter", "--format"))
GITLAB_RESERVED = frozenset((
    "image", "services", "stages", "types", "before_script", "after_script", "variables", "cache", "include", "default",
    "workflow", "pages", "spec"))
OPEN_SHELL_TEXT = "a quote or a block of the shell text is not closed"
GITLAB_SCRIPTS = ("before_script", "script", "after_script")


class Service:
    """A service of a compose file. node: its mapping."""

    __slots__ = ("path", "name", "line", "node", "folder", "_is_whole", "other_parts")

    def __init__(self, path, name, line, node):
        self._is_whole = self.other_parts = None
        self.path = path
        self.name = name
        self.line = line
        self.node = node
        self.folder = path.rpartition("/")[0]

    def __repr__(self):
        return f"Service({self.path}: {self.name})"

    def environment(self):
        """{name: (value or None, line)} of environment:, a list or a mapping."""
        node = self.node.get("environment")
        found = {}
        if node is None:
            return found
        if node.is_mapping:
            for key, value in node.pairs():
                found[key.text] = (None if value.is_null else value.text, key.line)
        else:
            for item in node.items:
                name, equals, value = item.text.partition("=")
                found[name.strip()] = (value if equals else None, item.line)
        return found

    def is_whole(self):
        """The service can run without another file: it has an image or the folder to build it from."""
        if self._is_whole is None:   # asked for each pair of services with one name
            build = self.node.get("build")
            self._is_whole = self.node.get("image") is not None or build is not None and (build.is_scalar or build.get("context") is not None)
        return self._is_whole

    def command_words(self, key):
        """(words, line) of command: or entrypoint:, both forms; ([], 0) without it."""
        node = self.node.get(key)
        if node is None or node.is_null:
            return [], 0
        if node.is_sequence:
            return node.strings(), node.line
        script = read_shell(node.text, node.line)
        return [word.text for command in script.commands[:1] for word in command.words], node.line


class Build:
    """line: the build in the file. context_line: its context, or the build. context: folder from the repository root ("" is the root), None when it
    is not known or outside.
    dockerfile: path from the root or None. arguments: {name: line}. values: {name: value}, only the ones compose writes."""

    __slots__ = ("path", "line", "context_line", "context", "dockerfile", "dockerfile_line", "target", "target_line", "arguments", "values", "bases", "source", "written_context",
                 "written_dockerfile", "is_partial")

    def __init__(self, path, line, source):
        self.path = path
        self.line = line
        self.source = source   # compose, action, command
        self.context_line = line
        self.context = None
        self.dockerfile = None
        self.dockerfile_line = line
        self.target = ""
        self.target_line = line
        self.arguments = {}
        self.values = {}
        self.bases = []   # the folders the paths of a compose build can count from
        self.written_context = ""
        self.written_dockerfile = ""
        self.is_partial = False   # an override: a missing path may come from the file it is merged with

    def __repr__(self):
        return f"Build({self.path}:{self.line}, context {self.context!r}, dockerfile {self.dockerfile!r})"


class Step:
    """One step of a job. script: the shell text (Script) or None; environment: {name: line} of the step itself."""

    __slots__ = ("job", "node", "index", "script", "environment", "shell", "uses", "identifier", "line", "folder")

    def __init__(self, job, node, index, line):
        self.job = job
        self.node = node
        self.index = index
        self.line = line
        self.script = None
        self.environment = {}
        self.shell = ""
        self.uses = ""
        self.identifier = ""
        self.folder = ""


# the revision the workflow file itself comes from, or one close to it
OWN_REVISION = r"(?:\$\{\{\s*(?:github\.(?:sha|ref|ref_name|head_ref|event\.pull_request\.head\.(?:sha|ref))|\|\||\s)+\}\})?"


class Job:
    __slots__ = ("path", "name", "line", "node", "document", "system", "steps", "environment", "images", "values")

    def __init__(self, path, name, line, node, document, system):
        self.path = path
        self.name = name
        self.line = line
        self.node = node
        self.document = document
        self.system = system   # github, gitlab
        self.steps = []
        self.environment = {}
        self.values = {}   # variables with the text the file gives them

    def __repr__(self):
        return f"Job({self.path}: {self.name})"

    def checks_out_elsewhere(self):
        """The job puts a repository into a folder of its own: its paths count from another place."""
        for step in self.steps:
            given = step.node.get("with")
            if step.uses.startswith("actions/checkout@") and given is not None and (
                    given.scalar("path") or given.scalar("repository")
                    or not re.fullmatch(OWN_REVISION, given.scalar("ref"))):
                return True
            if step.script is not None and re.search(r"\bgit\s+clone\b|\bgh\s+repo\s+clone\b", step.script.text):
                return True
        return False


def expand_compose(text):
    """A compose value with the defaults of its variables: ${PORT:-8000} is 8000; None when a variable has none."""
    unknown = []

    def value_of(match):
        if match.group() == "$$":
            return "$"
        if (match.group(3) or "") in (":-", "-"):
            return expand_compose(match.group(4)) or ""
        unknown.append(match.group())
        return ""

    result = COMPOSE_VARIABLE.sub(value_of, text)
    return None if unknown else result


def block_script(node):
    """The Script of a scalar of a YAML file with the lines of that file. A folded or plain text of several lines has
    the line of its first one."""
    if node.style == "|" and node.text_lines:
        return read_shell("\n".join(text for _line, text in node.text_lines), node.text_lines[0][0])
    return read_shell(node.text, node.text_lines[0][0] if node.text_lines else node.line)


MOVING_COMMANDS = frozenset(("cd", "chdir", "pushd", "popd", "Set-Location", "Push-Location", "Pop-Location"))
# the folder of the repository in a job
REPOSITORY_FOLDER = re.compile(r"\A(?:\$\{?(?:CI_PROJECT_DIR|GITHUB_WORKSPACE)\}?|\$\(git rev-parse --show-toplevel\))(?=/|\Z)")


def folder_entered(word, current, values):
    """The folder after `cd word`; None when it is not known. values: {name: text} of the variables with a known value."""
    if word is None:
        return None
    text = word.text
    if not word.static:
        text = re.sub(r"\$(?:\{(\w+)\}|(\w+))", lambda name: values.get(name.group(1) or name.group(2), name.group()), text)
        text, from_root = REPOSITORY_FOLDER.subn("", text)
        if from_root:
            text, current = text.lstrip("/"), ""
    if current is None or "$" in text or "`" in text or text.startswith(("/", "~", "-")):
        return None
    return join(current, text)


def commands_in_folders(script, folder, values=None):
    """([(command, the folder it runs in or None)] without the cd commands, the folder at the end)."""
    if not script.is_complete:
        return [], None
    found, folders, left = [], {None: folder}, {}
    is_known_at_end = True
    for command in script.commands:
        scope = next((block for block in reversed(command.blocks) if block.kind in ("subshell", "substitution")), None)
        current = folders.get(scope, folders[None])
        if command.name not in MOVING_COMMANDS:
            found.append((command, current))
            continue
        if scope is None and command.blocks:
            is_known_at_end = False   # a cd in an if or a loop is not always made
        if command.name in ("popd", "Pop-Location"):
            folders[scope] = left[scope].pop() if left.get(scope) else None
            continue
        if command.name in ("pushd", "Push-Location"):
            left.setdefault(scope, []).append(current)
        folders[scope] = folder_entered(command.words[1] if len(command.words) > 1 else None, current, values or {})
    return found, folders[None] if is_known_at_end else None


class Facts:
    def __init__(self, project):
        self.project = project
        self._cache = {}

    def once(self, name, make):
        if name not in self._cache:
            self._cache[name] = make()
        return self._cache[name]

    # -- compose -------------------------------------------------------------------------------------------------------

    def services(self):
        return self.once("services", self._services)

    def _services(self):
        found = []
        for path in self.project.of_kind("compose"):
            services = self.project.yaml_document(path).get("services")
            for key, node in services.pairs() if services is not None else ():
                if node.is_mapping:
                    found.append(Service(path, key.text, key.line, node))
        return found

    def compose_neighbours(self, path):
        """The compose files that may be used together with this one: of its folder, with include and extends."""
        folder = path.rpartition("/")[0]
        found = [other for other in self.project.of_kind("compose") if other.rpartition("/")[0] == folder]
        return found

    # -- builds --------------------------------------------------------------------------------------------------------

    def builds(self):
        return self.once("builds", self._builds)

    def _builds(self):
        found = []
        for service in self.services():
            build = self._compose_build(service)
            if build is not None:
                found.append(build)
        for job in self.jobs():
            for step in job.steps if not job.checks_out_elsewhere() else ():
                if re.match(r"docker/build-push-action@", step.uses):
                    found.append(self._action_build(step))
        for path, script, folder in self.shell_texts():
            found.extend(self._command_builds(path, script, folder))
        return found

    def _compose_build(self, service):
        node = service.node.get("build")
        if node is None or node.is_null:
            return None
        build = Build(service.path, node.line, "compose")
        node = self._merged_build(service, node, build)
        context = node.text if node.is_scalar else node.scalar("context", ".")
        if node.is_mapping and node.get("dockerfile_inline") is not None:
            return None
        context = expand_compose(context)
        build.written_context = context or ""
        if context is None or re.match(r"[a-z+]+://|git@|/|~", context):
            return build
        dockerfile = "Dockerfile"
        if node.is_mapping:
            dockerfile = expand_compose(node.scalar("dockerfile", "Dockerfile"))
            build.context_line = node.key_node("context").line if node.get("context") is not None else build.line
            build.dockerfile_line = node.key_node("dockerfile").line if node.get("dockerfile") is not None else build.line
            build.target = expand_compose(node.scalar("target")) or ""
            build.target_line = node.key_node("target").line if build.target else build.line
            given = node.get("args")
            build.arguments = self._names_with_lines(given)
            pairs = [(key.text, value.text) for key, value in given.pairs() if value.is_scalar] if given is not None else []
            pairs += [tuple(text.split("=", 1)) for text in (given.strings() if given is not None and given.is_sequence else ()) if "=" in text]
            build.values = {name.strip(): expand_compose(value) or "" for name, value in pairs}
        build.written_dockerfile = dockerfile or ""
        self._find_compose_build(build, build.bases + self.parent_folders(service.folder), context, dockerfile)
        return build

    def _find_compose_build(self, build, bases, context, dockerfile):
        """The paths of a compose build count from the folder of the first -f file: this folder or one above it. The
        first folder where the Dockerfile exists and has the target is taken."""
        best = None
        for base in bases:
            folder = join(base, context)
            if folder is None:
                continue
            path = join(folder, dockerfile) if dockerfile and not dockerfile.startswith("/") else None
            is_file = path is not None and self.project.is_file(path)
            parsed = self.project.dockerfile(path) if is_file else None
            has_target = is_file and (not build.target or (parsed is not None and parsed.stage(build.target) is not None))
            rank = (has_target, is_file, self.project.exists(folder))
            if best is None or rank > best[0]:
                best = (rank, folder, path)
        if best is not None:
            _rank, build.context, build.dockerfile = best

    def other_parts(self, service):
        """The services of other compose files that complete this one or are completed by it: the same name in the same folder,
        in another folder only when one of the two cannot run alone."""
        if service.other_parts is None:
            by_name = self.once("services_by_name", self._services_by_name)
            service.other_parts = [other for other in by_name[service.name] if other.path != service.path
                                   and (other.folder == service.folder or not (other.is_whole() and service.is_whole()))]
        return service.other_parts

    def _services_by_name(self):
        found = {}
        for service in self.services():
            found.setdefault(service.name, []).append(service)
        return found

    def _merged_build(self, service, node, build):
        """The build mapping with the keys another compose file has for the same service: this file may be an override."""
        build.is_partial = bool(re.search(r"overrid", service.path, re.IGNORECASE))
        if not node.is_mapping:
            return node
        written = set(node.keys())
        for other in sorted(self.other_parts(service), key=lambda one: (one.folder != service.folder, len(one.path))):
            more = other.node.get("build")
            if more is None:
                continue
            pairs = more.pairs()
            if more.is_scalar and not more.is_null:
                pairs = [(Node(SCALAR, more.line, "context"), more)]
            # target and args are checked where they are written; the paths of a build can come from the other file
            added = [(key, value) for key, value in pairs if key.text not in written
                     and (not service.is_whole() or key.text in ("context", "dockerfile"))]
            if added:
                merged = Node(MAPPING, node.line)
                merged.own_pairs = node.own_pairs + added
                build.is_partial = True
                if any(key.text == "context" for key, _value in added):
                    build.bases = self.parent_folders(other.folder)
                return merged
        return node

    @staticmethod
    def _names_with_lines(node):
        """{name: line} of args: or environment:, a list of NAME=value or a mapping."""
        found = {}
        if node is None:
            return found
        for key, _value in node.pairs():
            found[key.text] = key.line
        for item in node.items:
            found[item.text.partition("=")[0].strip()] = item.line
        return found

    @staticmethod
    def parent_folders(folder):
        """The folder and all folders above it, the root ("") last."""
        found = [folder]
        while folder:
            folder = folder.rpartition("/")[0]
            found.append(folder)
        return found

    def _action_build(self, step):
        build = Build(step.job.path, step.line, "action")
        given = step.node.get("with")
        if given is None:
            build.context, build.dockerfile = "", "Dockerfile"
            return build
        context = given.scalar("context", ".")
        dockerfile = given.scalar("file")
        build.written_context, build.written_dockerfile = context, dockerfile
        build.context_line = given.key_node("context").line if given.get("context") is not None else build.line
        build.dockerfile_line = given.key_node("file").line if given.get("file") is not None else build.line
        if CI_EXPRESSION.sub("", context) == context and not re.match(r"[a-z+]+://|/", context):
            build.context = join(context)
        if not dockerfile and build.context is not None:
            build.dockerfile = join(build.context, "Dockerfile")
        elif dockerfile and not CI_EXPRESSION.search(dockerfile) and not dockerfile.startswith("/"):
            build.dockerfile = join(dockerfile)
        target = given.scalar("target")
        if target and not CI_EXPRESSION.search(target):
            build.target, build.target_line = target, given.key_node("target").line
        arguments = given.get("build-args")
        if arguments is not None and arguments.is_scalar:
            lines = arguments.text_lines or [(arguments.line, arguments.text)]
            for line, text in lines:
                match = re.match(r"\s*([A-Za-z_]\w*)=", text)
                if match:
                    build.arguments[match.group(1)] = line
        return build

    def _command_builds(self, path, script, start):
        found = []
        for command, folder in commands_in_folders(script, start)[0]:
            texts = command.texts()
            if command.name not in CONTAINER_TOOLS or "build" not in texts[1:4]:
                continue
            build = Build(path, command.line, "command")
            words = command.words[texts.index("build") + 1:]
            position = 0
            context = dockerfile = None
            is_known = folder is not None
            while position < len(words):
                word = words[position]
                option, equals, value = word.text.partition("=")
                if not word.text.startswith("-") or word.text == "-":
                    context = word
                    position += 1
                    continue
                value_word = word
                if not equals and option in BUILD_OPTIONS_WITH_VALUE and position + 1 < len(words):
                    position += 1
                    value_word = words[position]
                    value = value_word.text
                position += 1
                if option in ("-f", "--file"):
                    dockerfile = value if value_word.static else ""
                elif option == "--target" and value_word.static:
                    build.target, build.target_line = value, value_word.line
                elif option == "--build-arg":
                    name = re.match(r"([A-Za-z_]\w*)", value)
                    if name:
                        build.arguments[name.group(1)] = value_word.line
            if context is not None and context.static and is_known and not re.match(r"[a-z+]+://|/|-\Z", context.text):
                build.context = join(folder, context.text)
                build.written_context = context.text
            if dockerfile is None and build.context is not None:
                build.dockerfile = join(build.context, "Dockerfile")
            elif dockerfile and is_known and not dockerfile.startswith("/"):
                build.dockerfile = join(folder, dockerfile)
            build.written_dockerfile = dockerfile or ""
            found.append(build)
        return found

    def builds_of(self, dockerfile_path):
        return [build for build in self.builds() if build.dockerfile == dockerfile_path]

    # -- CI ------------------------------------------------------------------------------------------------------------

    def jobs(self):
        return self.once("jobs", self._jobs)

    def _jobs(self):
        found = []
        for path in self.project.of_kind("workflow"):
            document = self.project.yaml_document(path)
            jobs = document.get("jobs") if document is not None else None
            for key, node in jobs.pairs() if jobs is not None else ():
                if node.is_mapping:
                    job = Job(path, key.text, key.line, node, document, "github")
                    job.environment = {**self._names_with_lines(document.get("env")),
                                       **self._names_with_lines(node.get("env"))}
                    self._github_steps(job, node.get("steps"))
                    found.append(job)
        for path in self.project.of_kind("action"):
            document = self.project.yaml_document(path)
            runs = document.get("runs")
            if runs.is_mapping and runs.get("steps") is not None:
                job = Job(path, "action", runs.line, runs, document, "github")
                self._github_steps(job, runs.get("steps"))
                found.append(job)
        for path in self.project.of_kind("gitlab"):
            document = self.project.yaml_document(path)
            for key, node in document.pairs() if document is not None else ():
                if not node.is_mapping or (key.text in GITLAB_RESERVED and node.get("script") is None):
                    continue
                job = Job(path, key.text, key.line, node, document, "gitlab")
                job.environment = {**self._names_with_lines(document.get("variables")),
                                   **self._names_with_lines(node.get("variables"))}
                self._gitlab_steps(job)
                found.append(job)
        return found

    def _github_steps(self, job, steps):
        defaults = [node.path("defaults", "run") for node in (job.node, job.document)]
        for index, node in enumerate(steps.items if steps is not None else ()):
            if not node.is_mapping:
                continue
            step = Step(job, node, index, node.line)
            step.identifier = node.scalar("id")
            step.uses = node.scalar("uses")
            step.environment = self._names_with_lines(node.get("env"))
            step.shell = node.scalar("shell") or next(
                (default.scalar("shell") for default in defaults if default is not None and default.scalar("shell")), "")
            folder = node.scalar("working-directory") or next(
                (default.scalar("working-directory") for default in defaults
                 if default is not None and default.scalar("working-directory")), "")
            step.folder = None if CI_EXPRESSION.search(folder) or folder.startswith(("/", "~", "$")) else join(folder)
            run = node.get("run")
            if run is not None and run.is_scalar and not re.match(r"(?:pwsh|powershell|python|cmd|node)", step.shell):
                step.script = block_script(run)
                self.note_open_text(job.path, step.script, run.line)
            job.steps.append(step)

    def note_open_text(self, path, script, line):
        """The rules pass over a script that is not read to its end: the report names the place."""
        if not script.is_complete:
            self.project.unread.append((path, line, f"line {line}: {OPEN_SHELL_TEXT}"))

    def _gitlab_steps(self, job):
        """before_script and script run in one shell: a cd in one line holds for the lines after it."""
        job.values = self._gitlab_values(job)
        folder = self._gitlab_start(job)
        for name in GITLAB_SCRIPTS:
            if name == "after_script":
                folder = ""   # a shell of its own
            node = job.node.get(name)
            own = [node] if node is None or not node.is_sequence or node.is_custom else node.items
            for item in own:
                if item is None or item.is_null:
                    continue
                if not item.is_scalar:   # !reference [job, script] or a list from an anchor
                    folder = self._folder_after(item, folder, job)
                    continue
                step = Step(job, item, len(job.steps), item.line)
                step.folder = folder
                step.script = block_script(item)
                self.note_open_text(job.path, step.script, item.line)
                job.steps.append(step)
                folder = commands_in_folders(step.script, folder, job.values)[1]

    @staticmethod
    def _gitlab_values(job):
        """{name: text} of the variables the file gives the job."""
        values = {}
        for variables in (job.document.get("variables"), job.node.get("variables")):
            for key, value in variables.pairs() if variables is not None else ():
                if value.is_scalar and "$" not in value.text:
                    values[key.text] = value.text
                else:
                    values.pop(key.text, None)
        return values

    def _gitlab_documents(self, first):
        documents = [self.project.yaml_document(path) for path in self.project.of_kind("gitlab")]
        return [first, *(document for document in documents if document is not None and document is not first)]

    def _gitlab_start(self, job):
        """The folder the first line of the job starts in: after the before_script it inherits."""
        if job.node.get("before_script") is not None:
            return ""
        documents = self._gitlab_documents(job.document)
        inherited, is_known = self._extended(job.node, "before_script", documents, set())
        if not is_known:
            return None
        if inherited is not None:
            return self._folder_after(inherited, "", job)
        defaults = [document.path("default", "before_script") or document.get("before_script") for document in documents]
        inherits = job.node.path("inherit", "default")
        if inherits is None or not inherits.is_false:
            if defaults[0] is not None:
                return self._folder_after(defaults[0], "", job)
            if any(self._folder_after(node, "", job) != "" for node in defaults[1:] if node is not None):
                return None   # the file that includes this one can have it, or a pipeline of its own
        if job.name.startswith(".") and any(
                self._folder_after(node.get("before_script"), "", job) != "" for document in documents
                for _key, node in document.pairs() if node.is_mapping and node.get("before_script") is not None):
            return None   # a template: the job that extends it can bring a before_script
        return ""

    def _extended(self, node, name, documents, seen):
        """(value of the key in the jobs that `extends` names, are all of these jobs known). The last one named wins."""
        extends = node.get("extends")
        names = [] if extends is None else [extends] if extends.is_scalar else extends.items
        for wanted in reversed(names):
            if wanted.text in seen:
                continue
            seen.add(wanted.text)
            base = next((found for found in (document.get(wanted.text) for document in documents) if found is not None), None)
            if base is None or not base.is_mapping:
                return None, False
            if base.get(name) is not None:
                return base.get(name), True
            value, is_known = self._extended(base, name, documents, seen)
            if value is not None or not is_known:
                return value, is_known
        return None, True

    def _folder_after(self, node, folder, job, depth=0):
        """The folder after the lines of a script value: a text, a list, a list in a list or !reference [job, key]."""
        if node.is_custom:
            names = [item.text for item in node.items]
            target = next((found for found in (document.path(*names) for document in self._gitlab_documents(job.document))
                           if found is not None), None) if names else None
            return None if target is None or depth > 9 else self._folder_after(target, folder, job, depth + 1)
        if node.is_sequence:
            for item in node.items:
                folder = self._folder_after(item, folder, job, depth)
            return folder
        return folder if node.is_null else commands_in_folders(block_script(node), folder, job.values)[1]

    # -- shell texts ---------------------------------------------------------------------------------------------------

    def shell_texts(self):
        """[(path, Script, folder the commands start in or None)]: CI steps, Makefile recipes and shell files."""
        return self.once("shell_texts", self._shell_texts)

    def _shell_texts(self):
        found = []
        for job in self.jobs():
            for step in job.steps:
                if step.script is not None:
                    found.append((job.path, step.script, step.folder))
        for path in self.project.of_kind("makefile"):
            folder = path.rpartition("/")[0]
            for target in self.project.makefile(path).targets:
                for line, text in target.recipe:
                    text = re.sub(r"\$\$", "$", re.sub(r"\$[({]([\w.-]+)[)}]", r"${\1}", text))
                    script = read_shell(text, line)
                    self.note_open_text(path, script, line)
                    found.append((path, script, folder))
        for path in self.project.of_kind("shell"):
            script = self.shell_file(path)
            if script is not None:
                found.append((path, script, None))
        return found

    def ci_paths(self):
        return self.once("ci_paths", lambda: {job.path for job in self.jobs()})

    def shell_file(self, path):
        def read():
            text = self.project.text(path)
            script = read_shell(text) if text is not None else None
            if script is not None and not script.is_complete:
                self.project.unread.append((path, 0, OPEN_SHELL_TEXT))
            return script
        return self.once(("shell", path), read)

    def may_be_made(self, path, least=1, from_root=False):
        """Something of the repository makes the path before it is needed (made.py)."""
        return made.is_made(self, path, least, from_root)

    # -- images --------------------------------------------------------------------------------------------------------

    def image_uses(self):
        """[(path, line, image as text without variables)] of FROM, compose image: and CI image:/container:/services:."""
        return self.once("image_uses", self._image_uses)

    def _image_uses(self):
        found = []
        for path in self.project.of_kind("dockerfile"):
            dockerfile = self.project.dockerfile(path)
            for stage in dockerfile.stages if dockerfile is not None else ():
                if dockerfile.base_stage(stage) is None:
                    found.append((path, stage.line, dockerfile.expand_global(stage.base)))
        for service in self.services():
            image = service.node.get("image")
            if image is not None and image.is_scalar and service.node.get("build") is None:
                found.append((service.path, image.line, expand_compose(image.text) or ""))
        for job in self.jobs():
            nodes = [job.node.get("container"), job.node.get("image")]
            services = job.node.get("services")
            if services is not None:
                nodes.extend(services.items)
                nodes.extend(value for _key, value in services.pairs())
            for node in nodes:
                if node is None:
                    continue
                named = node if node.is_scalar else node.get("image") or node.get("name")
                if named is not None and named.is_scalar and not CI_EXPRESSION.search(named.text):
                    found.append((job.path, named.line, expand(named.text, {})))
        return [(path, line, image) for path, line, image in found if image and "$" not in image]
