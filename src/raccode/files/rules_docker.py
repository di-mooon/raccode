"""Rules of files/api.py about Dockerfiles: what the file says against the build context, its own stages and the shell.
Python 3.10+, needs PyYAML."""
import posixpath
import re

from raccode.files.docker import argument_pairs, environment_pairs, expand
from raccode.files.ports import BASH_AS_SH, ENVIRONMENT_NAME, IMAGE_ENVIRONMENT, full_name, image_name, is_official
from raccode.files.project import Finding, join
from raccode.files.shell import read_shell, variables_in

CODE = "DOCKERFILE"
SOURCE_NAME = re.compile(r"\.(?:py|js|mjs|cjs|ts|tsx|jsx|go|rs|rb|java|c|h|sh|bash|conf|cnf|cfg|ini|toml|ya?ml|json|lock|txt|in|md|rst"
                         r"|html|css|scss|mod|sum|gradle|xml|j2|tmpl|template|sql|service|rules)\Z")
# https://docs.docker.com/reference/dockerfile/#automatic-platform-args-in-the-global-scope
PLATFORM_ARGUMENTS = frozenset(("TARGETPLATFORM", "TARGETOS", "TARGETARCH", "TARGETVARIANT", "TARGETOSVERSION",
                                "BUILDPLATFORM", "BUILDOS", "BUILDARCH", "BUILDVARIANT", "BUILDOSVERSION", "TARGETSTAGE"))
SOURCE_URL = re.compile(r"(?:https?|git|ssh|oci|docker-image)://|git@|\S+\.git(?:#|\Z)")
SHELL_NAMES = ("sh", "bash", "ash", "dash", "/bin/sh", "/bin/bash", "/bin/ash", "/bin/dash", "/usr/bin/bash")
# commands whose failure changes nothing in the image
HARMLESS_COMMANDS = frozenset(("echo", "printf", "set", "export", "local", "true", ":", "[", "[[", "test", "exit", "cd",
                               "source", ".", "ls", "cat", "env", "id", "pwd", "date", "unset", "shopt", "trap", "return",
                               "umask", "alias", "read", "sleep", "rm"))
INSTALL_COMMANDS = {
    "pip": ("install",), "pip3": ("install",), "npm": ("ci", "install", "i"), "yarn": ("", "install"),
    "pnpm": ("install", "i"), "poetry": ("install",), "uv": ("sync",), "pipenv": ("install", "sync"),
    "bundle": ("install",), "composer": ("install",), "go": ("mod",), "bun": ("install",), "cargo": ("fetch",),
}
# servers that run in the foreground until they get a signal
SERVER_COMMANDS = frozenset(("gunicorn", "uvicorn", "daphne", "hypercorn", "granian", "uwsgi", "celery", "nginx", "node",
                             "java", "supervisord", "waitress-serve", "puma", "php-fpm", "caddy", "redis-server", "dotnet",
                             "streamlit"))
VERIFIERS = re.compile(r"\b(?:sha(?:1|224|256|384|512)(?:sum)?|shasum|md5sum|b2sum|gpgv?|cosign|minisign|openssl\s+dgst"
                       r"|--checksum|rpm\s+--import|rpm\s+-K|apt-key|--import|signed-by)\b|-a\s*256")
ARCHIVE_COMMANDS = frozenset(("tar", "unzip", "dpkg", "rpm", "bsdtar", "gunzip", "7z", "7za", "xz", "bunzip2", "install"))


def rules():
    return (check_copy_sources, check_run_variables, check_heredoc_status, check_exec_form, check_overridden_argument,
            check_whole_context, check_dependencies_after_source, check_entrypoint_signals, check_unverified_downloads,
            check_build_references)


def each_dockerfile(facts):
    for path in facts.project.of_kind("dockerfile"):
        dockerfile = facts.project.dockerfile(path)
        if dockerfile is not None:
            yield path, dockerfile


def known_contexts(facts, path):
    """The folders the project builds this Dockerfile from, as far as its compose files, CI and scripts say."""
    return sorted({build.context for build in facts.builds_of(path) if build.context is not None})


def possible_contexts(facts, path):
    return facts.parent_folders(path.rpartition("/")[0])


def shell_of(dockerfile, instruction):
    """The words of the last SHELL before the instruction; a stage has the SHELL of the stage it is built on."""
    shell = ["/bin/sh", "-c"]
    for stage in reversed(dockerfile.chain(instruction.stage)):
        for other in stage.of("SHELL"):
            if other.arguments and (stage is not instruction.stage or other.line < instruction.line):
                shell = other.arguments
    return shell


def is_unix_shell(dockerfile, instruction):
    """The RUN instruction is read by sh or bash: no SHELL ["powershell"] before it."""
    return posixpath.basename(shell_of(dockerfile, instruction)[0]) in ("sh", "bash", "ash", "dash", "zsh")


# -- COPY sources ------------------------------------------------------------------------------------------------------

def copied_sources(dockerfile, instruction, with_defaults=True):
    """[(line, path of the source as Docker sees it)] of a COPY or ADD from the build context, whose text is known.

    with_defaults: an ARG has its default value; False: a build can give it another one, the path is not known.
    """
    if instruction.flag("from") is not None or instruction.heredocs:
        return []
    if instruction.arguments is not None:
        words = [(instruction.line, text) for text in instruction.arguments]
    else:
        words = [(line, text) for line, text, _raw in instruction.words()]
    variables = dockerfile.variables(instruction.stage)
    if not with_defaults:
        arguments = set(dockerfile.global_arguments).union(*(part.declared_arguments() for part in dockerfile.chain(instruction.stage)))
        variables = {name: value for name, value in variables.items() if name not in arguments}
    found = []
    for line, text in words[:-1]:
        text = expand(text, variables)
        if "$" not in text and not SOURCE_URL.match(text) and not text.startswith("<<"):
            found.append((line, posixpath.normpath(text.lstrip("/")) if text.strip("/") else "."))
    return found


def context_files(project, context, source):
    """The files a COPY source names in this context: [] when it names nothing, None when it cannot be said."""
    path = join(context, source)
    if path is None:
        return []
    if re.search(r"[*?\[]", source):
        folder = path.rpartition("/")[0]
        pattern = re.compile(re.sub(r"\\\*", "[^/]*", re.sub(r"\\\?", "[^/]", re.escape(path)))
                             if "[" not in path else re.escape(path))
        if "[" in path:
            return None
        while re.search(r"[*?]", folder):
            folder = folder.rpartition("/")[0]
        found = []
        for file_path in project.under(folder):
            if pattern.fullmatch(file_path) or any(
                    pattern.fullmatch(file_path[:match.start()]) for match in re.finditer("/", file_path)):
                found.append(file_path)
        return found
    if project.is_file(path):
        return [path]
    if project.is_folder(path):
        return project.under(path)
    return []


def ignore_file(project, path, context):
    """The .dockerignore Docker reads for this Dockerfile and context, "" when there is none."""
    for candidate in (path + ".dockerignore", join(context, ".dockerignore")):
        if project.is_file(candidate):
            return candidate
    return ""


def is_source_name(path):
    """A path that belongs to the repository by its name: a dump, an archive or a certificate is put there by hand."""
    name = posixpath.basename(path.rstrip("/"))
    return "." not in name.lstrip(".") or SOURCE_NAME.search(name) is not None


def check_copy_sources(facts):
    """COPY of a path that is not in the build context, or that .dockerignore keeps out of it."""
    project = facts.project
    for path, dockerfile in each_dockerfile(facts):
        known = known_contexts(facts, path)
        contexts = known or possible_contexts(facts, path)
        for instruction in dockerfile.instructions:
            if instruction.name not in ("COPY", "ADD") or instruction.stage is None:
                continue
            for line, source in copied_sources(dockerfile, instruction, with_defaults=False):
                if source == ".":
                    continue
                files = {context: context_files(project, context, source) for context in contexts}
                if any(found is None for found in files.values()):
                    continue
                with_files = [context for context in contexts if files[context]]
                if not with_files:
                    ignored_by = ignored_without_file(project, path, contexts, source)
                    if ignored_by:
                        yield Finding(CODE, "copy-ignored", path, line,
                                      f"{instruction.name} {source}: {ignored_by[0]} line {ignored_by[1]} keeps it out of the build "
                                      "context, the build stops here even after the path is made", f'remove the pattern, or add "!{source}"',
                                      [ignored_by])
                        continue
                    everywhere = contexts if known else possible_contexts(facts, path)
                    if re.search(r"[*?]", source):
                        continue   # a pattern without a match is no error for BuildKit
                    if any(project.may_exist(join(context, source)) for context in everywhere):
                        continue
                    if facts.may_be_made(source) or not is_source_name(source) or comes_from_ci(facts, source):
                        continue
                    where = f"the build context {known[0] or '.'}" if known else "the repository"
                    yield Finding(CODE, "copy-missing", path, line,
                                  f"{instruction.name} {source}: {where} has no such path, the build stops here",
                                  "copy the path that exists, or make the file before the build")
                    continue
                if len(with_files) > 1 and not known:
                    continue
                excluded_by = excluded_in_all(project, path, with_files, files, source)
                if excluded_by:
                    ignore_path, ignore_line = excluded_by
                    yield Finding(CODE, "copy-ignored", path, line,
                                  f"{instruction.name} {source}: {ignore_path} line {ignore_line} keeps it out of the build "
                                  "context, the build stops here", f'add "!{source}" to {ignore_path}',
                                  [(ignore_path, ignore_line)])


def comes_from_ci(facts, source):
    """A workflow downloads an artifact into this path before it builds the image."""
    def read():
        return {(join(step.node.get("with").scalar("path") or "") or "") for job in facts.jobs() for step in job.steps
                if "download-artifact@" in step.uses and step.node.get("with") is not None}
    clean = source.removeprefix("./").strip("/")
    return any(path and (clean + "/").startswith(path + "/") for path in facts.once("artifact_folders", read))


def ignored_without_file(project, path, contexts, source):
    """(ignore file, line) when the ignore file of each context excludes the path itself, so it does not matter who makes it."""
    result = None
    for context in contexts:
        ignore_path = ignore_file(project, path, context)
        ignore = project.dockerignore(ignore_path) if ignore_path else None
        if ignore is None:
            return None
        line, excluded = ignore.decision(source)
        first = source.removeprefix("./").split("/")[0]
        if not excluded or re.search(rf"^\s*!\s*(?:\./|/)?(?:\*|{re.escape(first)})", project.text(ignore_path) or "", re.MULTILINE):
            return None
        result = (ignore_path, line)
    return result


def excluded_in_all(project, path, contexts, files, source):
    """(ignore file, line) when every file of the source is excluded in each of the contexts, else None.

    docs/* leaves the folder docs itself in the context: COPY docs copies an empty folder and the build goes on.
    """
    result = None
    for context in contexts:
        ignore_path = ignore_file(project, path, context)
        if not ignore_path:
            return None
        ignore = project.dockerignore(ignore_path)
        if ignore is None:
            return None
        prefix = context + "/" if context else ""
        if project.is_folder(join(context, source)) and not ignore.decision(source)[1]:
            return None
        for file_path in files[context]:
            line, excluded = ignore.decision(file_path.removeprefix(prefix))
            if not excluded:
                return None
            result = (ignore_path, line)
    return result


# -- variables of RUN --------------------------------------------------------------------------------------------------

def check_run_variables(facts):
    """A RUN that reads a build argument its stage does not declare, or a variable of an earlier RUN: both are empty."""
    for path, dockerfile in each_dockerfile(facts):
        global_arguments = dockerfile.global_arguments
        stage_arguments = {}
        for stage in dockerfile.stages:
            for name, (line, _default) in stage.declared_arguments().items():
                stage_arguments.setdefault(name, []).append((stage, line))
        for stage in dockerfile.stages:
            chain = dockerfile.chain(stage)
            image = dockerfile.base_image(stage)[0]
            inherited = set()
            for part in chain[1:]:
                inherited.update(part.environment())
                inherited.update(part.declared_arguments())   # a stage built on another one has its ARG too
            declared = {}
            lost = {}
            sourced = False
            for instruction in stage.instructions:
                if instruction.name == "ARG":
                    declared.update({name: line for name, _default, line in argument_pairs(instruction)})
                elif instruction.name == "ENV":
                    declared.update({name: line for name, _value, line in environment_pairs(instruction)})
                elif instruction.name == "RUN" and is_unix_shell(dockerfile, instruction):
                    script = instruction.script()
                    if script is None or not script.is_complete:
                        if script is not None:
                            facts.note_open_text(path, script, instruction.line)
                        continue
                    assigned = script.assigned_names()
                    sourced = any(command.name in (".", "source", "eval") for command in script.commands)
                    for name, line in used_names(script):
                        if name in assigned or name in declared or name in inherited:
                            continue
                        if image_sets(image, name) or ENVIRONMENT_NAME.search(name) and name not in global_arguments:
                            continue
                        if name in PLATFORM_ARGUMENTS:
                            yield Finding(CODE, "argument-not-declared", path, line,
                                          f"${name} is empty here: the stage has no ARG {name}",
                                          f"add ARG {name} to this stage")
                        elif sourced:
                            continue
                        elif name in lost:
                            yield Finding(CODE, "variable-of-other-run", path, line,
                                          f"${name} is set in the RUN of line {lost[name]}, its value ends with that RUN: "
                                          "here it is empty when the image does not set it", "use it in the same RUN, or declare it with ENV",
                                          [(path, lost[name])])
                        elif name in global_arguments:
                            yield Finding(CODE, "argument-not-declared", path, line,
                                          f"${name} is empty here: ARG {name} stands before FROM (line "
                                          f"{global_arguments[name][0]}), a stage sees it only after its own ARG {name}",
                                          f"add ARG {name} to this stage", [(path, global_arguments[name][0])])
                        elif name in stage_arguments and not any(other is stage for other, _line in stage_arguments[name]):
                            other, other_line = stage_arguments[name][0]
                            yield Finding(CODE, "argument-not-declared", path, line,
                                          f"${name} is empty here: ARG {name} belongs to another stage (line {other_line})",
                                          f"add ARG {name} to this stage", [(path, other_line)])
                    for name in assigned:
                        lost.setdefault(name, instruction.line)


def used_names(script):
    """[(name, line)] of the variables a script reads without a default, each name once."""
    found = {}
    for command in script.commands:
        words = list(command.words) + [value for _name, value in command.assignments]
        words += [word for _operator, word in command.redirects]
        for word in words:
            for name, operator in variables_in(word.raw):
                if not operator.startswith((":-", "-", ":=", "=", ":+", "+", ":?", "?")):
                    found.setdefault(name, word.line)
    return list(found.items())


def image_sets(image, name):
    """The base image may set the variable itself: NODE_VERSION of node, PYTHON_VERSION of python."""
    short = re.split(r"[:@]", image.rsplit("/", 1)[-1])[0]
    words = [word for word in re.split(r"[^A-Za-z0-9]+", short.upper()) if word]
    return any(word in name.upper() for word in words) or "$" in image or name in IMAGE_ENVIRONMENT.get(full_name(image), ())


# -- RUN <<EOF ---------------------------------------------------------------------------------------------------------

def check_heredoc_status(facts):
    """RUN <<EOF without set -e: sh runs on after a failed command, the build sees only the status of the last one."""
    for path, dockerfile in each_dockerfile(facts):
        for instruction in dockerfile.instructions:
            if instruction.name != "RUN" or not instruction.heredocs or instruction.stage is None:
                continue
            match = re.fullmatch(r"(?:(/?(?:usr/)?(?:bin/)?(?:ba|da|a)?sh)((?:\s+-\w+|\s+-o\s+\w+)*)\s*)?<<-?['\"]?\w+['\"]?",
                                 instruction.text)
            if not match or not is_unix_shell(dockerfile, instruction):
                continue
            heredoc = instruction.heredocs[0]
            options = (match.group(2) or "") if match.group(1) else " ".join(shell_of(dockerfile, instruction)[1:])
            first = heredoc.lines[0] if heredoc.lines else ""
            if first.startswith("#!"):
                if not re.search(r"\b(?:ba|da|a)?sh\b", first):
                    continue
                options += " " + first
            if re.search(r"(?:^|\s)-\w*e\w*(?:\s|\Z)|errexit", options):
                continue
            script = read_shell("\n".join(heredoc.lines), heredoc.first_line)
            errexit = next((c.line for c in script.commands if c.name == "set" and re.search(
                r"(?:^| )-\w*e|errexit", " ".join(c.texts()[1:]))), None)
            top = [c for c in script.commands if not c.blocks]
            for command in top[:-1]:
                if errexit is not None and command.line >= errexit:
                    break
                if command.after != ";" or not command.words or command.name in HARMLESS_COMMANDS:
                    continue
                yield Finding(CODE, "heredoc-status", path, command.line,
                              f"RUN <<{heredoc.name} without set -e: when this command fails, the next ones still run and "
                              "the build succeeds", 'write "set -e" as the first line of the heredoc',
                              [(path, instruction.line)])
                break


# -- exec form ---------------------------------------------------------------------------------------------------------

def check_exec_form(facts):
    """ENTRYPOINT ["sh -c"]: the exec form does not split a string, it looks for a program with a space in its name."""
    for path, dockerfile in each_dockerfile(facts):
        for instruction in dockerfile.instructions:
            if instruction.name not in ("ENTRYPOINT", "RUN", "CMD") or not instruction.arguments:
                continue
            if instruction.name == "CMD" and (instruction.stage is None or not is_official(
                    dockerfile.base_image(instruction.stage)[0]) or any(
                        part.of("ENTRYPOINT") for part in dockerfile.chain(instruction.stage))):
                continue   # it can be one argument of an ENTRYPOINT
            program = instruction.arguments[0]
            if re.search(r"\S\s+\S", program.strip()) and "\\ " not in program:
                yield Finding(CODE, "exec-form-string", path, instruction.line,
                              f'{instruction.name} ["{program}"]: the exec form takes the whole string as the name of the '
                              "program, it is not found", "write each word as its own string")


# -- ARG and ENV of one name -------------------------------------------------------------------------------------------

def check_overridden_argument(facts):
    """ARG VERSION, then ENV VERSION=1.0 before anything reads it: --build-arg VERSION changes nothing."""
    for path, dockerfile in each_dockerfile(facts):
        for stage in dockerfile.stages:
            pending = {}
            for instruction in stage.instructions:
                if instruction.name == "ARG":
                    for name, _default, line in argument_pairs(instruction):
                        pending[name] = line
                    continue
                if instruction.name == "ENV":
                    for name, value, line in environment_pairs(instruction):
                        if name in pending and "$" not in value and not re.search(rf"\$\{{?{re.escape(name)}\b", instruction.text):
                            yield Finding(CODE, "argument-overridden", path, line,
                                          f"ENV {name} replaces the build argument of line {pending[name]}: --build-arg "
                                          f"{name} has no effect", f"write ENV {name}=${{{name}}}", [(path, pending[name])])
                if instruction.name == "RUN":
                    pending.clear()   # an ARG is in the environment of every program the RUN starts
                text = " ".join([instruction.text, *(value or "" for _flag, value in instruction.flags)])
                for name in [name for name in pending if re.search(rf"\b{re.escape(name)}\b", text)]:
                    del pending[name]


# -- the whole context in the image ------------------------------------------------------------------------------------

def final_stages(facts, path, dockerfile):
    """The stages that become an image: the last one and the targets the project builds."""
    stages = {dockerfile.stages[-1].index: dockerfile.stages[-1]}
    for build in facts.builds_of(path):
        stage = dockerfile.stage(build.target) if build.target else None
        if stage is not None:
            stages[stage.index] = stage
    return list(stages.values())


def check_whole_context(facts):
    """COPY . . into the final image from a folder with .git or a local .env that .dockerignore does not keep out."""
    project = facts.project
    for path, dockerfile in each_dockerfile(facts):
        shipped = {part.index: part for stage in final_stages(facts, path, dockerfile) for part in dockerfile.chain(stage)}
        contexts = known_contexts(facts, path)
        if len(contexts) != 1:
            continue
        context = contexts[0]
        ignore_path = ignore_file(project, path, context)
        ignore = project.dockerignore(ignore_path) if ignore_path else None
        seen = False
        for stage in shipped.values():
            for instruction in stage.of("COPY", "ADD") if not seen else ():
                sources = copied_sources(dockerfile, instruction)
                whole = next((line for line, source in sources if source == "."), None)
                if whole is None or instruction.flag("exclude") is not None:
                    continue
                shipped_names = []
                env_path = join(context, ".env")
                if not project.is_file(env_path) and project.is_ignored(env_path) and names_env_file(project, context):
                    if ignore is None or not ignore.excludes(".env"):
                        shipped_names.append(".env")
                if context == "" and (ignore is None or not ignore.excludes(".git/config")):
                    shipped_names.append(".git")
                if ".env" not in shipped_names:
                    continue
                names = " and ".join(shipped_names)
                reason = f"{ignore_path} does not name it" if ignore_path else "there is no .dockerignore"
                seen = True
                yield Finding(CODE, "secrets-in-image", path, whole,
                              f"COPY . takes {names} of the machine that builds into the image: git ignores .env, but {reason}",
                              f"add {' and '.join(shipped_names)} to {ignore_path or join(context, '.dockerignore')}",
                              [(ignore_path, 1)] if ignore_path else [])


def names_env_file(project, context):
    """The project works with a .env file in this folder: an example of it or a compose file that reads it."""
    prefix = context + "/" if context else ""
    return any(path.startswith(prefix) and "/" not in path[len(prefix):] for path in project.of_kind("env"))


# -- order of layers ---------------------------------------------------------------------------------------------------

def requirement_files(texts):
    """The files of -r x, -rx, --requirement x and --requirement=x."""
    found = [following for text, following in zip(texts, texts[1:]) if text in ("-r", "--requirement")]
    return found + [match.group(1) for match in (re.fullmatch(r"(?:--requirement=|-r)([^-=].*)", text) for text in texts) if match]


def installs_no_project(facts, path, manager):
    """pyproject.toml says that the project is no package: the install takes its dependencies only.

    https://docs.astral.sh/uv/concepts/projects/config/: without a build system uv does not install the project itself.
    https://python-poetry.org/docs/basic-usage/: package-mode = false.
    """
    project = facts.project
    for context in known_contexts(facts, path) or possible_contexts(facts, path):
        manifest = join(context, "pyproject.toml")
        if not project.is_file(manifest):
            continue
        document = project.toml(manifest)
        if document is None or re.search(r"\b(?:path|directory|url)\s*=\s*[\"'](?!https?:)|\bworkspace\b", project.text(manifest) or ""):
            return False   # a part of the repository is a dependency
        if manager == "poetry":
            mode = document.path("tool", "poetry", "package-mode")
            return mode is not None and mode.text == "false"
        mode = document.path("tool", "uv", "package")
        return document.get("build-system") is None if mode is None else mode.text == "false"
    return False


NODE_PACKAGE_MANAGERS = frozenset(("npm", "yarn", "pnpm", "bun"))


def installed_by(command, installs_no_project=lambda manager: False):
    """The package manager when the command installs the dependencies a manifest lists, else ""."""
    texts = [text for text in command.texts() if text]
    if texts[:1] in (["python"], ["python3"]) and texts[1:2] == ["-m"]:
        texts = texts[2:]
    name = posixpath.basename(texts[0]) if texts else ""
    rest = [text for text in texts[1:] if not text.startswith("-")]
    if "--offline" in texts or not rest and any(text in ("--version", "-v", "-V", "--help") for text in texts[1:]):
        return ""   # an install from a store that an earlier layer has filled, or none at all
    if name not in INSTALL_COMMANDS or (rest[0] if rest else "") not in INSTALL_COMMANDS[name]:
        return ""
    if name in ("pip", "pip3"):
        files = requirement_files(texts)
        has_project = any(re.match(r"\.(?:/|\[|\Z)", text) for text in rest[1:])
        return "pip" if files and not has_project else ""
    if name in ("poetry", "uv"):
        options = " ".join(texts)
        needs_source = not re.search(r"--no-root|--only-group|--no-install-project|--no-install-workspace", options)
        return "" if needs_source and not installs_no_project(name) else name
    if name in NODE_PACKAGE_MANAGERS and len(rest) > 1:
        return ""   # installs a named package
    if name == "go" and rest[1:2] != ["download"]:
        return ""
    return name


SIDE_FILE = re.compile(r"sample|example|overrid|(?<![a-z])(?:dev|debug|local|tests?)(?![a-z])", re.IGNORECASE)


def started_with_init(facts):
    """Dockerfiles every compose service of which has init: true; an override or a sample is not how the image runs."""
    with_init = {}
    for service in facts.services():
        if service.node.get("build") is not None and not SIDE_FILE.search(service.path):
            parts = [part for part in [service, *facts.other_parts(service)] if not SIDE_FILE.search(part.path)]
            with_init[service.path, service.node.get("build").line] = any(
                part.node.get("init") is not None and part.node.get("init").is_true for part in parts)
    users = {}
    for build in facts.builds():
        if build.source == "compose" and (build.path, build.line) in with_init:
            users.setdefault(build.dockerfile, []).append(with_init[build.path, build.line])
    return {dockerfile for dockerfile, found in users.items() if all(found)}


def action_images(facts):
    """Dockerfiles of actions (runs: using: docker): the container does one job and ends."""
    found = set()
    for path in facts.project.of_kind("action"):
        runs = facts.project.yaml_document(path).get("runs")
        if runs.scalar("using") == "docker":
            found.add(join(path.rpartition("/")[0], runs.scalar("image")))
    return found


INSTALLED_FOLDER = re.compile(r"\bnode_modules\b|\.venv\b|\bvenv\b|\bsite-packages\b|\bvendor\b")


# ./libs/x, libs/x, vendor/x.whl, -e ., x @ file:///app/libs/x
LOCAL_REQUIREMENT = re.compile(r"^\s*(?:-e\s*|--editable[ =]\s*)?(?:\.{1,2}(?:/|\[|\s|\Z)|file:|[\w.-]+(?:\[[^\]]*\])?\s*@\s*file:"
                               r"|(?!-|[\w.+-]+://)[\w.-]+(?:/[\w.-]+)+/?\s*(?:#.*)?$|[\w.+-]+\.whl\b)", re.MULTILINE)
LOCAL_PACKAGE = re.compile(r"\"(?:file|link|portal):(?![^\"]*\.t(?:ar\.)?gz\")")   # one packed file can be copied before the source


def needs_source(facts, path, command):
    """The manifest names folders of the project itself, or nearly nothing else gets into the context."""
    project = facts.project
    contexts = known_contexts(facts, path) or possible_contexts(facts, path)
    known = known_contexts(facts, path) or (contexts if len(contexts) == 1 else [])   # a Dockerfile in the root is built from the root
    given = requirement_files(command.texts()) or ["package.json"]
    names = [posixpath.basename(text) for text in given]
    pattern = LOCAL_PACKAGE if names == ["package.json"] else LOCAL_REQUIREMENT
    manifests = [file_path for text in given for file_path in read_manifests(project, contexts, text)]
    if any(pattern.search(project.text(file_path) or "") for file_path in manifests):
        return True
    for context in known:
        ignore_path = ignore_file(project, path, context)
        ignore = project.dockerignore(ignore_path) if ignore_path else None
        prefix = context + "/" if context else ""
        shipped = [file_path for file_path in project.under(context) if file_path != path
                   and not (ignore is not None and ignore.excludes(file_path[len(prefix):]))]
        if any(posixpath.basename(file_path) not in names and not MANIFEST_NAME.search(file_path) for file_path in shipped):
            return False
    return bool(known)


def read_manifests(project, contexts, text):
    """The file the install reads, from the nearest context that has it, and the packages of its workspace."""
    for context in contexts:
        for name in (text.removeprefix("./"), posixpath.basename(text)):
            path = join(context, name)
            if path and project.is_file(path):
                is_workspace = name == "package.json" and ("\"workspaces\"" in (project.text(path) or "")
                                                           or project.is_file(join(context, "pnpm-workspace.yaml")))
                if is_workspace:
                    return [other for other in project.under(context) if posixpath.basename(other) == name]
                return with_included(project, path)
    return []


def with_included(project, path):
    """The requirements file and the files its -r and -c lines name."""
    found = [path]
    for one in found:
        folder = one.rpartition("/")[0]
        for name in re.findall(r"^\s*(?:-r|-c|--requirement|--constraint)[ =]*(\S+)", project.text(one) or "", re.MULTILINE):
            other = join(folder, name)
            if other and other not in found and project.is_file(other):
                found.append(other)
    return found


MANIFEST_NAME = re.compile(r"(?:\A|/)(?:requirements[\w.-]*|constraints[\w.-]*|package(?:-lock)?\.json|\.?[\w.-]*lock[\w.-]*|pyproject\.toml|\.dockerignore"
                           r"|\.git\w+|Dockerfile[\w.-]*|README[\w.-]*|\.npmrc)\Z")


def check_dependencies_after_source(facts):
    """COPY . . before the dependency install: every change of the source installs everything again."""
    for path, dockerfile in each_dockerfile(facts):
        if path.startswith(".") and not path.startswith(".devcontainer/") and not any(
                build.source == "compose" for build in facts.builds_of(path)):
            continue   # an image of the CI is built on a clean machine, no layer is there to use again
        for stage in dockerfile.stages:
            whole = None
            installed = set()
            for instruction in stage.instructions:
                if instruction.name in ("COPY", "ADD") and whole is None:
                    whole = next((line for line, source in copied_sources(dockerfile, instruction) if source == "."), None)
                    if instruction.flag("from") is not None and INSTALLED_FOLDER.search(instruction.text):
                        break   # another stage has installed them
                if instruction.name != "RUN" or not is_unix_shell(dockerfile, instruction):
                    continue
                if any(name == "mount" and "type=cache" in value for name, value in instruction.flags):
                    continue   # the packages stay on the machine that builds
                script = instruction.script()
                for command in script.commands if script is not None else ():
                    if command.texts()[:2] == ["pnpm", "fetch"]:
                        installed.add("pnpm")   # it fills the store from the lock file alone
                    manager = installed_by(command, lambda name, path=path: installs_no_project(facts, path, name))
                    if not manager:
                        continue
                    if whole is not None and manager not in installed and not needs_source(facts, path, command):
                        sub_rule = "node-install-after-source" if manager in NODE_PACKAGE_MANAGERS else "install-after-source"
                        yield Finding(CODE, sub_rule, path, command.line,
                                      f"{manager} installs the dependencies after COPY . (line {whole}): each change of "
                                      "any file installs them again",
                                      "copy the manifest and the lock file first, install, then copy the source",
                                      [(path, whole)])
                    installed.add(manager)


# -- signals -----------------------------------------------------------------------------------------------------------

def repository_script(facts, path, dockerfile, stage, program):
    """The shell file of the repository that the image runs under this name, None when it is not known."""
    name = posixpath.basename(program)
    if not name or not re.search(r"\.(?:sh|bash)\Z|entrypoint|start|run|boot", name):
        return None
    contexts = known_contexts(facts, path) or possible_contexts(facts, path)
    found = []
    for part in dockerfile.chain(stage):
        for instruction in part.of("COPY", "ADD"):
            words = instruction.arguments or [text for _line, text, _raw in instruction.words()]
            target = expand(words[-1], dockerfile.variables(stage)) if words else ""
            for _line, source in copied_sources(dockerfile, instruction):
                for context in contexts:
                    for file_path in context_files(facts.project, context, source) or ():
                        if posixpath.basename(target) == name and posixpath.basename(source) != name:
                            candidate = file_path if len(context_files(facts.project, context, source)) == 1 else None
                        else:
                            candidate = file_path if posixpath.basename(file_path) == name else None
                        if candidate and candidate not in found:
                            found.append(candidate)
    return found[0] if len(found) == 1 else None


# node scripts/report.js is a job that ends, not a server
SERVER_FILE = re.compile(r"(?:\A|[/._-])(?:server|main|index|app|run|start|www|api|backend|web|bot|worker)(?:\.\w+)*\Z", re.IGNORECASE)


# the last program of a container is its main process, except when its name says that it does one thing and ends
JOB_FILE = re.compile(r"(?:\A|/)(?:scripts?|jobs?|tasks?|tools|cron)/|(?:\A|[/._-])(?:report|migrat\w*|seed\w*|import|export|build|generate|sync"
                      r"|check|test|setup|init|clean\w*|deploy|install|backup|healthcheck|cli)(?:[._-]\w+)*\Z", re.IGNORECASE)
NODE_OPTIONS_WITH_VALUE = frozenset(("-r", "--require", "--import", "--loader", "--experimental-loader", "--env-file", "-C", "--conditions"))


def node_program(texts):
    """The file node runs, "" when it runs a text or nothing."""
    position = 1
    while position < len(texts) and texts[position].startswith("-"):
        if re.match(r"-[epv]\Z|--(?:eval|print|version|check|test|help)\b", texts[position]):
            return ""
        position += 2 if texts[position] in NODE_OPTIONS_WITH_VALUE else 1
    return texts[position] if position < len(texts) else ""


def is_server(command):
    texts = command.texts()
    name = posixpath.basename(texts[0]) if texts else ""
    if name in ("python", "python3") or name.endswith("manage.py"):
        rest = " ".join(texts)
        program = next((text for text in texts[1:] if text not in ("-u", "-O", "-OO", "-B")), "")
        if program.endswith(".py") and SERVER_FILE.search(program) and not JOB_FILE.search(program) and "--help" not in texts:
            return True
        return bool(re.search(r"manage\.py (?:runserver|run_gunicorn)|-m (?:gunicorn|uvicorn|daphne|hypercorn|granian|celery"
                              r"|flask|http\.server)\b", rest))
    if name in ("uv", "poetry", "pipenv") and texts[1:2] == ["run"]:
        return any(posixpath.basename(text) in SERVER_COMMANDS for text in texts[2:4])
    if name == "celery":
        return any(text in ("worker", "beat", "flower") for text in texts)
    if name == "flask":
        return "run" in texts
    if name == "nginx":
        return any("daemon off" in text for text in texts)
    if name == "node":
        program = node_program(texts)
        return bool(program) and not JOB_FILE.search(program)
    if name == "gunicorn" or name in SERVER_COMMANDS:
        return not any(text in ("--version", "--daemon", "-D", "--help", "-t", "--check-config") for text in texts)
    return False


def check_entrypoint_signals(facts):
    """The entrypoint script starts the server without exec: the shell stays PID 1 and does not pass SIGTERM on."""
    reported = set()
    skipped = started_with_init(facts) | action_images(facts)
    for path, dockerfile in each_dockerfile(facts):
        if path in skipped:
            continue
        for stage in final_stages(facts, path, dockerfile):
            commands = [i for part in reversed(dockerfile.chain(stage)) for i in part.of("ENTRYPOINT", "CMD")]
            entrypoint = next((i for i in reversed(commands) if i.name == "ENTRYPOINT"), None)
            command = next((i for i in reversed(commands) if i.name == "CMD"), None)
            main = entrypoint or command
            words = started_words(main) if main is not None else []
            if not words:
                continue
            if posixpath.basename(words[0]) in ("tini", "docker-init", "dumb-init", "catatonit", "init", "s6-svscan"):
                continue   # it passes the signal on, and the container ends with the shell
            if words and posixpath.basename(words[0]) in SHELL_NAMES:
                words = words[1:]
                if words and words[0].startswith("-") and "c" in words[0]:
                    base = dockerfile.base_image(stage)[0]
                    if posixpath.basename(main.arguments[0]) == "sh" and is_official(base) and image_name(base) not in BASH_AS_SH:
                        yield from inline_script_findings(path, main, words[1] if len(words) > 1 else "")
                    continue
            script_path = repository_script(facts, path, dockerfile, stage, words[0]) if words else None
            if script_path is None or script_path in reported:
                continue
            script = facts.shell_file(script_path)
            if script is None or not script.is_complete or not script.commands:
                continue
            reported.add(script_path)
            last = last_server(script)
            if last is not None:
                yield Finding(CODE, "server-without-exec", script_path, last.line,
                              f"the image starts this script ({path} line {main.line}) and the server runs as a child of "
                              "the shell: docker stop sends SIGTERM to the shell only, the server is killed after the "
                              "timeout", "start it with exec", [(path, main.line)])


def started_words(instruction):
    """The words of CMD and ENTRYPOINT; of the shell form only when it is one command that starts a script."""
    if instruction.arguments:
        return list(instruction.arguments)
    script = instruction.script()
    if script is None or len(script.commands) != 1 or not all(word.static for word in script.commands[0].words):
        return []
    words = script.commands[0].texts()
    words = words[1:] if words[:1] == ["exec"] else words
    is_script = words and (words[0].endswith((".sh", ".bash")) or posixpath.basename(words[0]) in SHELL_NAMES and not words[1:2] == ["-c"])
    return words if is_script else []


def last_server(script):
    """The command a script ends with when it is a server in the foreground without exec, else None."""
    if any(command.name in ("trap", "wait") for command in script.commands):
        return None
    top = [command for command in script.commands if not command.inside("substitution", "function")]
    last = top[-1] if top else None
    if last is None or last.after == "&" or last.before == "|" or last.after == "|":
        return None
    if last.blocks and any(block.kind in ("while", "until", "for") for block in last.blocks):
        return None
    return last if is_server(last) or last.texts() == ["$@"] else None


def inline_script_findings(path, instruction, text):
    script = read_shell(text, instruction.line)
    last = last_server(script)
    if last is not None and len(script.commands) > 1:
        yield Finding(CODE, "server-without-exec", path, instruction.line,
                      f"sh -c runs the server {last.words[0].text} as its child: docker stop sends SIGTERM to the shell only, "
                      "the server is killed after the timeout", f"write exec before {last.words[0].text}")


# -- downloads ---------------------------------------------------------------------------------------------------------

def download_target(command):
    """(address, file the download is written to or "" for the output) of curl and wget with a fixed address."""
    texts = command.texts()
    name = posixpath.basename(texts[0]) if texts else ""
    if name not in ("curl", "wget"):
        return None
    address = next((word.raw.strip("'\"") for word in command.words[1:] if re.match(r"['\"]?https?://", word.raw)), None)
    if address is None or re.match(r"https?://(?:localhost|127\.)", address):
        return None
    base = re.split(r"[?#]", address)[0].rsplit("/", 1)[-1]
    target = "" if name == "curl" else base
    for position, text in enumerate(texts[1:], 1):
        following = texts[position + 1] if position + 1 < len(texts) else ""
        if name == "curl" and (text == "--output" or re.fullmatch(r"-[a-zA-Z]*o", text)):
            target = following
        elif name == "curl" and re.fullmatch(r"-[a-zA-Z]*O[a-zA-Z]*|--remote-name", text):
            target = base
        elif name == "wget" and (text == "--output-document" or re.fullmatch(r"-[a-zA-Z]*O", text)):
            target = "" if following == "-" else following
        elif name == "wget" and re.fullmatch(r"-[a-zA-Z]*O.+", text):
            target = "" if text.endswith("-") else text.partition("O")[2]
    for operator, word in command.redirects:
        if operator in (">", ">>") and not target:
            target = word.text
    return address, target


def check_unverified_downloads(facts):
    """RUN that downloads a program or an archive and installs it, and nothing compares a checksum or a signature."""
    for path, dockerfile in each_dockerfile(facts):
        for stage in dockerfile.stages:
            texts = [i.text + " ".join(line for h in i.heredocs for line in h.lines) for i in stage.of("RUN", "ADD")]
            if any(VERIFIERS.search(text) for text in texts):
                continue
            for instruction in stage.of("RUN"):
                script = instruction.script() if is_unix_shell(dockerfile, instruction) else None
                if script is None:
                    continue
                yield from downloads_of_script(path, script)


def downloads_of_script(path, script):
    commands = script.commands
    for position, command in enumerate(commands):
        download = download_target(command)
        if download is None:
            continue
        address, target = download
        used_by = None
        if target:
            name = posixpath.basename(target)
            for later in commands[position + 1:]:
                texts = later.texts()
                if name and any(name in text for text in texts[1:]) and (
                        posixpath.basename(texts[0]) in ARCHIVE_COMMANDS
                        or (texts[0] == "chmod" and re.search(r"\+x|[1357][0-7]{2}\b|\b0?7", " ".join(texts[1:-1] or texts)))
                        or posixpath.basename(texts[0]) in ("sh", "bash", "python", "python3")
                        or (texts[0] in ("apt-get", "apt", "yum", "dnf", "apk") and "install" in " ".join(texts))):
                    used_by = later
                    break
        elif command.after == "|" and position + 1 < len(commands):
            following = commands[position + 1]
            if following.name in ("tar", "bsdtar", "gunzip", "xz", "unzip"):
                used_by = following
        if used_by is not None:
            yield Finding(CODE, "download-not-verified", path, command.line,
                          f"{command.name} takes {address[:90]} and {posixpath.basename(used_by.words[0].text)} installs it "
                          "without a checksum: a changed or broken file gets into the image",
                          "compare it with a sha256sum written here, or use ADD --checksum")
            return


# -- compose, CI and scripts that build the file -----------------------------------------------------------------------

def check_build_references(facts):
    """A build that names a Dockerfile, a context, a stage or an argument the repository does not have."""
    project = facts.project
    shown = set()
    for build in facts.builds():
        if build.context is None and build.dockerfile is None:
            continue
        if build.is_partial and not project.is_file(build.dockerfile or ""):
            continue
        if build.source != "command" and build.context is not None and not project.may_exist(build.context):
            yield Finding(CODE, "build-context-missing", build.path, build.context_line,
                          f"the build context {build.written_context} does not exist in the repository",
                          "name the folder that holds the sources")
            continue
        if build.dockerfile is None:
            continue
        if not project.is_file(build.dockerfile):
            small = re.sub(r"Dockerfile\Z", "dockerfile", build.dockerfile)   # BuildKit takes this name too
            if build.source != "command" and not project.may_exist(build.dockerfile) and not project.is_file(small) \
                    and not facts.may_be_made(build.dockerfile):
                written = build.written_dockerfile or "Dockerfile"
                yield Finding(CODE, "dockerfile-missing", build.path, build.dockerfile_line,
                              f"the build reads {written}, there is no {build.dockerfile} in the repository",
                              "name the Dockerfile that exists")
            continue
        dockerfile = project.dockerfile(build.dockerfile)
        if dockerfile is None:
            continue
        if build.target and dockerfile.stage(build.target) is None:
            names = ", ".join(stage.name for stage in dockerfile.stages if stage.name) or "no named stage"
            yield Finding(CODE, "target-missing", build.path, build.target_line,
                          f"the target {build.target} is not a stage of {build.dockerfile} ({names})",
                          "name a stage of the Dockerfile", [(build.dockerfile, dockerfile.stages[0].line)])
        declared = set(dockerfile.global_arguments)
        for stage in dockerfile.stages:
            declared.update(stage.declared_arguments())
        received = given_at_start(facts, build)
        unknown = [(line, name) for name, line in build.arguments.items()
                   if name not in declared and name not in received and not is_builtin_argument(name) and (build.path, name) not in shown]
        shown.update((build.path, name) for _line, name in unknown)   # one place per file is enough for one argument
        if unknown:
            names = ", ".join(name for _line, name in sorted(unknown))
            yield Finding(CODE, "build-argument-unknown", build.path, min(unknown)[0],
                          f"{build.dockerfile} has no ARG {names}: the values given here are dropped",
                          "add the ARG to the stage that needs it, or remove the argument",
                          [(build.dockerfile, dockerfile.stages[0].line)])


BUILDS = re.compile(r"\b(?:build|compile|collectstatic|generate|bundle|webpack|vite|tsc)\b")


def given_at_start(facts, build):
    """The variables compose gives the container of this build: the value of the argument arrives there all the same.

    Not when the image builds something: the build needed the value.
    """
    dockerfile = facts.project.dockerfile(build.dockerfile)
    if any(BUILDS.search(instruction.text) for stage in dockerfile.stages for instruction in stage.of("RUN")):
        return set()
    return {name for service in facts.services() if build.source == "compose" and service.path == build.path
            and service.node.get("build") is not None and service.node.get("build").line == build.line
            for part in (service, *facts.other_parts(service)) for name in part.environment()}


def is_builtin_argument(name):
    """Arguments Docker knows without an ARG, https://docs.docker.com/reference/dockerfile/#predefined-args, and two that name
    no value of the image: the switch of the builder and the proxy people add to the known group."""
    return (name in PLATFORM_ARGUMENTS or name.startswith("BUILDKIT_") or name in ("SOURCE_DATE_EPOCH", "DOCKER_BUILDKIT")
            or name.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY", "SOCKS_PROXY"))
