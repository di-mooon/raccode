"""Rules of files/api.py about shell scripts: what the caller of a script gets to know, loops and paths.
Python 3.10+, needs PyYAML."""
import posixpath
import re

from raccode.files.made import agree, parts_of
from raccode.files.ports import server_command
from raccode.files.project import Finding, join
from raccode.files.shell import STOPS_WITHOUT_IT

CODE = "SHELL"
SHELL_OPTIONS = re.compile(r"\bset((?:[ \t]+(?:[-+][A-Za-z]+|[a-z]+))+)|\A#!.*?\b(?:ba|da|a|k|mk|z)?sh\b((?:[ \t]+-?[A-Za-z]+)+)")
STOPS_ON_ERROR = re.compile(r"(?:\A|\s)-(?:[A-Za-z]*e[A-Za-z]*\b|[A-Za-z]*o[ \t]+errexit\b)")
# commands that fail for reasons outside the script (network, a broken change, a missing service) and do its real work
WORK = (
    (("npm", "yarn", "pnpm", "bun"), re.compile(r"\A(?!run(?:-script)? clean\S*\s*\Z)(?:ci|install|i|run|build|run-script|publish)\b")),
    (("pip", "pip3", "uv", "poetry", "pipenv"), re.compile(r"\A(?:install|sync|pip|build|publish)\b")),
    (("python", "python3"), re.compile(r"(?:\A|/)manage\.py (?:migrate|makemigrations|collectstatic|loaddata|createcachetable|compilemessages|compress)\b|\A-m (?:pip install|alembic|build)\b")),
    (("alembic", "flask"), re.compile(r"\A(?:upgrade|db upgrade)\b")),
    (("docker", "podman"), re.compile(r"\A(?:build|buildx build|push|pull|compose (?:build|up|pull))\b")),
    (("docker-compose",), re.compile(r"\A(?:build|up|pull)\b")),
    (("make", "cmake", "cargo", "mvn", "gradle", "ansible-playbook", "tsc", "webpack"),
     re.compile(r"\A(?!(?:-[Cf]\s+\S+\s+|-\S+\s+|\w+=\S*\s+)*(?:dist|mr|real|very)?(?:clean\S*|proper|help)\s*\Z)")),   # nothing to clean is no failure
    (("go",), re.compile(r"\A(?:build|install|generate)\b")),
    (("kubectl",), re.compile(r"\A(?:apply|create|rollout|set)\b")), (("helm",), re.compile(r"\A(?:install|upgrade)\b")),
    (("terraform",), re.compile(r"\A(?:apply|init|plan)\b")), (("git",), re.compile(r"\A(?:clone|push|pull|checkout|fetch)\b")),
    (("apt-get", "apt", "apk", "yum", "dnf"), re.compile(r"\binstall\b|\A(?:\S+ )*add\b")),
    (("twine", "rsync", "scp"), re.compile(r"")), (("psql", "mysql", "pg_restore", "pg_dump", "mysqldump"), re.compile(r"")),
)
COPIES = frozenset(("rsync", "scp", "docker", "podman"))   # several of them in a row do not need each other
PREFIXES = frozenset(("sudo", "time", "env", "command", "nice", "exec"))
SUCCESS = re.compile(r"\b(?:success(?:fully|ful)?|done|completed?|finished|ready|deployed|installed|built|passed|all good)\b", re.IGNORECASE)
ERROR_TEXT = re.compile(r"\b(?<!no )(?:error|fail(?:ed|ure)?|must (?:be|set|provide|specify|run|have)|cannot|can't|could not|couldn't|unable"
                        r"|invalid|unsupported|no such|not found|not exist|aborting)\b", re.IGNORECASE)
# words of an error that also describe a normal end: No upgrade required, No missing migrations
MAYBE_ERROR = re.compile(r"\b(?:missing|required|unknown|not set)\b", re.IGNORECASE)
NORMAL_END = re.compile(r"\b(?:no|nothing|already|skip\w*|up[- ]to[- ]date|not (?:needed|required|necessary)|optional)\b", re.IGNORECASE)
WAITS_ITSELF = re.compile(r"\bwait\b|--(?:retry|timeout|wait)\b")
PROBES = frozenset(("nc", "curl", "wget", "pg_isready", "mysqladmin", "docker", "kubectl", "psql", "mysql", "redis-cli", "ping"))
PAUSES = frozenset(("sleep", "read", "wait", "timeout", "inotifywait", "tail", "break", "exit", "return"))
OWN_FOLDER = re.compile(r"\A\"?\$\(\s*(?:cd\s+(?:--\s+|-P\s+)*)?[\"']?\$\(\s*dirname\s+(?:--\s+)?[\"']?\$(?:0|\{?BASH_SOURCE(?:\[0\])?\}?)[\"']?\s*\)"
                        r"(?P<more>[\w./-]*)[\"']?\s*(?:(?:&&|;)\s*pwd(?:\s+-P)?\s*(?:-P)?\s*)?\)\"?\Z"
                        r"|\A\"?\$\(\s*dirname\s+(?:--\s+)?[\"']?\$(?:0|\{?BASH_SOURCE(?:\[0\])?\}?)[\"']?\s*\)\"?\Z")


def rules():
    return (check_ignored_failures, check_error_exit, check_polling, check_counter, check_empty_test, check_sibling_files)


def shell_files(facts):
    for path in facts.project.of_kind("shell"):
        script = facts.shell_file(path)
        if script is not None and script.is_complete and script.commands:
            yield path, script


REMOTE_TEXT = re.compile(r"\bssh\s[^\n'\"|;&]*(?:'[^']*'|\"(?:[^\"\\]|\\.)*\")")   # set -e there stops the other machine's shell


def has_errexit(script):
    """set -e in any spelling: set -x -e, set -eu -o pipefail, set -o errexit, #!/bin/bash -e."""
    text = re.sub(r"^(?!#!)[ \t]*#.*$|[ \t]#.*$", "", script.text, flags=re.MULTILINE)
    text = REMOTE_TEXT.sub("", text)
    return any(STOPS_ON_ERROR.search(match.group(1) or match.group(2)) for match in SHELL_OPTIONS.finditer(text)) \
        or re.search(r"\bshopt[ \t]+-(?:so|os)[ \t]+errexit\b", text) is not None


SETS_ERREXIT = re.compile(r"^[ \t]*set[ \t]+-(?:[A-Za-z]*e|o[ \t]+errexit\b)", re.MULTILINE)


def stops_on_error(script):
    return has_errexit(script) or re.search(r"\btrap\b.*\bERR\b", script.text) is not None


# -- failures nobody sees ----------------------------------------------------------------------------------------------

def without_prefix(command):
    """The words of the program itself: sudo -H apt install gives apt install."""
    texts = command.texts()
    while texts and (texts[0] in PREFIXES or re.match(r"\w+=", texts[0]) or texts[0].startswith("-")):
        texts = texts[1:]
    return texts


def is_work(command):
    texts = without_prefix(command)
    if not texts:
        return False
    name = posixpath.basename(texts[0])
    rest = " ".join(texts[1:])
    return any(name in names and pattern.search(rest) for names, pattern in WORK)


def shown_command(command):
    text = " ".join(word.raw for word in command.words[:4])
    return text if len(text) <= 50 else text[:47] + "..."


def main_functions(script):
    """The functions the script itself calls, with nothing that reads their status: main "$@"."""
    names = script.functions()
    return {command.name for command in script.commands if command.name in names and command.parent is None and not command.blocks
            and not command.in_condition() and command.before not in ("||", "&&", "|") and command.after not in ("|", "&")}


def is_unchecked(command, following, script, depth=0):
    """Nothing reads the status of the command. depth: 1 in the body of a function."""
    if len(command.blocks) > depth or command.in_condition() or command.before in ("||", "&&", "|") or command.after in ("|", "&"):
        return False
    if following is None:
        return True
    if following.name in script.functions() and "$?" in script.text:
        return False   # check_status: a function that reads the status of the command before it
    words = [*following.words, *(value for _name, value in following.assignments)]
    return not any("$?" in word.raw or "PIPESTATUS" in word.raw for word in words)


def files_by_name(facts):
    """{name: [(place among the files, path)]}"""
    found = {}
    for place, path in enumerate(facts.project.files):
        found.setdefault(posixpath.basename(path), []).append((place, path))
    return found


def stops_in_its_shell(facts, path, script):
    """The script stops on an error itself, through a file it reads with source, or because of how it is started."""
    if stops_on_error(script) or path in facts.once("started_with_errexit", lambda: find_strict_starts(facts)):
        return True
    named = [parts_of(word.text) for command in script.commands if command.name in ("source", ".") for word in command.words[1:2]]
    names = {parts[-1] for parts in named if parts}
    by_name = facts.once("files_by_name", lambda: files_by_name(facts)) if names else {}
    libraries = [other for _place, other in sorted(place for name in names for place in by_name.get(name, ()))
                 if any(agree(parts_of(other), parts) for parts in named)]
    beside = [other for other in libraries if other.rpartition("/")[0] == path.rpartition("/")[0]]
    for other in beside or libraries:   # the one next to the script is the one it reads
        library = facts.shell_file(other) if other.endswith((".sh", ".bash")) else None
        if library is not None and library.is_complete and stops_on_error(library) or library is None and SETS_ERREXIT.search(facts.project.text(other) or ""):
            return True
    return False


def find_strict_starts(facts):
    """The scripts something starts with bash -e."""
    named = {}
    for path in facts.project.of_kind("shell"):
        named.setdefault(posixpath.basename(path), []).append(path)
    found = set()
    for _path, script, _folder in facts.shell_texts():
        for command in script.commands:
            texts = without_prefix(command)
            if texts and posixpath.basename(texts[0]) in ("bash", "sh", "dash", "zsh"):
                position = 1
                is_strict = False
                while position < len(texts) and texts[position].startswith("-"):   # bash -eo pipefail x.sh -e production
                    has_name = re.fullmatch(r"-[a-z]*o", texts[position]) is not None
                    is_strict = is_strict or re.fullmatch(r"-[a-z]*e[a-z]*", texts[position]) is not None \
                        or has_name and texts[position + 1:position + 2] == ["errexit"]
                    position += 2 if has_name else 1
                if is_strict and position < len(texts):
                    found.update(named.get(posixpath.basename(texts[position]), ()))
    return found


def callers(facts):
    """{path of a script: (path, line, kind)} of the places that run it: CI, Dockerfile, Makefile, a script with set -e."""
    return facts.once("script_callers", lambda: find_callers(facts))


def find_callers(facts):
    project = facts.project
    scripts = {}
    for path in project.of_kind("shell"):
        scripts.setdefault(posixpath.basename(path), []).append(path)
    found = {}

    def note(place, command, kind):
        words = command.words
        first = 0
        while first < len(words) and (words[first].text in ("sudo", "bash", "sh", "exec", "/bin/bash", "/bin/sh", "env")
                                      or words[first].text.startswith("-")):
            first += 1
        if first >= len(words) or words[0].text in ("source", ".") or not words[first].static:
            return
        text = words[first].text
        for path in scripts.get(posixpath.basename(text), ()):
            clean = re.sub(r"\A(?:\./|\.\./|/)+", "", text)
            if path == clean or path.endswith("/" + clean):
                if len(scripts[posixpath.basename(text)]) == 1 or path == clean:
                    found.setdefault(path, (place, command.line, kind))

    for path, script, _folder in facts.shell_texts():
        kind = "the CI step" if path in facts.ci_paths() else "the Makefile" if path.endswith("akefile") else "the script"
        if kind == "the script" and not stops_on_error(script):
            continue
        for command in script.commands:
            if not (command.after == "||" or command.negated):
                note(path, command, kind)
    for path in project.of_kind("dockerfile"):
        dockerfile = project.dockerfile(path)
        for stage in dockerfile.stages if dockerfile is not None else ():
            for instruction in stage.of("RUN"):
                script = instruction.script() if not instruction.arguments else None
                for command in script.commands if script is not None else ():
                    note(path, command, "RUN")
    return found


def sourced_names(facts):
    """Names of the files another script reads with source: set -e there would change the shell of the reader."""
    def read():
        return {posixpath.basename(word.text) for _path, script, _folder in facts.shell_texts() for command in script.commands
                if command.name in ("source", ".") for word in command.words[1:2]}
    return facts.once("sourced_names", read)


def printing_names(script):
    """echo, printf and the functions of the script that call them: info "backup completed"."""
    printers = ("echo", "printf", "logger")
    return {*printers, *(block.name for command in script.commands if command.name in printers
                         for block in command.blocks if block.kind == "function")}


UPLOAD = re.compile(r"(?:\S*/)?(?:aws s3 (?:cp|mv|sync)|gsutil (?:-\S+ )*(?:cp|mv|rsync)|gcloud storage cp|az storage blob upload|rclone (?:copy|move|sync)"
                    r"|mc (?:cp|mirror)|s3cmd (?:put|sync)|(?:restic|borg) \S+)\b")


INSTALL = re.compile(r"(?:\S*/)?(?:(?:apt-get|apt|apk|yum|dnf|microdnf|zypper) .*\b(?:install|add)\b|(?:python3? -m |uv )?pip3? install\b"
                     r"|(?:npm|pnpm|yarn|bun) (?:ci|i|install|add)\b|(?:uv|poetry|pipenv) (?:sync|install)\b|(?:docker|podman) pull\b)")


def is_install(words):
    return INSTALL.match(" ".join(words)) is not None


SERVER_IN_BRANCH = re.compile(r"(?:\S*/)?(?:gunicorn|uvicorn|daphne|hypercorn|granian|uwsgi|supervisord)\b|(?:\S*/)?python3? \S*manage\.py runserver\b")


def starts_in_branch(command, depth):
    """A server in a branch of if or case: one of the branches is the end of the script."""
    return all(block.kind in ("if", "case", "group") for block in command.blocks[depth:]) and not command.in_condition() \
        and SERVER_IN_BRANCH.match(" ".join(text for text in command.texts() if text not in PREFIXES)) is not None


def goes_on_with(commands, first, printers, depth=0):
    """The command after a failed one that uses its result: more work, a server, a push, a message of success."""
    words = without_prefix(first)
    other = None
    same = 3 if re.match(r"python|node\b|php\b|ruby\b", words[0]) else 2
    for command in commands[commands.index(first) + 1:]:
        texts = command.texts()
        if "condition" in command.parts and without_prefix(command)[:same] == words[:same]:
            return None   # migrate, then if ! migrate --check: the script asks for the result itself
        if texts and len(command.blocks) > depth and starts_in_branch(command, depth):
            return command, f"starts `{shown_command(command)}`"   # if debug: runserver, else: gunicorn
        if len(command.blocks) > depth or not texts or (texts[0] in COPIES and texts[:2] == first.texts()[:2]):
            continue
        if texts[0] == "exit" or re.match(r"set\b", texts[0]):
            return other
        plain = " ".join(texts[1:])
        if is_install(words) and is_install(without_prefix(command)):
            other = other or (command, f"runs `{shown_command(command)}`")   # a step that needs the packages says more
            continue
        if is_work(command) or server_command([text for text in texts if text not in PREFIXES])[0] or re.search(
                r"\b(?:tag|push|publish|commit|supervisord)\b", " ".join(texts[:3])) or UPLOAD.match(" ".join(texts)):
            return command, f"runs `{shown_command(command)}`"
        if command.name in printers and SUCCESS.search(plain) and not tells_error(plain) and " " in plain:
            return command, f"says \"{plain[:60]}\""
    return other


def check_ignored_failures(facts):
    """A script without set -e: its work fails, and the script goes on with the next step on top of it."""
    called = callers(facts)
    for path, script in shell_files(facts):
        if stops_in_its_shell(facts, path, script) or posixpath.basename(path) in sourced_names(facts):
            continue
        found = first_ignored(script)
        if found is not None:
            command, later, what = found
            place = called.get(path)
            sees = f"; {place[2]} {place[0]}:{place[1]} sees only the status of the last command" if place else ""
            yield Finding(CODE, "failure-not-seen", path, command.line,
                          f"no set -e: when `{shown_command(command)}` fails, the script goes on and {what} (line {later.line}){sees}",
                          "add set -e (bash: set -euo pipefail) at the top", [place[:2]] if place else ())


def first_ignored(script):
    """(command, the later command, what it does) of the first failure the script does not see, None without one."""
    everything = [command for command in script.commands if command.parent is None]
    printers = printing_names(script)
    groups = [(0, everything)]
    for name in sorted(main_functions(script)):
        groups.append((1, [command for command in everything if command.blocks and command.blocks[0].kind == "function"
                           and command.blocks[0].name == name]))
    for depth, commands in groups:
        for command, following in zip(commands, commands[1:]):
            if is_work(command) and is_unchecked(command, following, script, depth):
                found = goes_on_with(commands, command, printers, depth)
                if found is not None:
                    return (command, *found)
    return None


def tells_error(text):
    return not SUCCESS.search(text) and (ERROR_TEXT.search(text) is not None
                                         or MAYBE_ERROR.search(text) is not None and not NORMAL_END.search(text))


def check_error_exit(facts):
    """echo "error ..." and then a bare exit: the status is the one of echo, 0."""
    for path, script in shell_files(facts):
        previous = None
        for command in script.commands:
            if command.name == "exit" and len(command.words) == 1 and previous is not None and previous.name in ("echo", "printf") \
                    and previous.blocks == command.blocks and command.before in ("", ";", "\n", "&&") and previous.after != "|":
                text = " ".join(previous.texts()[1:])
                if tells_error(text):
                    yield Finding(CODE, "error-exits-with-zero", path, command.line,
                                  f"exit without a number after the message \"{text[:60]}\" gives the status of {previous.name}, 0: "
                                  "the caller sees a success", "write exit 1")
            previous = command


# -- loops and set -e --------------------------------------------------------------------------------------------------

def check_polling(facts):
    """until curl ...; do echo waiting; done: no pause, the loop takes a whole processor and floods the service."""
    for path, script in shell_files(facts):
        for block in script.blocks:
            if block.kind not in ("while", "until"):
                continue
            inside = [command for command in script.commands if block in command.blocks]
            condition = [command for command in inside if command.parts[command.blocks.index(block)] == "condition"]
            names = {posixpath.basename(command.name) for command in inside}
            if not condition or condition[0].name not in PROBES or names & PAUSES or any(
                    not command.words or not command.words[0].static for command in inside):
                continue
            if block.kind == "while" and not condition[0].negated or names & script.functions():
                continue
            if WAITS_ITSELF.search(" ".join(condition[0].texts())):
                continue
            yield Finding(CODE, "poll-without-pause", path, block.line,
                          f"the loop repeats {condition[0].name} without a pause until it succeeds: a processor is busy and the service gets a "
                          "request after each answer while it starts", "add sleep 1 to the body, and a limit of tries")


def check_counter(facts):
    """((count++)) under set -e with count=0: the value is 0, the status is 1, the script stops there."""
    for path, script in shell_files(facts):
        if not has_errexit(script):
            continue
        given = {}
        for command in script.commands:
            for name, value in command.assignments:
                given.setdefault(name, []).append((value.line, value.text))
        for number, line in enumerate(script.text.split("\n"), 1):
            match = re.match(r"\s*\(\(\s*(\w+)\s*\+\+\s*\)\)\s*(?:#.*|;.*)?\Z", line) or re.match(r"\s*let\s+\"?(\w+)\+\+\"?\s*\Z", line)
            before = [one for one in given.get(match.group(1), ()) if one[0] < number] if match else []
            if before and before[-1][1] == "0":
                name = match.group(1)
                yield Finding(CODE, "counter-stops-script", path, number,
                              f"{name} is 0 (line {before[-1][0]}): (({name}++)) returns the old value 0 as a failure and set -e stops "
                              "the script here", f"write {name}=$(({name} + 1))", [(path, before[-1][0])])


FINDERS = frozenset(("grep", "egrep", "fgrep", "which", "pgrep", "command", "type"))


def check_empty_test(facts):
    """x=$(grep ...) under set -e and then a test for an empty x: without a match the script has stopped already."""
    for path, script in shell_files(facts):
        if not has_errexit(script) or re.search(r"set \+e|trap ", script.text):
            continue
        pipefail = "pipefail" in script.text
        commands = script.commands
        for position, command in enumerate(commands):
            if command.words or len(command.assignments) != 1 or command.in_condition() or command.before in ("&&", "||"):
                continue
            name, value = command.assignments[0]
            inner = [one for one in commands if one.parent is command]
            if not re.match(r"\A[\"']?\$\(", value.raw) or not inner or any(one.after in ("||", "&&", ";", "\n") for one in inner):
                continue
            stopping = inner if pipefail else inner[-1:]
            finder = next((one for one in stopping if one.name in FINDERS), None)
            if finder is None or any("|| true" in one for one in (value.raw,)):
                continue
            test = next((one for one in commands[position + 1:position + 6] if one.parent is None and one.name in ("[", "[[", "test")), None)
            if test is None or not re.search(rf"-z \"?\$\{{?{name}\b|\"?\$\{{?{name}\}}?\"? ==? \"\"", " ".join(word.raw for word in test.words)):
                continue
            yield Finding(CODE, "empty-test-never-runs", path, test.line,
                          f"without a match {finder.name} on line {command.line} fails and set -e stops the script there: this test for an "
                          f"empty {name} never sees one", f"write {name}=$(... || true)", [(path, command.line)])


# -- files next to the script ------------------------------------------------------------------------------------------

def is_tested(script, word):
    """[ -f x ], [[ -f x ]] or test -f x stands in the script, with other quotes or braces, or with a variable for the path."""
    def plain(text):
        return re.sub(r"\$\{(\w+)\}", r"$\1", text.replace('"', "").replace("'", ""))
    names = [plain(word.raw)]
    names += ["$" + name for command in script.commands for name, value in command.assignments if plain(value.raw) == names[0]]
    text = plain(script.text)
    return any(re.search(r"(?:\[|\btest)\s[^\n;|&]*?-[efrsx]\s+" + re.escape(name) + r"(?![\w./-])(?!" + STOPS_WITHOUT_IT + ")", text) for name in names)


def check_sibling_files(facts):
    """"$SCRIPT_DIR/lib.sh" that is not in the repository."""
    project = facts.project
    for path, script in shell_files(facts):
        folder = path.rpartition("/")[0]
        own = {}
        for command in script.commands:
            pairs = list(command.assignments)
            for name, value in pairs:
                match = OWN_FOLDER.match(value.raw)
                if match and name not in own:
                    own[name] = join(folder, match.group("more") or "")
                elif name in own:
                    own[name] = None
        for command in script.commands:
            if command.in_condition() or command.inside("if", "case"):
                continue
            for word in command.words[:2] if command.name in ("source", ".", "bash", "sh", "python", "python3", "node") or not command.name else ():
                match = re.fullmatch(r"\"?(?:\$\{?(\w+)\}?|\$\(dirname \"?\$0\"?\)|\$\{BASH_SOURCE%/\*\})\"?/([\w./-]+\.(?:sh|bash|py|js|env))\"?", word.raw)
                if not match:
                    continue
                base = own.get(match.group(1)) if match.group(1) else folder
                target = join(base, match.group(2)) if base is not None else None
                if target is None or project.may_exist(target) or facts.may_be_made(match.group(2)):
                    continue
                if is_tested(script, word):
                    continue   # [ -f "$DIR/local.sh" ] && . "$DIR/local.sh": the file is optional
                yield Finding(CODE, "script-file-missing", path, word.line,
                              f"the script runs {match.group(2)} from its own folder, there is no {target} in the repository",
                              "name the file that exists")
