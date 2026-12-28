"""The contract between a PowerShell script of the repository and what starts it: Python (subprocess), Ansible (script, win_shell,
win_command, win_powershell), a CI file, another PowerShell script.

check_script_calls(checker) reads one changed file. A caller: every call of a .ps1 of the repository in it is compared
with the param block of that script. A script: every caller in the repository is compared with it, because the script that lost
a parameter breaks callers nobody changed. PowerShell itself says so only when the call runs.

A call that is built at run time (a list that grows, *args, @splat, a jinja block) is compared only by the names that are
written; a script found under several paths is reported only when the call fits none of them. Nothing is said about a script that
may be another one of the same name: a written folder the repository does not have, C:\\x\\a.ps1 that no line copies there.
"""
import ast
import codecs
import functools
import os
import posixpath
import re

from raccode.standards.ps_facts import constant, option, repository_root, tracked_files
from raccode.standards.ps_inner import HOST_OPTIONS_WITH_VALUE, POWERSHELL_PROGRAMS
from raccode.standards.ps_syntax import read_script

CHECK = "CHECK"   # review-check: allow DUPLICATE_CONSTANT the same severities as in core.py, this tool also runs alone
MAX_CALLER_SIZE = 1_000_000
CALLER_FILE = re.compile(r"(?i)\.(?:py|ya?ml|ps1|psm1)$")
YAML_KEY = re.compile(r"^(\s*)(?:-\s+)*(?:([\w.\-]+)\s*:(?:\s+|$))?(.*)$")
BLOCK_SCALAR = re.compile(r"^[|>][+-]?\d*\s*(?:#.*)?$")
JINJA_VALUE = re.compile(r"\{\{.*?\}\}", re.S)
JINJA_BLOCK = re.compile(r"\{%.*?%\}", re.S)
CI_VALUE = re.compile(r"\$\{\{.*?\}\}|\$\([\w.]+\)|\$\[\[.*?\]\]", re.S)
RUN_KEYS = re.compile(r"(?:^|\.)(?:script|win_shell|win_command|shell|command|raw|cmd|run|pwsh|powershell|inline|_raw_params|before_script|after_script)$")
COMMON_PARAMETERS = {"verbose", "debug", "erroraction", "ea", "warningaction", "wa", "informationaction", "infa", "errorvariable", "ev", "warningvariable", "wv",
                     "informationvariable", "iv", "outvariable", "ov", "outbuffer", "ob", "pipelinevariable", "pv", "progressaction", "proga", "vb", "db"}
SHOULD_PROCESS_PARAMETERS = {"whatif", "wi", "confirm", "cf"}
DELIVERS_FILE = r"(?im)^(?![^\n]*https?://)[^\n]*(?:\bsrc\b|\bsource|copy|upload|template|floppy|\bput\b|\bsend)[^\n]*(?<![\w-])"   # and the name of the script
DELIVERING_FILE = re.compile(r"(?i)(?:\.(?:ya?ml|json|hcl|ps1|psm1|py|rb|pp|xml|sh|cmd|bat|tf|toml)|dockerfile[^/]*)$")
JINJA_MARK = re.compile(r"\{%|(?<!\$)\{\{ [\w.]+(?: \|[^{}\n]*)? \}\}")   # a template: Ansible writes the param block
DOWNLOADS = re.compile(r"(?i)Invoke-WebRequest|Invoke-RestMethod|DownloadFile|Start-BitsTransfer|git\s+clone|\bcurl\b|\bwget\b|\biwr\b")
STARTS_PROGRAM = re.compile(r"subprocess\.(?:run|Popen|call|check_call|check_output|getoutput|getstatusoutput)$|os\.(?:system|popen|startfile)$"
                            r"|asyncio\.create_subprocess_(?:shell|exec)$")
DESTINATION = re.compile(r"(?i)\bdest(?:ination)?\b[\"']?\s*[:=]\s*[\"']?([^\"'\n#]+)")
TASK_START = re.compile(r"\s*-\s")
PYTHON_OPTION = re.compile(r"-[A-Za-z]\w*:?$")
VALUE = "value"   # stands for a value that is known only at run time


class Call:
    """One start of a script: path as written, its line, names of the parameters, number of values without a name."""

    def __init__(self, path, line, last_line, names, positional, is_complete):
        self.path = path.replace("\\", "/")
        self.line = line
        self.last_line = last_line
        self.names = names
        self.positional = positional
        self.is_complete = is_complete   # everything the script gets is written here


def is_of_script(variable):
    """$args of the script itself: a function and a script block have their own."""
    return not any(parent.kind in ("function", "scriptblock") for parent in variable.parents())


class Contract:
    """What a script takes: its param block."""

    def __init__(self, text):
        script = read_script(text)
        parameters = script.parameters
        self.names, self.mandatory = {}, []
        attributes = [attribute for parameter in parameters for attribute in parameter.attributes]
        self.is_open = script.problems > 0 or JINJA_MARK.search(text) is not None or any(node.kind == "variable" and node.name in ("args", "input") and is_of_script(node) for node in script.nodes) \
            or any(attribute.named and "valuefromremainingarguments" in attribute.named for attribute in attributes) or "dynamicparam" in text.lower()
        for parameter in parameters:
            self.names[parameter.name] = parameter
            for attribute in parameter.attributes:
                if attribute.name == "alias":
                    self.names.update({constant(item).lower(): parameter for item in attribute.items if constant(item)})
            if self.is_always_needed(parameter):
                self.mandatory.append(parameter)
        self.line = parameters[0].line if parameters else 1
        self.last_line = parameters[-1].last_line if parameters else 1

    @staticmethod
    def is_always_needed(parameter):
        """Mandatory in every parameter set and without a value from the pipeline."""
        found = [attribute for attribute in parameter.attributes if attribute.name == "parameter"]
        if not found:
            return False
        for attribute in found:
            value = attribute.named.get("mandatory", "absent")
            is_off = value == "absent" or value is not None and value.kind == "variable" and value.name == "false"
            if is_off or "parametersetname" in attribute.named or "valuefrompipeline" in attribute.named:
                return False
        return True

    def takes(self, name):
        name = name.lower()
        return any(known.startswith(name) for known in (*self.names, *COMMON_PARAMETERS, *SHOULD_PROCESS_PARAMETERS))

    def unknown(self, call):
        """The names of the call the script has no parameter for."""
        return [] if self.is_open else [name for name in call.names if not self.takes(name)]

    def missing(self, call):
        """The mandatory parameters the call leaves out."""
        if not call.is_complete or call.positional:
            return []
        given = [name.lower() for name in call.names]
        return [parameter.text for parameter in self.mandatory
                if not any(self.names.get(name) is parameter or parameter.name.startswith(name) for name in given)]


# ---------- calls in a command text ----------

def calls_in_script(script, first_line=1, is_complete=True):
    """Calls of .ps1 files among the commands of a PowerShell text; first_line: where the text starts in its file."""
    found = []
    for command in script.commands:
        line, last_line = first_line + command.line - 1, first_line + command.last_line - 1
        items = [item for item in command.items if item.kind != "redirect"]
        written = path_text(command.target)
        if written.lower().endswith(".ps1"):
            if command.word != "." or items:
                found.append(call_of(written, items, line, last_line, is_complete))
        elif (command.name or "").replace("\\", "/").split("/")[-1] in POWERSHELL_PROGRAMS:
            found.extend(calls_of_host(items, line, last_line, is_complete))
        elif command.name in ("start-process", "saps"):
            program, arguments = option(command, "filepath")[1], option(command, "argumentlist")[1]
            if program is None and items and items[0].kind == "string":
                program = items[0]
            if path_text(program).lower().split("/")[-1] in POWERSHELL_PROGRAMS and arguments is not None:
                parts = arguments.items if arguments.kind == "array" else [arguments]
                is_written = all(part.kind == "string" for part in parts)
                text = "powershell " + " ".join(path_text(part) if part.kind == "string" else VALUE for part in parts)
                found.extend(calls_in_script(read_script(text), line, is_complete and is_written))
    return found


def path_text(node):
    """The path a node names: a string, or the constant end of Join-Path and of a string put together from parts."""
    if node is None:
        return ""
    if node.kind == "string":
        return node.text.replace("\\", "/")
    if node.kind == "paren" and len(node.items) == 1:
        inner = node.items[0]
        inner = inner.items[0] if inner.kind == "pipeline" and len(inner.items) == 1 else inner
        if inner.kind == "command" and inner.name == "join-path":
            parts = [item for item in inner.items if item.kind == "string"]
            is_own_folder = any(item.kind == "variable" and item.name == "psscriptroot" for item in inner.items) and len(parts) == 1
            return ("$PSScriptRoot/" if is_own_folder else "$folder/") + parts[-1].text.replace("\\", "/").lstrip("/") if parts else ""
        if inner.kind == "binary" and inner.items[-1].kind == "string":
            return "$folder/" + inner.items[-1].text.replace("\\", "/").lstrip("/")
    return ""


def is_splat(item):
    return item.kind == "variable" and item.word == "splat"


def call_of(path, items, line, last_line, is_complete):
    names, positional, index = [], 0, 0
    while index < len(items):
        item = items[index]
        index += 1
        if is_splat(item):
            is_complete = False
        elif item.kind != "option":
            positional += 1
        else:
            names.append(item.text)
            if item.value is None and index < len(items) and items[index].kind != "option" and not is_splat(items[index]):
                index += 1
    return Call(path, line, last_line, names, positional, is_complete)


def calls_of_host(items, line, last_line, is_complete):
    """powershell.exe -NoProfile -File x.ps1 -Name value, or -Command "& x.ps1 -Name value"."""
    index = 0
    while index < len(items):
        item = items[index]
        index += 1
        if item.kind == "option":
            if "command".startswith(item.name) or item.name == "commandwithargs":
                rest = items[index:]
                if len(rest) == 1 and rest[0].kind == "string" and rest[0].word != "bare":
                    return calls_in_script(read_script(rest[0].text), line, is_complete)
                if rest and path_text(rest[0]).lower().endswith(".ps1"):
                    return [call_of(path_text(rest[0]), rest[1:], line, last_line, is_complete)]
                return []
            if item.name in HOST_OPTIONS_WITH_VALUE and item.value is None:
                index += 1
        elif path_text(item).lower().endswith(".ps1"):
            return [call_of(path_text(item), items[index:], line, last_line, is_complete)]
        else:
            return []
    return []


# ---------- calls in YAML ----------

def yaml_texts(text):
    """[(key, line of the text, text)] of the scalars that name a .ps1: one line, a folded or a literal block."""
    lines, found, index, key_above = text.split("\n"), [], 0, ""
    while index < len(lines):
        line = lines[index]
        match = YAML_KEY.match(line)
        key, value = (match.group(2) or "").lower(), match.group(3).strip()
        if key and not value:
            key_above = key
        indent = len(line) - len(line.lstrip(" "))
        index += 1
        if line.lstrip().startswith("#") or not value:
            continue
        start, taken, is_block = index, [], BLOCK_SCALAR.match(value)
        while index < len(lines) and (not lines[index].strip() or len(lines[index]) - len(lines[index].lstrip(" ")) > indent):
            if not is_block and (re.match(r"\s*(?:-\s|[\w.\-]+\s*:(?:\s|$)|#)", lines[index]) or not lines[index].strip()):
                break
            taken.append(lines[index])
            index += 1
        if is_block:
            joined, first_line = (" " if value[0] == ">" else "\n").join(taken), start + 1
        else:
            joined, first_line = " ".join([unquoted(value) if not taken else value] + [part.strip() for part in taken]), start
        if ".ps1" in joined.lower():
            found.append((key or key_above, first_line, joined))
    return found


def unquoted(value):
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1].replace("\\\\", "\\").replace('\\"', '"') if value[0] == '"' else value[1:-1].replace("''", "'")
    return value


def calls_in_yaml(text):
    found = []
    for key, line, value in yaml_texts(text):
        if not RUN_KEYS.search(key):
            continue
        is_complete = not JINJA_BLOCK.search(value) and "omit" not in value
        plain = JINJA_BLOCK.sub(" ", CI_VALUE.sub(VALUE, JINJA_VALUE.sub(VALUE, value)))
        found.extend(calls_in_script(read_script(plain), line, is_complete))
    return found


# ---------- calls in Python ----------

def calls_in_python(text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    names, grown, sums = {}, set(), set()   # names: the values a name is given, SCRIPT = ROOT / "tools" / "x.ps1"
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            names.setdefault(node.targets[0].id, []).append(node.value)
        elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
            grown.add(node.target.id)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("extend", "append", "insert") and isinstance(node.func.value, ast.Name):
            grown.add(node.func.value.id)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            sums.update((id(node.left), id(node.right)))
    run_texts = texts_that_run(tree, names)
    unfinished = sums | {id(value) for name in grown for value in names.get(name, ())}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            found.extend(calls_in_list(node, names, id(node) in unfinished))
        elif isinstance(node, (ast.Constant, ast.JoinedStr)) and id(node) in run_texts:
            command = python_text(node, names)
            if re.search(r"(?i)\b(?:powershell|pwsh)(?:\.exe)?\b.*\.ps1\b", command) and "\n" not in command.strip():
                found.extend(Call(call.path, node.lineno, node.end_lineno, call.names, call.positional, False) for call in calls_in_script(read_script(command)))
    return found


def texts_that_run(tree, names):
    """id of the strings that reach a call that starts a program: written in it, in its list, or in a variable it gets."""
    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update({alias.asname or alias.name: alias.name for alias in node.names})
        elif isinstance(node, ast.ImportFrom):
            imported.update({alias.asname or alias.name: f"{node.module}.{alias.name}" for alias in node.names})
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.value.id if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) else ""
        called = imported.get(name, "") + ("." + node.func.attr if isinstance(node.func, ast.Attribute) else "")
        if not STARTS_PROGRAM.match(called):
            continue
        for value in [*node.args, *(keyword.value for keyword in node.keywords if keyword.arg in ("args", "cmd", "command"))]:
            for given in names.get(value.id, ()) if isinstance(value, ast.Name) else [value]:
                found.update(id(part) for part in ast.walk(given))
    return found


def calls_in_list(node, names, is_unfinished):
    """["powershell", "-File", script, "-Name", value]"""
    texts = [python_text(item, names) for item in node.elts]
    index = next((position for position, value in enumerate(texts) if value.lower().endswith(".ps1")), None)
    if index is None or not any(value.replace("\\", "/").split("/")[-1].lower() in POWERSHELL_PROGRAMS for value in texts[:index]):
        return []
    given, positional, rest = [], 0, texts[index + 1:]
    while rest:
        value = rest.pop(0)
        if not PYTHON_OPTION.match(value):
            positional += 1
            continue
        given.append(value[1:].rstrip(":"))
        if rest and not PYTHON_OPTION.match(rest[0]):
            rest.pop(0)
    has_unknown_part = any(isinstance(item, (ast.Starred, ast.IfExp)) for item in node.elts[index + 1:])
    return [Call(texts[index], node.lineno, node.end_lineno, given, positional, not is_unfinished and not has_unknown_part)]


def python_text(node, names, steps=3):
    """The text of an expression, "value" in the place of what is not written: str(ROOT / "x.ps1") gives "value/x.ps1"."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else VALUE
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else python_text(part.value, names, steps - 1) for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
        return python_text(node.left, names, steps) + ("/" if isinstance(node.op, ast.Div) else "") + python_text(node.right, names, steps)
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("resolve", "as_posix", "absolute"):
            return python_text(node.func.value, names, steps)
        if node.args:
            return "/".join(python_text(argument, names, steps) for argument in node.args)
    if isinstance(node, ast.Name) and steps > 0 and len(names.get(node.id, ())) == 1:
        return python_text(names[node.id][0], names, steps - 1)
    return VALUE


# ---------- the repository ----------

@functools.lru_cache(maxsize=4096)
def file_text(path):
    try:
        if os.path.getsize(path) > MAX_CALLER_SIZE:
            return ""
        with open(path, "rb") as source:
            content = source.read()
    except OSError:
        return ""
    encoding = "utf-16" if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
    return content.decode(encoding, errors="replace").replace("\r\n", "\n")


@functools.lru_cache(maxsize=2048)
def calls_in_file(path):
    text, lowered = file_text(path), path.lower()
    if ".ps1" not in text.lower():
        return ()
    if lowered.endswith(".py"):
        return tuple(calls_in_python(text))
    if lowered.endswith((".yml", ".yaml")):
        return tuple(calls_in_yaml(text))
    return tuple(calls_in_script(read_script(text)))


@functools.lru_cache(maxsize=2048)
def contract_of(path):
    return Contract(file_text(path))


@functools.lru_cache(maxsize=8)
def scripts_by_name(root):
    found = {}
    for name in tracked_files(root):
        if name.lower().endswith(".ps1"):
            found.setdefault(name.lower().rsplit("/", 1)[-1], []).append(name)
    return found


def common_length(first, second):
    length = 0
    for one, other in zip(first, second):
        if one != other:
            break
        length += 1
    return length


@functools.lru_cache(maxsize=256)
def is_delivered(root, name, folder=None):
    """Some line of the repository copies the script to where it runs: src: files/x.ps1, Copy-Item .\\x.ps1, COPY x.ps1.
    folder: the call names this folder, and a copy whose written destination is another one does not count."""
    wanted = re.compile(DELIVERS_FILE + re.escape(name) + r"\b")
    for path in tracked_files(root):
        text = file_text(os.path.join(root, path)) if DELIVERING_FILE.search(path) else ""
        if name not in text.lower():
            continue
        for match in wanted.finditer(text):
            destination = destination_near(text, match.end())
            if folder is None or not destination or folder in (destination, posixpath.dirname(destination) if destination.endswith("/" + name) else destination):
                return True
    return False


def destination_near(text, position):
    """The dest: of the task the line stands in, as calls write paths; "" when it is not written."""
    lines, number = text.split("\n"), text.count("\n", 0, position)
    first = last = number
    while first > 0 and number - first < 8 and not TASK_START.match(lines[first]) and lines[first].strip():
        first -= 1
    while last + 1 < len(lines) and last - number < 8 and not TASK_START.match(lines[last + 1]) and lines[last + 1].strip():
        last += 1
    found = DESTINATION.search("\n".join(lines[first:last + 1]))
    return plain_path(JINJA_VALUE.sub(VALUE, found.group(1))) if found else ""


def plain_path(path):
    return re.sub(r"/+", "/", path.strip().replace("\\", "/")).rstrip("/").lower()


def may_be_same_script(root, caller, written, candidate):
    """The written path can be this file of the repository. The folders that are written must be its folders; a path on a disk of the
    machine that runs it, or below a folder known only at run time, needs a line that brings the script there."""
    parts = [part for part in written.lower().split("/") if part != "."]
    folders = candidate.lower().split("/")[:-1]
    name = parts.pop()
    if parts and parts[0] in ("$psscriptroot", "${psscriptroot}"):
        return posixpath.normpath(posixpath.join(posixpath.dirname(caller.lower()), *parts[1:], name)) == candidate.lower()
    is_absolute = re.match(r"[a-z]:|/|\$\{?env:|%\w+%|~", written.lower()) is not None and not written.startswith("//value")
    folder = plain_path(written.rsplit("/", 1)[0]) if is_absolute else None
    while parts:
        part = parts.pop()
        if part == ".." or part == "":
            break
        if "$" in part or VALUE in part or "%" in part or ":" in part:
            if is_absolute or caller.lower().endswith((".yml", ".yaml")):
                return is_delivered(root, name, folder)
            return not DOWNLOADS.search(file_text(os.path.join(root, caller)))
        if not folders and len(candidate.split("/")) > 1:
            return True   # C:\\work\\repository\\tools\\x.ps1: all the folders of the script are there
        if not folders or folders.pop() != part:
            return is_absolute and is_delivered(root, name, folder)
    return not is_absolute or is_delivered(root, name, folder)


def scripts_of(root, caller, call):
    """The scripts of the repository a call may start: those whose path shares the longest end with the written one, among them
    the ones nearest to the caller."""
    candidates = [name for name in scripts_by_name(root).get(call.path.lower().rsplit("/", 1)[-1], []) if may_be_same_script(root, caller, call.path, name)]
    if len(candidates) < 2:
        return candidates
    written = [part for part in call.path.lower().split("/") if part not in (".", "..", "")]
    ends = [common_length(reversed(written), reversed(name.lower().split("/"))) for name in candidates]
    candidates = [name for name, length in zip(candidates, ends) if length == max(ends)]
    nearness = [common_length(caller.lower().split("/"), name.lower().split("/")) for name in candidates]
    return [name for name, length in zip(candidates, nearness) if length == max(nearness)]


def broken_calls(root, caller, call):
    """[(sub-rule, names, script)] of one call: what every script it may start has no place for."""
    scripts = scripts_of(root, caller, call)
    contracts = [contract_of(os.path.join(root, name)) for name in scripts]
    unknown = [contract.unknown(call) for contract in contracts]
    missing = [contract.missing(call) for contract in contracts]
    found = [("unknown-parameter", unknown[0], scripts[0])] if scripts and all(unknown) else []
    return found + ([("missing-mandatory", missing[0], scripts[0])] if scripts and all(missing) else [])


@functools.lru_cache(maxsize=256)
def callers_of(root, name):
    return tuple(caller for caller in tracked_files(root) if CALLER_FILE.search(caller) and name in file_text(os.path.join(root, caller)).lower())


def is_meant_to_fail(path, call):
    """{ & x.ps1 -Wrong 1 } | Should -Throw"""
    lines = file_text(path).split("\n")[call.line - 1:call.last_line + 2]
    return any(re.search(r"(?i)\bShould\b.*\bThrow\b|assertRaises|pytest\.raises", line) for line in lines)


def check_script_calls(checker):
    """The calls a changed file makes, and the callers of a changed script whose param block changed."""
    path = os.path.abspath(checker.file_path)
    root = repository_root(os.path.dirname(path))
    if not root or not CALLER_FILE.search(path):
        return
    relative = os.path.relpath(path, root).replace(os.sep, "/")
    for call in calls_in_file(path):
        if checker.is_changed(call.line, call.last_line) and not is_meant_to_fail(path, call):
            for sub_rule, names, script in broken_calls(root, relative, call):
                add_broken_call(checker, call.line, sub_rule, names, script, "this call")
    contract = contract_of(path) if path.lower().endswith(".ps1") else None
    if contract is None or not checker.is_changed(contract.line, contract.last_line):
        return
    name = os.path.basename(path).lower()
    for caller in callers_of(root, name):
        for call in calls_in_file(os.path.join(root, caller)):
            if call.path.lower().rsplit("/", 1)[-1] == name and caller != relative and not is_meant_to_fail(os.path.join(root, caller), call) \
                    and relative in scripts_of(root, caller, call):
                for sub_rule, names, script in broken_calls(root, caller, call):
                    add_broken_call(checker, contract.line, sub_rule, names, script, f"{caller}:{call.line}")


def add_broken_call(checker, line, sub_rule, names, script, place):
    shown = ", ".join("-" + name for name in names)
    if sub_rule == "unknown-parameter":
        checker.add(CHECK, line, "PS_SCRIPT_CALL", f"{place} passes {shown}, {script} has no such parameter", sub_rule="unknown-parameter")
    else:
        checker.add(CHECK, line, "PS_SCRIPT_CALL", f"{place} leaves out mandatory {shown} of {script}", sub_rule="missing-mandatory")
