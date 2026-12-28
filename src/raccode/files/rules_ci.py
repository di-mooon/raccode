"""Rules of files/api.py about CI: names, paths and values of a pipeline against its other steps and the repository.
Python 3.10+, needs PyYAML."""
import posixpath
import re

from raccode.files.docker import character_class, ignore_pattern as glob_pattern
from raccode.files.facts import commands_in_folders
from raccode.files.ports import ENVIRONMENT_NAME
from raccode.files.project import ANY_NAME, Finding, join
from raccode.files.shell import STOPS_WITHOUT_IT, names_set_by_command, read_shell, variables_in

CODE = "CI_PIPELINE"
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}", re.DOTALL)
STEP_OUTPUT = re.compile(r"\bsteps\.([\w-]+)\.outputs\.([\w-]+)")
HASH_FILES = re.compile(r"\bhashFiles\(([^()]*)\)")
RUNNER_VARIABLE = re.compile(r"\A(?:GITHUB_|RUNNER_|ACTIONS_|INPUT_|CI\Z|HOME\Z|PATH\Z|PWD\Z|USER\Z|SHELL\Z|HOSTNAME\Z|LANG\Z|TMPDIR\Z"
                             r"|OSTYPE\Z|RANDOM\Z|SECONDS\Z|LINENO\Z|UID\Z|IFS\Z|EUID\Z|REPLY\Z|BASH|PIPESTATUS\Z|OLDPWD\Z)")
# https://docs.github.com/actions/reference/events-that-trigger-workflows: the events that have the property
PULL_REQUEST_EVENTS = frozenset(("pull_request", "pull_request_target"))
CONTEXT_EVENTS = (
    (re.compile(r"\bgithub\.(?:head_ref|base_ref)\b"), PULL_REQUEST_EVENTS),
    (re.compile(r"\bgithub\.event\.pull_request\b"),
     PULL_REQUEST_EVENTS | {"pull_request_review", "pull_request_review_comment"}),
    (re.compile(r"\bgithub\.event\.release\b"), frozenset(("release",))),
    (re.compile(r"\bgithub\.event\.issue\b"), frozenset(("issues", "issue_comment"))),
    (re.compile(r"\bgithub\.event\.comment\b"), frozenset((
        "issue_comment", "pull_request_review_comment", "commit_comment", "discussion_comment"))),
    (re.compile(r"\bgithub\.event\.workflow_run\b"), frozenset(("workflow_run",))),
    (re.compile(r"\bgithub\.event\.client_payload\b"), frozenset(("repository_dispatch",))),
    (re.compile(r"\bgithub\.event\.inputs\b"), frozenset(("workflow_dispatch",))),
    (re.compile(r"\bgithub\.event\.(?:head_commit|commits)\b"), frozenset(("push",))),
    (re.compile(r"\bgithub\.event\.merge_group\b"), frozenset(("merge_group",))),
)
FILE_INPUTS = ("cache-dependency-path", "python-version-file", "node-version-file", "go-version-file", "java-version-file",
               "ruby-version-file", "dotnet-version-file")
INTERPRETERS = frozenset(("python", "python3", "node", "bash", "sh", "ruby", "tsx", "ts-node"))
NODE_MANAGERS = ("npm", "pnpm", "yarn", "bun")


def rules():
    return (check_artifacts, check_step_outputs, check_lost_variables, check_dead_patterns, check_file_inputs,
            check_unused_inputs, check_empty_contexts, check_concurrency_group, check_missing_paths,
            check_missing_scripts, check_shallow_globs, check_gitlab_patterns)


def workflows(facts):
    for path in facts.project.of_kind("workflow"):
        document = facts.project.yaml_document(path)
        if document is not None:
            yield path, document


def jobs_of(facts, path):
    return [job for job in facts.jobs() if job.path == path]


def triggers(document):
    """{event: node or None} of on:."""
    node = document.get("on")
    if node is None:
        return {}
    if node.is_mapping:
        return {key.text: value for key, value in node.pairs()}
    return dict.fromkeys(node.strings())


def texts_below(node):
    """(line, text) of every scalar below the node; a block scalar gives each of its lines."""
    for one in node.walk():
        if one.is_scalar and one.text:
            if one.text_lines:
                yield from one.text_lines
            else:
                yield one.line, one.text


def as_pattern(text):
    """A name with expressions as a regular expression: build-${{ matrix.os }} matches build-linux."""
    parts = EXPRESSION.split(text)
    return re.compile("".join(".*" if index % 2 else re.escape(part) for index, part in enumerate(parts)), re.DOTALL)


# -- artifacts ---------------------------------------------------------------------------------------------------------

def uses_action(step, name):
    return re.match(rf"{re.escape(name)}(?:/merge)?@", step.uses) is not None


def needed_jobs(job, by_name):
    """The names of all jobs this one waits for, through the others too."""
    found = set()
    waiting = [job]
    while waiting:
        node = waiting.pop().node.get("needs")
        for name in node.strings() if node is not None else ():
            if name not in found:
                found.add(name)
                if name in by_name:
                    waiting.append(by_name[name])
    return found


def check_artifacts(facts):
    """download-artifact of a name nothing in the run uploads, or of a job it does not wait for."""
    for path, _document in workflows(facts):
        jobs = jobs_of(facts, path)
        by_name = {job.name: job for job in jobs}
        uploads = []
        is_closed = True   # every upload of the run is in this file
        for job in jobs:
            is_closed = is_closed and not job.node.scalar("uses")
            for step in job.steps:
                given = step.node.get("with")
                if uses_action(step, "actions/upload-artifact"):
                    uploads.append((job, given.scalar("name", "artifact") if given is not None else "artifact", step.line))
                elif step.uses.startswith("./") or re.search(r"artifact|build|package|release", step.uses):
                    is_closed = is_closed and uses_action(step, "actions/download-artifact")
        if not uploads or "workflow_call" in triggers(_document):
            continue
        for job in jobs:
            for step in job.steps:
                given = step.node.get("with")
                if not uses_action(step, "actions/download-artifact") or given is None or any(
                        given.get(key) is not None for key in ("run-id", "repository", "github-token")):
                    continue
                name = given.scalar("name")
                if not name or EXPRESSION.search(name):
                    continue
                makers = [(maker, line) for maker, uploaded, line in uploads if as_pattern(uploaded).fullmatch(name)]
                line = given.key_node("name").line
                if not makers:
                    if is_closed:
                        names = ", ".join(sorted({uploaded for _job, uploaded, _line in uploads})[:6])
                        yield Finding(CODE, "artifact-unknown", path, line,
                                      f"the job {job.name} downloads the artifact {name}, no job of this workflow uploads it "
                                      f"(they upload {names})", "use the name of the upload", [(path, uploads[0][2])])
                elif not any(maker is job or maker.name in needed_jobs(job, by_name) for maker, _line in makers):
                    maker, maker_line = makers[0]
                    yield Finding(CODE, "artifact-without-needs", path, line,
                                  f"the job {job.name} downloads the artifact {name} of the job {maker.name} and does not "
                                  "wait for it: the download runs before the upload", f"add {maker.name} to needs",
                                  [(path, maker_line)])


# -- outputs and variables between steps -------------------------------------------------------------------------------

WRITER_GREP = r"GITHUB_OUTPUT|::set-output|core\.set_?[oO]utput|@actions/core"
SCRIPT_MASKS = ("*.sh", "*.bash", "*.py", "*.js", "*.mjs", "*.cjs", "*.ts", "*.rb", "*akefile", "*.mk", "*package.json", "*ustfile", "*askfile.y*ml")


def output_writers(facts):
    """The programs of the repository that write step outputs, and the ones that name such a program."""
    def read():
        found = {path for path in facts.project.git("grep", "-lE", "--untracked", "-e", WRITER_GREP).splitlines()
                 if not path.startswith(".github/workflows/")}
        for _level in range(3):
            names = {posixpath.basename(path) for path in found}
            if not names or len(names) > 40:
                break
            more = set(facts.project.git("grep", "-lwF", "--untracked", *(word for name in sorted(names) for word in ("-e", name)),
                                         "--", *SCRIPT_MASKS).splitlines())
            if more <= found:
                break
            found |= more
        return found
    return facts.once("output_writers", read)


# npx semantic-release, uv run release: a program of a package can know the file of the outputs. uv sync and poetry version do not
PACKAGE_RUNNER = re.compile(r"(?:npx|bunx|uvx|pipx run|(?:uv|poetry|pdm|hatch|pipenv|rye) (?:\S+ )*?run|uv tool run|(?:pnpm|yarn|bun) (?:dlx|exec|x)|npm exec)\s")


def runs_a_writer(facts, step):
    """The step starts a program that writes step outputs, or one that is not in the repository under this name."""
    writers = output_writers(facts)
    names = {posixpath.basename(path) for path in writers}
    modules = {re.sub(r"(?:/__main__)?\.py\Z", "", path).replace("/", ".") for path in writers if path.endswith(".py")}
    for command in step.script.commands:
        if command.inside("substitution"):
            continue   # version=$(npx semver ...) prints a value, the echo around it writes the output
        texts = command.texts()
        if PACKAGE_RUNNER.match(" ".join(texts) + " ") or any(re.match(r"--?github\b|--gha\b", text) for text in texts):
            return True
        if "-m" in texts and any(text in modules or any(module.endswith("." + text) for module in modules) for text in texts):
            return True
        if command.name in ("make", "just", "task", *NODE_MANAGERS):
            if any(re.search(r"(?:akefile|\.mk|package\.json|ustfile|askfile\.ya?ml)\Z", path) for path in writers):
                return True
        for word in command.words:
            name = posixpath.basename(word.text)   # a cd before it can change the folder
            if name in names or word is command.words[0] and word.text.startswith(("./", "../")) and not any(
                    posixpath.basename(path) == name for path in facts.project.files):
                return True
    return False


def written_outputs(script):
    """The names a run step writes to GITHUB_OUTPUT, in small letters; None when a program or a variable makes them."""
    names = set()
    is_writer = False
    for command in script.commands:
        is_output = any(">" in operator and "GITHUB_OUTPUT" in word.raw for operator, word in command.redirects) or (
            command.name == "tee" and any("GITHUB_OUTPUT" in word.raw for word in command.arguments))
        if not is_output:
            if any("set-output" in word.raw for word in command.words):
                return None
            if any("GITHUB_OUTPUT" in word.raw for word in command.words):
                return None   # the file goes to a program
            continue
        is_writer = True
        if command.name not in ("echo", "printf"):
            return None
        words = [word for word in command.arguments if not re.fullmatch(r"-[neE]+", word.text)]
        text = " ".join(word.text for word in words)
        # one command can write several lines, as line ends or as \\n
        found = re.findall(r"(?:\A|\\n|\n)[ \t]*([A-Za-z_][\w-]*)(?:=|<<)", text)
        names.update(name.lower() for name in found)
        if not words or not found and not words[0].static or re.search(r"(?:\A|\\n|\n)[ \t]*(?:%|\$)", text):
            return None   # a name comes from a value
    return names if is_writer else None


# commands that never write step outputs on their own
SILENT_COMMANDS = frozenset((
    "awk", "basename", "cat", "cd", "chmod", "cp", "curl", "cut", "date", "dirname", "echo", "exit", "export", "git", "grep",
    "head", "jq", "ls", "mkdir", "mv", "printf", "pwd", "read", "rm", "sed", "set", "sleep", "sort", "tail", "tar", "test", "[", "[[", "touch",
    "tr", "true", "uname", "uniq", "wc", "wget"))


def writes_no_output(script):
    """The step has only plain commands, and none of them names the file of the outputs."""
    return script.is_complete and bool(script.commands) and not re.search(r"GITHUB_OUTPUT|set-output|github\.output", script.text) and all(
        command.name in SILENT_COMMANDS or not command.words for command in script.commands)


def is_unread_output(facts, job, line):
    """The line only passes the value to an output of the job, and no other job reads that output."""
    outputs = job.node.get("outputs")
    name = next((key.text for key, value in outputs.pairs() if value.line == line), "") if outputs is not None and job.name != "action" else ""
    return bool(name) and "workflow_call" not in triggers(job.document) and re.search(
        rf"needs\.[\w-]+\.outputs\.{re.escape(name)}(?![\w-])", facts.project.text(job.path) or "") is None


def check_step_outputs(facts):
    """steps.ID.outputs.NAME where the step ID writes other outputs and never NAME."""
    for job in facts.jobs():
        if job.system != "github":
            continue
        by_identifier = {step.identifier: step for step in job.steps if step.identifier}
        seen = set()
        for line, text in texts_below(job.node if job.name != "action" else job.document):
            for identifier, name in STEP_OUTPUT.findall(text):
                step = by_identifier.get(identifier)
                if step is None or step.script is None or (identifier, name) in seen:
                    continue
                seen.add((identifier, name))
                written = written_outputs(step.script)
                if written is None and writes_no_output(step.script) and not is_unread_output(facts, job, line):
                    yield Finding(CODE, "output-never-set", job.path, line,
                                  f"steps.{identifier}.outputs.{name} is always empty: the step {identifier} (line {step.line}) "
                                  "writes nothing to GITHUB_OUTPUT", f'echo "{name}=..." >> "$GITHUB_OUTPUT"', [(job.path, step.line)])
                if not written or name.lower() in written or runs_a_writer(facts, step):
                    continue
                if is_unread_output(facts, job, line):
                    continue
                yield Finding(CODE, "output-never-set", job.path, line,
                              f"steps.{identifier}.outputs.{name} is always empty: the step {identifier} (line {step.line}) "
                              f"writes only {', '.join(sorted(written)[:6])}", "write it, or read the name it writes",
                              [(job.path, step.line)])


def environment_writers(facts, job):
    """The programs that hand variables over through GITHUB_ENV and that the job starts, itself or through a script, make
    or a package manager."""
    project = facts.project
    writers = facts.once("environment_writers", lambda: [
        path for path in project.git("grep", "-lF", "--untracked", "-e", "GITHUB_ENV", "--", *SCRIPT_MASKS).splitlines()])
    if not writers:
        return []
    text = "\n".join(step.script.text for step in job.steps if step.script is not None)
    for name, kind in ((r"\bmake\b", "makefile"), (r"\b(?:npm|pnpm|yarn|bun)\b", "package")):
        if re.search(name, text):
            text += "\n".join(project.text(path) or "" for path in project.of_kind(kind))
    names = set(re.findall(r"[\w.-]+", text))
    programs = facts.once("programs", lambda: [(posixpath.basename(path), path) for path in project.files
                                               if path.endswith((".sh", ".bash", ".py", ".js", ".mjs", ".ts"))])
    for name, path in programs:
        if name in names:
            names.update(re.findall(r"[\w.-]+", project.text(path) or ""))
    return [path for path in writers if posixpath.basename(path) in names or posixpath.splitext(posixpath.basename(path))[0] in names]


def check_lost_variables(facts):
    """A variable one run step sets and a later step reads: every step is a new shell, the variable is empty there."""
    for job in facts.jobs():
        if job.system != "github":
            continue
        written = " ".join(step.script.text for step in job.steps
                           if step.script is not None and "GITHUB_ENV" in step.script.text)
        written += " ".join(facts.project.text(path) or "" for path in environment_writers(facts, job))
        container = job.node.path("container", "env")
        given_to_container = {key.text for key, _value in container.pairs()} if container is not None else set()
        dynamic = any(step.uses.startswith("./") for step in job.steps)
        set_before = {}
        for step in job.steps:
            script = step.script
            if script is None or not script.is_complete:
                continue
            assigned = script.assigned_names() | set(step.environment) | set(job.environment) | given_to_container
            is_open = any(command.name in ("source", ".", "eval") for command in script.commands)
            for name, line in read_names(script):
                if name in assigned or name not in set_before or is_open or dynamic or RUNNER_VARIABLE.match(name) \
                        or ENVIRONMENT_NAME.search(name):
                    continue
                if re.search(rf"\b{re.escape(name)}\b", written):
                    continue
                yield Finding(CODE, "variable-of-other-step", job.path, line,
                              f"${name} is set in the step of line {set_before[name]}: each step has its own shell, here it is "
                              "empty", f'write it with echo "{name}=..." >> "$GITHUB_ENV" there', [(job.path, set_before[name])])
            for command in script.commands:
                if command.words and command.assignments and not names_set_by_command(command):
                    continue   # NAME=value program: only for this program
                names = {name for name, _value in command.assignments} | names_set_by_command(command)
                for name in names:
                    set_before.setdefault(name, command.line)


def read_names(script):
    found = {}
    for command in script.commands:
        words = list(command.words) + [value for _name, value in command.assignments]
        words += [word for _operator, word in command.redirects]
        for word in words:
            for name, operator in variables_in(word.raw):
                if not operator.startswith((":-", "-", ":=", "=", ":+", "+", ":?", "?")):
                    found.setdefault(name, word.line)
    return list(found.items())


# -- patterns that match no file ---------------------------------------------------------------------------------------

def filter_pattern(pattern):
    """on.push.paths: ? is zero or one and + is one or more of the character before, as in a regular expression.

    https://docs.github.com/actions/reference/workflow-syntax-for-github-actions#filter-pattern-cheat-sheet
    """
    parts = re.split(r"(?<=[^*/])([?+])", pattern)
    result = ""
    for index, part in enumerate(parts):
        result += part if index % 2 else glob_pattern(part)
    try:
        return re.compile(result + r"(?:/.*)?")
    except re.error:
        return None


def matches_a_file(project, pattern):
    """Some file of the repository matches a pattern of a workflow filter or of hashFiles."""
    pattern = pattern.strip().removeprefix("./").strip("/")
    quantified = filter_pattern(pattern) if re.search(r"[?+]", pattern) else None
    if quantified is not None and any(quantified.fullmatch(path) for path in project.files):
        return True
    if not re.search(r"[*?\[]", pattern):
        return project.exists(pattern)
    fixed = re.split(r"[*?\[]", pattern)[0].rpartition("/")[0]
    compiled = re.compile(glob_pattern(pattern.replace("+", "\\+") if "+" in pattern else pattern) + r"(?:/.*)?")
    return any(compiled.fullmatch(path) for path in project.under(fixed)) if project.is_folder(fixed) else False


def is_in_repository(facts, pattern):
    """The pattern matches now, or names something that appears later: git ignores it or a script makes it."""
    project = facts.project
    clean = pattern.strip().removeprefix("./").rstrip("/")
    if matches_a_file(project, clean):
        return True
    fixed = re.split(r"[*?\[]", clean)[0].rstrip("/") if re.search(r"[*?\[]", clean) else clean
    if fixed and any(fixed == module or fixed.startswith(module + "/") for module in project.submodules):
        return True
    sample = re.sub(r"\*\*/", "", clean)
    sample = re.sub(r"\*+", ANY_NAME, sample).replace("?", "x")
    return project.is_ignored(sample) or facts.may_be_made(clean, from_root=True)


def cache_keys(job):
    """(line, text) of the cache keys of a job: hashFiles in an if: asks whether a file exists."""
    for step in job.steps:
        given = step.node.get("with")
        for key in ("key", "restore-keys") if given is not None else ():
            if given.get(key) is not None:
                yield from texts_below(given.get(key))


def check_dead_patterns(facts):
    """A path filter or a hashFiles pattern that no file of the repository matches."""
    for path, document in workflows(facts):
        seen = set()
        for event, node in triggers(document).items():
            if event not in ("push", "pull_request", "pull_request_target") or node is None:
                continue
            patterns = node.get("paths")
            for item in patterns.items if patterns is not None else ():
                text = item.text
                # a pattern for a kind of file (**.webp, **/setup.py) waits for files that may come
                if not text or text in seen or text.startswith(("!", "*")) or EXPRESSION.search(text):
                    continue
                seen.add(text)
                if not is_in_repository(facts, text):
                    yield Finding(CODE, "path-filter-dead", path, item.line,
                                  f"on.{event}.paths: no file of the repository matches {text}, a change there never starts "
                                  "this workflow", "name the folder the files are in now")
    for job in facts.jobs():
        if job.system != "github" or job.checks_out_elsewhere():
            continue
        seen = set()
        makers = first_makers(facts).get(job.path, ())
        for line, text in cache_keys(job):
            for match in HASH_FILES.finditer(text):
                patterns = re.findall(r"'([^']*)'", match.group(1))
                if not patterns or match.group(1).count(",") != len(patterns) - 1 or match.group(1) in seen:
                    continue   # format() or a variable inside
                seen.add(match.group(1))
                positive = [pattern for pattern in patterns if not pattern.startswith("!")]
                if positive and not any(is_in_repository(facts, re.sub(r"\A/", "", pattern)) or comes_from_artifact(makers, line, pattern)
                                        for pattern in positive):
                    yield Finding(CODE, "hash-of-nothing", job.path, line,
                                  f"hashFiles({match.group(1).strip()}) matches no file of the repository and gives an empty "
                                  "text: a change of the dependencies does not change the key", "name the lock file that exists")


def gitlab_pipeline(facts):
    """[(path, document)] of the root pipeline file and the local files it includes, each once.

    Other files with jobs are templates for another project: their patterns are about its files.
    """
    project = facts.project
    waiting = [path for path in (".gitlab-ci.yml", ".gitlab-ci.yaml") if project.is_file(path)][:1]
    found = {}
    while waiting:
        path = waiting.pop()
        document = project.yaml_document(path) if path not in found else None
        if document is None:
            continue
        found[path] = document
        included = document.get("include")
        items = [] if included is None else included.items if included.is_sequence else [included]
        for item in items:
            name = item.scalar("local") if item.is_mapping else item.text if item.is_scalar else ""
            if not name or "$" in name or "://" in name:
                continue
            matches = gitlab_glob(name.lstrip("/"))
            waiting += [one for one in project.files if matches(one)] if "*" in name else [name.lstrip("/")]
    return sorted(found.items())


def gitlab_glob(pattern):
    """A test of a path for File.fnmatch with FNM_PATHNAME, DOTMATCH and EXTGLOB: only **/ walks through folders."""
    parts = []
    for one in braces(pattern):
        text = "".join("(?:[^/]+/)*" if part == "**/" else "[^/]*" if part[0] == "*" else "[^/]" if part == "?"
                       else character_class(part[1:-1]) if part[0] == "[" and len(part) > 2 else re.escape(part)
                       for part in re.findall(r"(?:(?<=/)|\A)\*\*/|\*+|\?|\[[^\]]+\]|[^*?\[]+|\[", one))
        parts.append(text)
    return re.compile("|".join(parts)).fullmatch


def gitlab_changes(document):
    """(line, patterns node) of rules:changes, workflow:rules:changes, only:changes and except:changes."""
    for _key, job in document.pairs():
        if not job.is_mapping:
            continue
        rules = job.get("rules")
        holders = [rule for rule in (rules.items if rules is not None and rules.is_sequence else ()) if rule.is_mapping]
        holders += [node for node in (job.get("only"), job.get("except")) if node is not None and node.is_mapping]
        for holder in holders:
            changes = holder.get("changes")
            if changes is not None and changes.is_mapping:
                changes = changes.get("paths")
            if changes is not None and changes.is_sequence and not changes.is_custom:   # !reference names another place
                yield changes


def check_gitlab_patterns(facts):
    """changes: and cache:key:files of GitLab against the files of the repository."""
    project = facts.project
    seen = set()
    for path, document in gitlab_pipeline(facts):
        for changes in gitlab_changes(document):
            patterns = [item for item in changes.items if item.is_scalar and item.text and not item.is_custom and "$" not in item.text]
            for item in patterns:
                text = item.text
                if (path, item.line, text) in seen or text.startswith(("*", "!")):
                    continue
                seen.add((path, item.line, text))
                yield from gitlab_pattern_findings(facts, path, item, [one.text for one in patterns])
        for key, job in document.pairs():
            caches = job if key.text == "cache" else job.get("cache") if job.is_mapping else None
            for cache in () if caches is None else caches.items if caches.is_sequence else (caches,):
                files = cache.path("key", "files") if cache.is_mapping else None
                names = [item.text for item in files.items if item.is_scalar] if files is not None and files.is_sequence else []
                if not names or files.is_custom or any("$" in name for name in names) or (path, files.line, "") in seen:
                    continue
                seen.add((path, files.line, ""))
                if not any(any(map(gitlab_glob(name), project.files)) for name in names):
                    yield Finding(CODE, "hash-of-nothing", path, files.line,
                                  f"cache:key:files: the repository has no {', '.join(names)}, the key is the constant default: "
                                  "it never changes, an old cache is used forever", "name the lock file that exists")


def gitlab_pattern_findings(facts, path, item, patterns):
    project = facts.project
    text = item.text
    matches = gitlab_glob(text)
    given = [name for name in project.files if matches(name)]
    folder = re.sub(r"/\*\*\Z", "", text).rstrip("/")
    if folder != text and project.is_folder(folder) and text.endswith("**"):
        below = [name for name in project.under(folder) if name.startswith(folder + "/")]
        others = [gitlab_glob(one) for one in patterns if one != text]
        lost = [name for name in below if not matches(name) and not any(other(name) for other in others)]
        if lost:
            yield Finding(CODE, "path-filter-dead", path, item.line,
                          f"changes: {text}: ** without a / after it reads one level, a change in {lost[0]} and "
                          f"{len(lost) - 1} more files does not start the job", f"write {folder}/**/*")
    elif not given and project.is_folder(text.rstrip("/")):
        yield Finding(CODE, "path-filter-dead", path, item.line,
                      f"changes: {text} is a folder, GitLab compares the pattern with paths of files: it never matches",
                      f"write {text.rstrip('/')}/**/*")
    elif not given and not is_in_repository(facts, text):
        yield Finding(CODE, "path-filter-dead", path, item.line,
                      f"changes: no file of the repository matches {text}, a change there never matches this rule",
                      "name the folder the files are in now")


def check_file_inputs(facts):
    """cache-dependency-path, python-version-file, a working-directory or a local action that is not there."""
    project = facts.project
    for job in facts.jobs():
        if job.system != "github" or job.checks_out_elsewhere():
            continue
        makers = first_makers(facts).get(job.path, ())
        for step in job.steps:
            given = step.node.get("with")
            for key in FILE_INPUTS if given is not None else ():
                node = given.get(key)
                if node is None or not node.is_scalar:
                    continue
                for line, text in node.text_lines or [(node.line, node.text)]:
                    text = text.strip()
                    if not text or EXPRESSION.search(text) or text.startswith(("!", "/", "~")):
                        continue
                    if not is_in_repository(facts, text) and not comes_from_artifact(makers, step.line, text.removeprefix("./")):
                        yield Finding(CODE, "file-missing", job.path, line,
                                      f"{key}: the repository has no file {text}", "name the file that exists")
            if step.uses.startswith("./"):
                folder = join(step.uses)
                if folder is not None and not any(project.may_exist(join(folder, name)) for name in (
                        "action.yml", "action.yaml", "Dockerfile")) and not facts.may_be_made(folder, least=2) \
                        and not comes_from_artifact(makers, step.line, join(folder, "action.yml")) \
                        and not any(facts.may_be_made(join(folder, name), least=2) for name in ("action.yml", "action.yaml")):
                    yield Finding(CODE, "file-missing", job.path, step.line,
                                  f"uses: {step.uses}: the repository has no action.yml there", "name the folder of the action")


# -- inputs ------------------------------------------------------------------------------------------------------------

# all inputs at once: toJSON(inputs), inputs[matrix.key], const {a, b} = context.payload.inputs, the event file
ALL_INPUTS = re.compile(r"toJSON\(\s*(?:github\.event\.)?inputs\s*\)|\binputs(?:\?\.)?\[(?!['\"])|\binputs\.\*|toJSON\(\s*github(?:\.event)?\s*\)"
                        r"|\bpayload\??\.inputs\b(?!\??\.[\w\[]|\[)|\bcontext\.payload\b(?!\??\.)|GITHUB_EVENT_PATH|\bevent_path\b"
                        r"|[{(,]\s*context\s*[,})]", re.IGNORECASE)   # release({github, context, core}): a module gets everything
EVENT_READERS = r"GITHUB_EVENT_PATH|payload\??\.inputs"
# event["inputs"] as a whole: for key, value in event["inputs"].items(); event["inputs"]["name"] takes one of them
ALL_INPUTS_IN_PROGRAM = re.compile(r"[\"']inputs[\"'](?!\s*[:,]\s*\{?\s*\}?\)?\s*(?:\[|\.get\()|\]?\)?\s*(?:\[|\.get\(|\??\.\w+\b(?!\()))")
# a note for the people who read the run, no program needs it
NOTE_INPUT = re.compile(r"(?:\A|[_-])(?:reason|comments?|notes?|justification|description|why)\Z", re.IGNORECASE)


def check_unused_inputs(facts):
    """An input the caller fills in and nothing in the file reads."""
    project = facts.project
    sources = []
    for path, document in workflows(facts):
        for event in ("workflow_dispatch", "workflow_call"):
            node = triggers(document).get(event)
            if node is not None and node.get("inputs") is not None:
                sources.append((path, node.get("inputs")))
    for path in project.of_kind("action"):
        document = project.yaml_document(path)
        if document.get("inputs") is not None and document.get("runs").scalar("using") == "composite":
            sources.append((path, document.get("inputs")))
    for path, inputs in sources:
        text = project.text(path) or ""
        if ALL_INPUTS.search(re.sub(r"^[ \t]*(?:-[ \t]+)?(?:name|description):.*$", "", text, flags=re.MULTILINE)):
            continue
        # a script the workflow starts can read the event file itself
        readers = "".join(project.text(other) or "" for other in facts.once("event_readers", lambda: [
            name for name in project.git("grep", "-lE", "--untracked", "-e", EVENT_READERS).splitlines()
            if not name.startswith(".github/workflows/")]))
        if ALL_INPUTS_IN_PROGRAM.search(readers):
            continue
        for key, value in inputs.pairs():
            name = re.escape(key.text)
            if value.is_mapping and (value.get("deprecationMessage") is not None or re.search(
                    r"\bdeprecated\b|\bno longer (?:used|needed|supported|has)|\b(?:is|are|has been) (?:not used|unused|ignored)\b|\bno effect\b"
                    r"|\A\W*(?:unused|ignored|not used)\b", value.scalar("description") or "", re.IGNORECASE)):
                continue   # it stays for the callers that still give it
            if NOTE_INPUT.search(key.text) or re.search(rf"(?<![\w-]){name}(?![\w-])", readers) or re.search(
                    rf"\binputs\??\.{name}(?![\w-])|\binputs(?:\?\.)?\[['\"]{name}['\"]\]", text, re.IGNORECASE):
                continue
            yield Finding(CODE, "input-not-used", path, key.line,
                          f"the input {key.text} is declared and nothing in this file reads it: what the caller gives changes "
                          "nothing", f"read ${{{{ inputs.{key.text} }}}} where it matters, or remove the input")


# -- contexts ----------------------------------------------------------------------------------------------------------

def has_default(text, line):
    """NAME: ${{ github.base_ref }}, and a script expects it to be empty: ${NAME:-other} or [ -z "$NAME" ]."""
    name = re.match(r"\s*([A-Za-z_]\w*):\s", line)
    return name is not None and re.search(rf"\$\{{{name.group(1)}:?[-=+]|\s-[zn]\s+\"?\$\{{?{name.group(1)}\b", text) is not None


def optional_values(facts, path):
    """The lines that give a value to an input a local action does not require: the action works without it."""
    found = set()
    for job in jobs_of(facts, path):
        for step in job.steps:
            given = step.node.get("with") if step.uses.startswith("./") else None
            documents = [facts.project.yaml_document(name) for name in facts.project.of_kind("action") if name.rpartition("/")[0] == join(step.uses)] \
                if given is not None else []
            inputs = documents[0].get("inputs") if documents else None
            for key, value in given.pairs() if inputs is not None else ():
                known = inputs.get(key.text)
                if known is not None and not (known.get("required") is not None and known.get("required").is_true):
                    found.add(value.line)
    return found


def check_empty_contexts(facts):
    """github.event.pull_request in a workflow no pull request starts: the text is always empty."""
    for path, document in workflows(facts):
        events = set(triggers(document))
        if not events or "workflow_call" in events:
            continue
        seen = set()
        whole = facts.project.text(path) or ""
        lines = whole.splitlines()
        optional = optional_values(facts, path)
        checked_out = {value.line for job in jobs_of(facts, path) for step in job.steps if step.uses.startswith("actions/checkout@")
                       and step.node.get("with") is not None for key, value in step.node.get("with").pairs() if key.text == "ref"}
        for line, text in texts_below(document):
            for expression in EXPRESSION.findall(text):
                if line in optional or has_default(whole, lines[line - 1] if line <= len(lines) else ""):
                    continue
                for pattern, sources in CONTEXT_EVENTS:
                    match = pattern.search(expression)
                    if not match or events & sources or match.group() in seen:
                        continue
                    if re.search(r"\|\||github\.event_name|&&", expression):
                        continue   # there is another value for the other events
                    seen.add(match.group())
                    effect = ", checkout takes the commit of the run as without ref" if line in checked_out else ""
                    yield Finding(CODE, "context-always-empty", path, line,
                                  f"{match.group()} is empty in every run: this workflow starts on {', '.join(sorted(events))} "
                                  f"only{effect}", f"use a value of these events, or start it on {sorted(sources)[0]}")


def check_concurrency_group(facts):
    """A concurrency group of github.head_ref in a workflow that pushes start too: they all share one empty group."""
    for path, document in workflows(facts):
        events = set(triggers(document)) - {"workflow_call"}
        for owner in [document] + [job.node for job in jobs_of(facts, path)]:
            node = owner.get("concurrency")
            if node is None:
                continue
            group = node if node.is_scalar else node.get("group")
            cancels = node.get("cancel-in-progress")
            if group is None or cancels is None or not cancels.is_true:
                continue   # an expression can be false for these events
            if owner is not document and re.search(r"github\.(?:event|head_ref)", owner.scalar("if") or ""):
                continue   # the job itself runs for some events only
            expressions = EXPRESSION.findall(group.text)
            varying = [text for text in expressions if not re.search(r"github\.workflow\b(?!_)", text)]
            others = {event for event in events if not any(
                event in sources for pattern, sources in CONTEXT_EVENTS for text in varying if pattern.search(text))
                      and event not in PULL_REQUEST_EVENTS}
            if others and varying and all(re.fullmatch(
                    r"\s*github\.(?:head_ref|event\.pull_request\.(?:number|head\.\w+)|event\.number)\s*", text) for text in varying):
                yield Finding(CODE, "concurrency-group-empty", path, group.line,
                              f"{varying[0].strip()} is empty on {', '.join(sorted(others))}: all these runs are in one group and "
                              "cancel each other", f"add a second value: {varying[0].strip()} || github.run_id")


# -- commands that name something of the repository --------------------------------------------------------------------

def commands_with_folder(facts):
    """(path, command, folder it runs in or None, job or None) of the CI steps and Makefile recipes."""
    used_actions = {join(step.uses) for job in facts.jobs() for step in job.steps if step.uses.startswith("./")}
    for job in facts.jobs():
        # an action no workflow here uses works in the repository of its caller
        outside = job.checks_out_elsewhere() or job.name == "action" and job.path.rpartition("/")[0] not in used_actions
        for step in job.steps:
            if step.script is not None and not outside:
                yield from moved_commands(job.path, step.script, step.folder, job.values)
    for path, script, folder in facts.shell_texts():
        # a Makefile among the files a site serves came with a copied library, its other files stayed behind
        if path.endswith("akefile") and "/static/" not in "/" + path:
            yield from moved_commands(path, script, folder)


def moved_commands(path, script, folder, values=None):
    """The commands with the folder a cd before them went to; None after a cd that is not known."""
    for command, current in commands_in_folders(script, folder, values)[0]:
        yield path, command, current


def check_missing_paths(facts):
    """A step runs a script, installs a file or enters a folder that the repository does not have."""
    project = facts.project
    makers = first_makers(facts)
    for path, command, folder in [*commands_with_folder(facts), *manifest_commands(facts)]:
        if folder is None or not command.words:
            continue
        for word in named_files(command):
            if not word.static or word.glob or word.text.startswith(("/", "~", "-")) or not word.text:
                continue
            full = join(folder, word.text)
            if full is None or project.may_exist(full) or facts.may_be_made(word.text):
                continue
            if folder and not project.is_folder(folder):
                continue   # an earlier command makes the folder
            if comes_from_maker(project, makers.get(path, ()), command.line, full):
                continue
            if is_asked_for(project.text(path) or "", condition_of(facts, path, command), word.text.removeprefix("./")):
                continue   # [ -f x ] && bash x
            if BUILD_OUTPUT.match(word.text) and not project.is_folder(join(folder, word.text.removeprefix("./").split("/")[0]) or ""):
                continue   # a build makes the folder, .gitignore does not always name it
            if posixpath.basename(full) == "server.js" and uses_standalone_output(project):
                continue   # next build writes it
            sub_rule = "package-path-missing" if path.endswith("package.json") else "path-missing"
            yield Finding(CODE, sub_rule, path, word.line,
                          f"the command `{command.name}` needs {word.text}, there is no {full} in the repository",
                          "name the file that exists")


def condition_of(facts, path, command):
    """The if of the step and of the job the command belongs to."""
    for job in facts.jobs():
        for step in job.steps if job.path == path and job.system == "github" else ():
            if step.script is not None and any(other is command for other in step.script.commands):
                return " ".join(node.scalar("if") or "" for node in (step.node, job.node))
    return ""


def is_asked_for(text, condition, name):
    """The text tests whether the file is there: [ -f x ], F=x and [ -f "$F" ], or the step has hashFiles('x') in its if.
    [ -f x ] || exit 1 is no such test: without the file the step fails."""
    name = re.escape(name)
    variables = re.findall(rf"\b(\w+)=[\"']?(?:\./)?{name}[\"']?(?![\w./-])", text)
    tested = "|".join([rf"(?:\./)?{name}", *(rf"\$\{{?{variable}\}}?" for variable in variables)])
    return re.search(rf"(?:\[|\btest)\s+(?:!\s+)?-[defrsx]\s+[\"']?(?:{tested})(?![\w./-])(?!{STOPS_WITHOUT_IT})", text) is not None \
        or re.search(rf"hashFiles\([^)]*['\"](?:\./)?{name}['\"]", condition) is not None


BUILD_OUTPUT = re.compile(r"(?:\./)?(?:_?build|dist|out|output|lib|target|bin|coverage|\.next|\.output|generated|artifacts?)/")
# programs that bring files a later command of the job can use
FILE_MAKERS = frozenset(("tar", "bsdtar", "unzip", "7z", "gunzip", "gh", "aws", "gsutil", "gcloud", "az", "cp", "mv", "ln", "rsync", "scp", "docker",
                         "podman", "make", "cmake", "cargo", "go", "mvn", "gradle", "tsc", "curl", "wget", "tee", "patch"))
MAKING_WORDS = re.compile(r"\b(?:startproject|startapp|cookiecutter|copier|degit|create-[\w-]+|codegen|generate)\b")
# actions that put no file of their own into the folder of the job
NO_FILES = re.compile(r"\Aactions/(?:checkout|setup-[\w-]+|upload-artifact|labeler|stale|github-script)@|\A[\w.-]+/(?:setup|install)-[\w.-]+@"
                      r"|\Apnpm/action-setup@|\Adocker/|\A[\w.-]+/[\w.-]*(?:login|credentials|harden-runner|upload)[\w.-]*(?:/[\w-]+)?@|\Acodecov/")


class Unpacked(tuple):
    """The patterns of the files an artifact puts into the folder of the job, and perhaps others whose names nobody wrote."""


def unpacked_files(facts, step, given):
    """What the uploads of this workflow put into the artifact; None when they can be any files of the repository."""
    project = facts.project
    wanted = (given.scalar("name") or "") if given is not None else ""
    if given is not None and any(given.get(key) is not None for key in ("run-id", "artifact-ids", "repository")) or "$" in wanted:
        return None
    if any(job.node.get("uses") is not None for job in jobs_of(facts, step.job.path)) or "workflow_call" in triggers(step.job.document):
        return None   # another workflow uploads it
    patterns = []
    for job in jobs_of(facts, step.job.path):
        for upload in job.steps:
            values = upload.node.get("with") if "upload-artifact@" in upload.uses else None
            if values is None or wanted and "$" not in values.scalar("name") and (values.scalar("name") or "artifact") != wanted:
                continue
            for entry in values.scalar("path").split():
                clean = entry.removeprefix("./").strip("/")
                if "$" in clean or clean in ("", ".") or clean.startswith("*"):
                    return None
                if project.is_folder(clean):
                    patterns.extend(path[len(clean) + 1:] for path in project.under(clean))
                patterns.extend((clean, posixpath.basename(clean)))
    return Unpacked(patterns)


def made_by_action(facts, step):
    """The text that names what the action writes: its values, and the file of an action of this repository. None when the
    files can have any name: an artifact unpacked into the folder of the job."""
    text = " ".join(text for _line, text in texts_below(step.node))
    if "download-artifact@" in step.uses:
        given = step.node.get("with")
        folder = given.scalar("path") if given is not None else ""
        return (folder,) if folder and "$" not in folder and join(folder) else unpacked_files(facts, step, given)
    if step.uses.startswith("./"):
        folder = join(step.uses)
        own = " ".join(facts.project.text(path) or "" for path in facts.project.of_kind("action") if path.rpartition("/")[0] == folder)
        return None if "download-artifact@" in own else f"{text} {own}"
    return text


def first_makers(facts):
    return facts.once("first_makers", lambda: read_first_makers(facts))


def read_first_makers(facts):
    """{path of a workflow: [(line of an action or a command that can make files, last line of the job, its text or None
    when it can make a file of any name)]}."""
    found = {}
    artifacts = {}
    for job in facts.jobs():
        kept = job.node.get("artifacts") if job.system == "gitlab" else None
        if kept is not None:
            paths = kept.get("paths")
            everything = ("",) if kept.get("untracked") is not None and kept.get("untracked").is_true else ()
            artifacts.setdefault(job.path, []).append((job.name, (tuple(paths.strings()) if paths is not None else ()) + everything))
    for job in facts.jobs():
        # GitLab brings the artifacts of the earlier stages
        makers = [(job.line, text) for name, text in artifacts.get(job.path, ()) if name != job.name]
        makers.extend((step.line, made_by_action(facts, step)) for step in job.steps if step.uses and not NO_FILES.match(step.uses))
        for step in job.steps:
            for command in step.script.commands if step.script is not None else ():
                texts = command.texts()
                name = posixpath.basename(texts[0]) if texts else ""
                if name in ("docker", "podman") and not {"run", "cp", "create", "exec", "-o", "--output"} & set(texts):
                    continue
                if name in FILE_MAKERS or MAKING_WORDS.search(" ".join(texts)) or name == "git" and texts[1:2] and texts[1] in ("clone", "submodule", "checkout", "apply", "worktree") \
                        or name in NODE_MANAGERS and "build" in " ".join(texts[1:4]):
                    makers.append((command.line, " ".join(texts)))
        if makers:
            lines = [line for step in job.steps for line, _text in ((step.line, ""), *texts_below(step.node))]
            lines += [command.line for step in job.steps if step.script is not None for command in step.script.commands]
            last = max(lines, default=job.line)   # trigger: group/other, or extends alone: a job without a step
            found.setdefault(job.path, []).extend((line, last, text) for line, text in makers)
    return found


def names_path(patterns, path):
    """One of the artifact paths is the file, a folder above it or a pattern for it."""
    for pattern in patterns:
        clean = pattern.strip().removeprefix("./").rstrip("/")
        if "$" in clean or clean in ("", ".") or (path + "/").startswith(clean + "/") or re.match(glob_pattern(clean), path):
            return True
    return False


def comes_from_artifact(makers, line, path):
    """An earlier download of the job can have brought the file: an artifact unpacked there, or anywhere."""
    texts = [text for first, last, text in makers if first <= line <= last]
    return any(text is None or isinstance(text, tuple) and names_path(text, path) for text in texts)


def comes_from_maker(project, makers, line, path):
    """An earlier command of the job can have made the file. Into a folder of the repository only when it names the folder."""
    folder = path.rpartition("/")[0]
    texts = [text for first, last, text in makers if first <= line <= last]
    if any(isinstance(text, tuple) and (names_path(text, path) or isinstance(text, Unpacked) and not (folder and text)) for text in texts):
        return True
    texts = [text for text in texts if not isinstance(text, tuple)]
    if folder and project.is_folder(folder):
        name = re.compile(rf"(?<![\w-]){re.escape(folder.rpartition('/')[2])}(?![\w-])")
        return any(text is None or name.search(text) for text in texts)
    return bool(texts)   # what an action or a tool puts into the folder of the job is not known


def uses_standalone_output(project):
    """https://nextjs.org/docs/app/api-reference/config/next-config-js/output: the build makes a server.js."""
    return any(re.search(r"(?:^|/)next\.config\.\w+\Z", path) and "standalone" in (project.text(path) or "") for path in project.files)


def named_files(command):
    """The words of a command that must be files of the repository."""
    name = posixpath.basename(command.name)
    words = command.arguments
    texts = [word.text for word in words]
    if name in INTERPRETERS:
        first = next((word for word in words if not word.text.startswith("-")), None)
        if first is not None and not any(text in ("-c", "-m", "-e", "-s", "--eval", "-p", "--test") for text in
                                         texts[:words.index(first)]):
            if re.search(r"\.(?:py|js|mjs|cjs|ts|sh|bash|rb)\Z", first.text):
                yield first
    elif command.name.startswith(("./", "../")) and re.search(r"\.(?:py|sh|bash|js)\Z", command.name):
        yield command.words[0]
    if name in ("pip", "pip3") or texts[:1] == ["pip"] and name == "uv" or (name in ("python", "python3") and texts[:2] == ["-m", "pip"]):
        for position, text in enumerate(texts[:-1]):
            if text in ("-r", "--requirement", "--requirements", "-c", "--constraint"):
                yield words[position + 1]


# -- scripts of package.json and targets of a Makefile -----------------------------------------------------------------

def manifest_scripts(facts, folder):
    """(path, names of the scripts) of the package.json the package manager finds from this folder, None without one."""
    for base in facts.parent_folders(folder):
        path = join(base, "package.json")
        if facts.project.is_file(path):
            node = facts.project.json(path)
            if node is None:
                return None
            scripts = node.get("scripts")
            return path, set(scripts.keys()) if scripts is not None else set()
    return None


def called_script(command):
    """(manager, name of the script, folder option or "", the command chooses packages itself) or None."""
    texts = command.texts()
    manager = texts[0] if texts else ""
    if manager not in NODE_MANAGERS:
        return None
    folder = ""
    is_filtered = False
    position = 1
    words = []
    while position < len(texts):
        text = texts[position]
        option, equals, value = text.partition("=")
        if text == "--":
            break
        if option in ("--prefix", "-C", "--dir", "--cwd"):
            folder = value if equals else "".join(texts[position + 1:position + 2])
            position += 1 if equals else 2
            continue
        if option in ("-w", "--workspace", "--workspaces", "-ws", "--filter", "-F", "-r", "--recursive", "--if-present",
                      "--workspace-root"):
            is_filtered = True
            position += 0 if equals or option not in ("-w", "--workspace", "--filter", "-F") else 1
        elif not text.startswith("-"):
            words.append(command.words[position])
        position += 1
    if len(words) >= 2 and words[0].text in ("run", "run-script") and words[1].static:
        return manager, words[1].text, folder, is_filtered
    if len(words) >= 1 and words[0].static and manager in ("pnpm", "yarn") and re.fullmatch(r"[a-z][\w-]*(?::[\w-]+)+", words[0].text):
        return manager, words[0].text, folder, is_filtered
    return None


def check_missing_scripts(facts):
    """npm run NAME or make NAME where the package.json or the Makefile has no NAME."""
    project = facts.project
    every_script = set()
    for path in project.of_kind("package"):
        node = project.json(path)
        scripts = node.get("scripts") if node is not None else None
        every_script.update(scripts.keys() if scripts is not None else ())
    sources = list(commands_with_folder(facts))
    sources.extend(manifest_commands(facts))
    for path, command, folder in sources:
        if folder is None:
            continue
        called = called_script(command)
        if called is not None:
            manager, name, option_folder, is_filtered = called
            if manager == "npm" and (name in ("env", "restart") or name == "start" and project.is_file(join(folder, "server.js") or "")):
                continue   # npm has these itself: https://docs.npmjs.com/cli/using-npm/scripts
            if name in every_script and is_filtered or "$" in option_folder:
                continue
            found = manifest_scripts(facts, join(folder, option_folder) or "")
            if found is None or name in found[1]:
                continue
            if manager in ("yarn", "bun", "pnpm") and ":" not in name:
                continue   # they run a program of node_modules/.bin too
            if is_filtered and name in every_script:
                continue
            yield Finding(CODE, "script-missing", path, command.line,
                          f"{manager} runs the script {name}, {found[0]} has no such script", "use a script that exists",
                          [(found[0], 1)])
        elif command.name in ("make", "gmake"):
            yield from missing_targets(facts, path, command, folder)


def manifest_commands(facts):
    """(path, command, folder) of the scripts of every package.json."""
    for path in facts.project.of_kind("package"):
        node = facts.project.json(path)
        scripts = node.get("scripts") if node is not None else None
        folder = path.rpartition("/")[0]
        for _key, value in scripts.pairs() if scripts is not None else ():
            yield from moved_commands(path, read_shell(value.text, value.line), folder)


def missing_targets(facts, path, command, folder):
    texts = command.texts()
    targets = []
    position = 1
    while position < len(texts):
        text = texts[position]
        if text in ("-C", "--directory"):
            folder = join(folder, texts[position + 1]) if position + 1 < len(texts) and command.words[position + 1].static else None
            position += 2
            continue
        if text in ("-f", "--file", "--makefile"):
            return
        if text in ("-j", "-l", "-o", "-W"):
            position += 2 if position + 1 < len(texts) and texts[position + 1].isdigit() else 1
            continue
        if not text.startswith("-") and "=" not in text:
            targets.append(command.words[position])
        position += 1
    if folder is None:
        return
    makefile_path = next((join(folder, name) for name in ("GNUmakefile", "makefile", "Makefile")
                          if facts.project.is_file(join(folder, name) or "")), None)
    if makefile_path is None:
        return
    makefile = facts.project.makefile(makefile_path)
    if makefile is None or makefile.has_include or makefile.has_pattern():
        return
    if re.search(r"\$\(\s*(?:eval|foreach)\b|^\.DEFAULT\s*:", facts.project.text(makefile_path), re.MULTILINE):
        return   # targets made by a function
    for word in targets:
        sources = [join(folder, word.text + ending) for ending in (".c", ".cc", ".cpp", ".C", ".s", ".o", ".sh", ".f", ".p")]
        if any(facts.project.is_file(source or "") for source in sources):
            continue   # a built-in rule of make
        if word.static and word.text not in makefile.names() and not facts.project.may_exist(join(folder, word.text)):
            yield Finding(CODE, "make-target-missing", path, word.line,
                          f"make {word.text}: {makefile_path} has no such target", "use a target that exists", [(makefile_path, 1)])


# -- ** in a shell that does not know it -------------------------------------------------------------------------------

def runs_scripts_itself(facts, folder):
    """Yarn 2+ and bun run the scripts of package.json in a shell of their own, which walks through folders for **."""
    project = facts.project
    for parent in facts.parent_folders(folder):
        manifest = project.json(join(parent, "package.json")) if project.is_file(join(parent, "package.json")) else None
        manager = manifest.scalar("packageManager") if manifest is not None and manifest.is_mapping else ""
        if manager:
            return re.match(r"yarn@(?!1\.)|bun@", manager) is not None
        if any(project.is_file(join(parent, name)) for name in (".yarnrc.yml", "bun.lock", "bun.lockb")):
            return True
        if any(project.is_file(join(parent, name)) for name in ("yarn.lock", "package-lock.json", "pnpm-lock.yaml")):
            return "__metadata:" in (project.text(join(parent, "yarn.lock")) or "")
    return False


def check_shallow_globs(facts):
    """src/**/*.ts without quotes: sh and bash read ** as *, the command gets only the files one folder deep."""
    project = facts.project
    sources = [(path, command, folder, False) for path, command, folder in commands_with_folder(facts)]
    sources += [(path, command, folder, True) for path, command, folder in manifest_commands(facts)
                if not runs_scripts_itself(facts, path.rpartition("/")[0])]
    globstar = {path for path, script, _folder in facts.shell_texts() if "globstar" in script.text}
    for path, command, folder, is_sh in sources:
        if folder is None or path in globstar:
            continue
        for word in command.words[1:]:
            if not word.glob or not word.static or "**" not in word.raw or word.quoted or word.text.startswith(("-", "!", "/")):
                continue
            if "{" in word.text and is_sh:
                continue   # sh leaves braces as they are, the program gets the pattern itself
            if re.fullmatch(r"\*+", word.text.rpartition("/")[2]):
                continue   # the shell gives folders too, most programs walk through them
            pattern = join(folder, word.text)
            if pattern is None:
                continue
            full = [re.compile(glob_pattern(one)) for one in braces(pattern)]
            shallow = [re.compile(glob_pattern(re.sub(r"\*\*+", "*", one))) for one in braces(pattern)]
            fixed = re.split(r"[*?\[{]", pattern)[0].rpartition("/")[0]
            files = project.under(fixed) if project.is_folder(fixed) else []
            given = [name for name in files if any(one.fullmatch(name) for one in shallow)]
            wanted = [name for name in files if any(one.fullmatch(name) for one in full)]
            if given and len(wanted) > len(given):
                yield Finding(CODE, "glob-one-level", path, word.line,
                              f"{word.text} without quotes: the shell reads ** as *, the command gets {len(given)} of "
                              f"{len(wanted)} files", f"write '{word.text}' in quotes, the program expands it itself")


def braces(pattern):
    match = re.search(r"\{([^{}]*,[^{}]*)\}", pattern)
    if not match:
        return [pattern]
    return [found for part in match.group(1).split(",")
            for found in braces(pattern[:match.start()] + part + pattern[match.end():])]
