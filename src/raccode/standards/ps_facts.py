"""Facts about one PowerShell script and its repository that the rules of ps_rules.py ask for: what a command gets, where a
value comes from, which PowerShell runs the file, whether it is a test, a sample or a lab.
"""
import functools
import os
import re
import subprocess

from raccode.standards.ps_syntax import read_script

GIT_SECONDS = 60
MAX_STEPS = 5   # assignments a value is followed back over
README_HEAD_LENGTH = 1500
MAX_CI_FILES = 400
MAX_CI_FILE_SIZE = 400_000
ALIASES = {
    "iwr": "invoke-webrequest", "wget": "invoke-webrequest", "curl": "invoke-webrequest", "irm": "invoke-restmethod",
    "sleep": "start-sleep", "ri": "remove-item", "rm": "remove-item", "rmdir": "remove-item", "rd": "remove-item", "del": "remove-item",
    "erase": "remove-item", "icm": "invoke-command", "nsn": "new-pssession", "etsn": "enter-pssession", "saps": "start-process",
    "start": "start-process", "ipmo": "import-module", "iex": "invoke-expression", "?": "where-object", "where": "where-object",
    "%": "foreach-object", "foreach": "foreach-object", "sls": "select-string", "sp": "set-itemproperty", "si": "set-item", "cd": "set-location",
    "chdir": "set-location", "sl": "set-location", "pushd": "push-location", "gc": "get-content", "cat": "get-content", "type": "get-content",
    "echo": "write-output", "write": "write-output", "gci": "get-childitem", "ls": "get-childitem", "dir": "get-childitem", "sasv": "start-service",
    "spsv": "stop-service", "kill": "stop-process", "spps": "stop-process", "ni": "new-item", "md": "new-item", "mkdir": "new-item",
}
# switches: the value after them is an argument of its own
SWITCHES = {"force", "recurse", "usebasicparsing", "passthru", "wait", "asplaintext", "whatif", "confirm", "verbose", "debug", "allowclobber",
            "skippublishercheck", "allowprerelease", "append", "noclobber", "nonewline", "asjob", "asstring", "asbytestream", "raw", "quiet",
            "nonewwindow", "usenewenvironment", "usessl", "enablenetworkaccess", "acceptlicense", "simplematch", "casesensitive", "notmatch",
            "allmatches", "list", "skipcertificatecheck", "usedefaultcredentials", "asynchronous", "dynamic", "useculture", "skipeditioncheck",
            "global", "disablenamechecking", "resume"}
TEST_PATH = re.compile(r"(?i)(?:^|/)(?:tests?|specs?|pester|fixtures?|mocks?)/|\.tests?\.ps1$")
TEST_COMMANDS = {"describe", "context", "it", "beforeall", "aftereach", "beforeeach", "afterall"}
WALKTHROUGH_PATH = re.compile(r"(?i)(?:^|/)(?:scenarios?|walkthroughs?|hands-?on-?labs?)/")   # run by a person step by step on the machines of a demo
ANSIBLE_MODULE = re.compile(r"(?im)^[ \t]*#(?:AnsibleRequires\b|Requires\b[^\n]*\bAnsible\.)")
README_FILE = re.compile(r"(?i)(?:^|/)readme[^/]*\.(?:md|rst|txt)$")
SAMPLE_PATH = re.compile(r"(?i)(?:^|/)(?:[\w-]*[_-])?(?:examples?|samples?|samplescripts|demos?|tutorials?|docs?|workshops?|playground)/|(?:^|/)(?:examples?|samples?|demo)[\w.-]*\.ps1$")
NOT_WINDOWS_PATH = re.compile(r"(?i)(?:^|/)(?:linux|ubuntu|macos|darwin|osx|alpine|debian)(?:[-_.][\w.-]*)?/")
REQUIRES_7 = re.compile(r"(?im)^[ \t]*#Requires\b[^\n]*(?:-Version[ \t]+[\"']?[67]|-PSEdition[ \t]+[\"']?Core)")
PWSH_SHEBANG = re.compile(r"\A#![^\n]*\bpwsh\b")
MANIFEST_7 = re.compile(r"(?im)^[ \t]*PowerShellVersion[ \t]*=[ \t]*[\"'][67]")
MANIFEST_EDITIONS = re.compile(r"(?im)^[ \t]*CompatiblePSEditions[ \t]*=([^\n]*)")
CI_FILE = re.compile(r"(?i)(?:^|/)(?:\.github/(?:workflows|actions)/.*\.ya?ml|action\.ya?ml|\.gitlab-ci[^/]*\.ya?ml|azure-pipelines[^/]*\.ya?ml|appveyor\.ya?ml|"
                     r"\.azure[\w-]*/.*\.ya?ml|\.pipelines?/.*\.ya?ml|dockerfile[^/]*|makefile|package\.json|[^/]*\.sh)$")
LAB_README = re.compile(r"(?i)(?<![\w-])(?:labs?|homelab|sandbox|detection[ -]?lab|vulnerable)(?![\w-])|(?m:^#[ \t]+(?!\S*(?:git|mat|col)lab)[\w-]*lab(?!\w))")
README_BADGE = re.compile(r"\[?!\[[^\]]*\]\([^)]*\)(?:\]\([^)]*\))?|<[^>]+>")
# a machine that is built, used and thrown away: a CI runner, an image, a virtual machine of packer or vagrant
MACHINE_IMAGE_PATH = re.compile(r"(?i)(?:^|/)(?:\.github|\.gitlab|\.azure[\w-]*|appveyor|packer|vagrant|image-scripts|images?)/")
MODULE_COMMAND = re.compile(r"(?i)^[\w.]+\\([a-z]+-\w+)$")


# ---------- the repository ----------

@functools.lru_cache(maxsize=4096)
def repository_root(folder):
    """The folder with .git above the folder, "" outside a repository. Not git rev-parse: inside a hook GIT_DIR is set, and git
    answers with the folder it was asked in."""
    folder = os.path.abspath(folder)
    while True:
        if os.path.exists(os.path.join(folder, ".git")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return ""
        folder = parent


@functools.lru_cache(maxsize=8)
def tracked_files(root):
    """Paths of the repository with / between the folders."""
    if not root:
        return ()
    environment = {name: value for name, value in os.environ.items() if name not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}   # set in a hook
    try:
        done = subprocess.run(["git", "-C", root, "-c", "core.quotepath=off", "ls-files", "-z"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, timeout=GIT_SECONDS, env=environment)
    except (OSError, subprocess.TimeoutExpired):
        return ()
    return tuple(name for name in done.stdout.decode("utf-8", errors="replace").split("\0") if name)


@functools.lru_cache(maxsize=2048)
def text_of(path):
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as source:
            return source.read(MAX_CI_FILE_SIZE)
    except OSError:
        return ""


@functools.lru_cache(maxsize=8)
def ci_texts(root):
    paths = [name for name in tracked_files(root) if CI_FILE.search(name)][:MAX_CI_FILES]
    return [("pwsh\n" if ".github/" in name else "") + text_of(os.path.join(root, name)) for name in paths]   # pwsh runs the steps of GitHub Actions on Windows


@functools.lru_cache(maxsize=8)
def is_lab_repository(root):
    """The README says in its first paragraphs that the repository builds a lab: machines made to be broken and deleted."""
    if not root:
        return False
    name = next((name for name in tracked_files(root) if re.match(r"(?i)readme(?:\.\w+)?$", name)), None)
    return bool(name and LAB_README.search(README_BADGE.sub("", text_of(os.path.join(root, name)))[:README_HEAD_LENGTH]))


@functools.lru_cache(maxsize=8)
def session_settings(root):
    """What some PowerShell file of the repository, tests aside, sets for the whole session: "tls" and "progress". A function file
    has it from the script that loads it."""
    texts = [text_of(os.path.join(root, name)) for name in tracked_files(root) if name.lower().endswith((".ps1", ".psm1")) and not TEST_PATH.search(name)]
    found = {"tls"} if any(re.search(r"(?i)SecurityProtocol\s*=", text) for text in texts) else set()
    return found | ({"progress"} if any(re.search(r"(?i)\$global:ProgressPreference\s*=", text) for text in texts) else set())


@functools.lru_cache(maxsize=1024)
def manifest_wants_7(folder, root):
    """The module manifest of the folder or of a folder above it asks for PowerShell 7 or names only the Core edition."""
    while folder:
        try:
            names = sorted(name for name in os.listdir(folder) if name.lower().endswith(".psd1"))
        except OSError:
            names = []
        for name in names:
            text = text_of(os.path.join(folder, name))
            if re.search(r"(?i)ModuleVersion", text):
                editions = MANIFEST_EDITIONS.search(text)
                return bool(MANIFEST_7.search(text) or editions and re.search("(?i)core", editions.group(1)) and not re.search("(?i)desktop", editions.group(1)))
        if folder == root or os.path.dirname(folder) == folder:
            return False
        folder = os.path.dirname(folder)
    return False


# ---------- one command ----------

def command_name(command):
    """The name of the called command: aliases and Module\\Name resolved, "" for & $variable."""
    name = command.name or ""
    module = MODULE_COMMAND.match(name)
    name = module.group(1) if module else name
    return ALIASES.get(name, name)


@functools.lru_cache(maxsize=256)
def repository_calls(root, function_name):
    """[(script, command)] of the calls of a function in the PowerShell files of the repository, tests aside."""
    found, name = [], function_name.lower()
    for path in tracked_files(root):
        if path.lower().endswith((".ps1", ".psm1")) and not TEST_PATH.search(path):
            text = text_of(os.path.join(root, path))
            if name in text.lower():
                script = read_script(text)
                found.extend((script, command) for command in script.commands if command.name == name)
    return found


@functools.lru_cache(maxsize=8)
def readme_texts(root):
    return [text_of(os.path.join(root, name)) for name in tracked_files(root) if README_FILE.search(name)][:MAX_CI_FILES]


def is_switch(name):
    """-Force and its beginnings (-fo): the next word is an argument of its own."""
    return name in SWITCHES or len(name) > 1 and any(switch.startswith(name) for switch in ("force", "recurse"))


def pairs(command):
    """[(option name or None, value node or None)] in order: -Path $x gives ("path", $x), a positional value (None, $x)."""
    found, items, index = [], [item for item in command.items if item.kind != "redirect"], 0
    while index < len(items):
        item = items[index]
        index += 1
        if item.kind != "option":
            found.append((None, item))
        elif item.value is not None:
            found.append((item.name, item.value))
        elif index < len(items) and items[index].kind != "option" and not is_switch(item.name):
            found.append((item.name, items[index]))
            index += 1
        else:
            found.append((item.name, None))
    return found


def option(command, *names):
    """(True, value) of the first option with one of the names or a clear beginning of it (-Out for -OutFile); (False, None)."""
    for given, value in pairs(command):
        if given and any(given == name or len(given) > 2 and name.startswith(given) for name in names):
            return True, value
    return False, None


def has_option(command, *names):
    return option(command, *names)[0]


def positional(command):
    return [value for name, value in pairs(command) if name is None]


def is_true(value):
    return value is None or value.kind == "variable" and value.name == "true" or value.kind in ("number", "string") and (value.text or "").lower() in ("1", "true")


def is_false(value):
    return value is not None and (value.kind == "variable" and value.name == "false" or value.kind in ("number", "string") and (value.text or "").lower() in ("0", "false"))


def constant(node):
    """The text of a string or a bare word without variables, None for anything else."""
    if node is not None and node.kind == "string" and not node.items:
        return node.text
    if node is not None and node.kind == "cast":
        return constant(node.value)
    if node is not None and node.kind == "paren" and node.word == "(" and node.items and len(node.items) == 1:
        inner = node.items[0]
        return constant(inner.items[0]) if inner.kind == "pipeline" and len(inner.items) == 1 else None
    return None


def simple_value(node):
    """The expression a statement or parentheses consist of: ($x) and @($x) give $x."""
    while node is not None:
        if node.kind == "pipeline" and len(node.items) == 1:
            node = node.items[0]
        elif node.kind == "paren" and len(node.items) == 1:
            node = node.items[0]
        elif node.kind == "cast":
            node = node.value
        else:
            return node
    return None


# ---------- one file ----------

class ScriptFacts:
    """The tree of a file with the questions about its place, its variables and its scopes."""

    def __init__(self, path, text):
        self.path = path.replace("\\", "/")
        self.text = text
        self.script = read_script(text)
        self.root = repository_root(os.path.dirname(os.path.abspath(path)))
        self._assignments = None
        self.own_functions = {function.name.lower(): function for function in self.script.functions}

    # ----- the place of the file -----

    @functools.cached_property
    def relative(self):
        """The path from the root of the repository."""
        if not self.root:
            return self.path
        return os.path.relpath(os.path.abspath(self.path), self.root).replace(os.sep, "/")

    @functools.cached_property
    def is_test(self):
        return bool(TEST_PATH.search(self.relative)) or any(command.name in TEST_COMMANDS and len(command.items) > 1 and command.items[-1].kind == "scriptblock"
                                                            for command in self.script.commands)

    @functools.cached_property
    def is_sample(self):
        """An example a person reads or runs piece by piece: its folder says so, or the script stops before it does anything."""
        first = self.script.root.body.items[0] if self.script.root.body.items else None
        return bool(SAMPLE_PATH.search(self.relative)) or first is not None and first.kind == "flow" and first.word in ("break", "return", "exit") and len(self.script.commands) > 1

    @functools.cached_property
    def is_lab(self):
        return is_lab_repository(self.root)

    @functools.cached_property
    def is_machine_image(self):
        return MACHINE_IMAGE_PATH.search(self.relative) is not None

    @functools.cached_property
    def is_ansible_module(self):
        """It does what the parameters of a task say: the playbook decides, not this file."""
        return ANSIBLE_MODULE.search(self.text) is not None

    @functools.cached_property
    def is_walkthrough(self):
        return WALKTHROUGH_PATH.search(self.relative) is not None

    @functools.cached_property
    def is_library(self):
        """Only functions: another script loads the file and sets the preferences."""
        return self.path.lower().endswith(".psm1") or bool(self.script.functions) and not self.script.parameters \
            and all(node.kind == "function" for node in self.script.root.body.items)

    @functools.cached_property
    def runs_in_7(self):
        """Not Windows PowerShell 5.1: the file says it, uses syntax 5.1 cannot read, lies in a Linux or macOS folder, belongs to a
        module for 7, or the CI of the repository starts it with pwsh."""
        if REQUIRES_7.search(self.text) or PWSH_SHEBANG.search(self.text) or NOT_WINDOWS_PATH.search(self.relative):
            return True
        for node in self.script.nodes:
            if node.kind == "binary" and any(name in ("?", "??") for name in node.names) or node.kind == "pipeline" and node.word in ("&&", "||") \
                    or node.kind == "assign" and node.word == "??=" or node.kind == "command" and command_name(node) == "foreach-object" and has_option(node, "parallel"):
                return True
        if manifest_wants_7(os.path.dirname(os.path.abspath(self.path)), self.root):
            return True
        name = os.path.basename(self.path)
        if self.root and any(re.search(r"\bpwsh\b[^\n]*[\s/\\.]" + re.escape(name), text) for text in readme_texts(self.root) if name in text):
            return True
        mentions = [text for text in ci_texts(self.root) if name in text] if self.root else []
        return bool(mentions) and all(re.search(r"\bpwsh\b", text) and not re.search(r"(?i)shell:\s*[\"']?powershell\b|\bpowershell(?:\.exe)?\s+-[^\n]*" + re.escape(name), text)
                                      for text in mentions)

    # ----- scopes and values -----

    @staticmethod
    def function_of(node):
        """The function around the node, None at the level of the script."""
        for parent in node.parents():
            if parent.kind == "function":
                return parent
        return None

    @property
    def assignments(self):
        """{(function node or None, variable name): [assign nodes]}"""
        if self._assignments is None:
            self._assignments = {}
            for node in self.script.nodes:
                if node.kind != "assign":
                    continue
                target = node.target
                while target is not None and target.kind == "cast":
                    target = target.value
                for part in target.items if target is not None and target.kind == "array" else [target]:
                    if part is not None and part.kind == "variable":
                        self._assignments.setdefault((self.function_of(node), part.name), []).append(node)
        return self._assignments

    def parameter_of(self, variable):
        """The parameter a variable is, None when it is not one."""
        for parent in variable.parents():
            if parent.kind in ("function", "scriptblock", "script"):
                found = next((item for item in parent.parameters or [] if item.name == variable.name), None)
                if found is not None:
                    return found
                if parent.kind == "function" and variable.word not in ("script", "global") and (parent, variable.name) in self.assignments:
                    return None
        return None

    def values_of(self, variable):
        """The assignments of a variable that stand before this use, nearest scope first; None when nothing is known."""
        function = self.function_of(variable)
        for scope in dict.fromkeys((function, None)):
            found = [node for node in self.assignments.get((scope, variable.name), []) if node.start < variable.start]
            if found:
                return found
        return None

    def loop_of(self, variable):
        """The foreach loop whose variable this is."""
        for parent in variable.parents():
            if parent.kind == "loop" and parent.name == variable.name:
                return parent
            if parent.kind == "function":
                return None
        return None

    def sources(self, node, steps=MAX_STEPS):
        """Where a value comes from: nodes of kind string, number, parameter, command, member, hash ..., and variables nothing
        is known about ($env:X, $_). A variable is followed over its assignments, all of them."""
        node = simple_value(node)
        if node is None:
            return []
        if node.kind != "variable" or node.word in ("env", "splat", "using") or steps <= 0:
            return [node]
        parameter = self.parameter_of(node)
        values = self.values_of(node)
        found = [parameter] if parameter is not None else []
        for assign in values or []:
            if assign.word in ("=", "??="):
                found.extend(self.sources(assign.value, steps - 1))
            else:
                found.append(assign)
        return found or [node]

    def is_constant(self, node, steps=MAX_STEPS):
        """Every part of the value is written in the script."""
        for source in self.sources(node, steps):
            if source.kind == "string":
                if any(not self.is_constant(part, steps - 1) if steps > 0 else True for part in source.items):
                    return False
            elif source.kind != "number":
                return False
        return True

    def text_values(self, node, steps=MAX_STEPS):
        """The constant texts a value can be; a string with variables gives its text as written ("$base/app.exe")."""
        return [source.text for source in self.sources(node, steps) if source.kind == "string"]

    def known_texts(self, node, steps=MAX_STEPS):
        """Every constant text a value is put together from: the parts of a string, the arguments of Join-Path and of a method."""
        found = []
        for source in self.sources(node, steps):
            for part in source.walk() if source.kind != "parameter" else ():
                if part.kind == "string":
                    found.append(part.text)
                elif part.kind == "variable" and part is not source and steps > 0:
                    found.extend(self.known_texts(part, steps - 2))
        return found

    def splat_options(self, command):
        """{name: value} of the hash tables a command gets as @name, keys added later ($params.Path = ...) included."""
        found = {}
        for item in command.items:
            if item.kind != "variable" or item.word != "splat":
                continue
            known = self.assignments.get((self.function_of(command), item.name), []) or self.assignments.get((None, item.name), [])
            for assign in [node for node in known if node.start < command.start and node.word == "="][-1:]:   # the last one before the call
                table = simple_value(assign.value)
                if table is not None and table.kind == "hash":
                    found.update({key.text.lower(): value for key, value in table.items if key is not None and key.kind == "string"})
            for node in self.script.nodes:
                if node.kind != "assign" or node.start > command.start:
                    continue
                target = node.target
                if target.kind == "member" and target.value.kind == "variable" and target.value.name == item.name and target.name:
                    found[target.name] = node.value
                elif target.kind == "index" and target.value.kind == "variable" and target.value.name == item.name and constant(target.items[0] if target.items else None):
                    found[constant(target.items[0]).lower()] = node.value
        return found

    def option(self, command, *names):
        """Like option(), with the hash tables of @splat."""
        found, value = option(command, *names)
        if found:
            return True, value
        for name, value in self.splat_options(command).items():
            if name in names:
                return True, simple_value(value)
        return False, None

    # ----- conditions around a place -----

    def conditions(self, node):
        """The conditions of the if, elseif and switch blocks the node stands in."""
        inner = node
        for parent in node.parents():
            if parent.kind == "if":
                yield from (condition for condition, block in parent.items if condition is not None and block is inner)
            elif parent.kind == "switch" and parent.value is not None and parent.value is not inner:
                yield parent.value
            elif parent.kind == "function":
                return
            inner = parent

    def is_asked_for(self, node):
        """The caller turned this on: the place stands under an if that asks a switch or another parameter of the script or function."""
        for condition in self.conditions(node):
            for part in condition.walk():
                if part.kind == "member" and part.name == "parametersetname" or part.kind == "variable" and (
                        part.name == "psboundparameters" or self.parameter_of(part) is not None or any(source.kind == "parameter" for source in self.sources(part))):
                    return True
        return False

    def asks_the_user(self, node):
        """Read-Host, ShouldContinue or a choice menu before the place in the same function: a person decides."""
        function = self.function_of(node) or self.script.root
        for part in function.walk():
            if part.start < node.start and (part.kind == "command" and command_name(part) in ("read-host",) or part.kind == "member" and part.name in ("shouldcontinue", "promptforchoice")):
                return True
        return False

    def is_shown_code(self, node):
        """The code stands in a block that is printed, not run: New-HTMLCodeBlock -Code { ... }."""
        for parent in node.parents():
            if parent.kind == "scriptblock" and parent.parent is not None and parent.parent.kind == "command":
                command = parent.parent
                before = command.items[command.items.index(parent) - 1] if parent in command.items and command.items.index(parent) else None
                if before is not None and before.kind == "option" and before.name in ("code", "example") or re.search(r"code|markdown|example", command.name or ""):
                    return True
            elif parent.kind == "function":
                return False
        return False

    def following(self, node, count):
        """The statements after the one the node stands in, in its block and then in the blocks around it up to the function."""
        found, inner = [], node
        for parent in node.parents():
            if parent.kind in ("block", "paren") and parent.items and inner in parent.items:
                found.extend(parent.items[parent.items.index(inner) + 1:])
            if len(found) >= count or parent.kind == "function":
                break
            inner = parent
        return found[:count]

    def preceding(self, node):
        """The statement right before the one the node stands in."""
        inner = node
        for parent in node.parents():
            if parent.kind == "block" and inner in parent.items:
                index = parent.items.index(inner)
                return parent.items[index - 1] if index else None
            inner = parent
        return None

    def statement_of(self, node):
        """The statement of a block the node belongs to."""
        inner = node
        for parent in node.parents():
            if parent.kind == "block" and inner in parent.items:
                return inner
            inner = parent
        return inner

    def in_try(self, node):
        """The try statement whose body holds the node, None outside of one."""
        inner = node
        for parent in node.parents():
            if parent.kind == "try" and parent.body is inner and parent.items:
                return parent
            if parent.kind == "function":
                return None
            inner = parent
        return None
