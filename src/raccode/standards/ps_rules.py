"""PowerShell rules that read the tree of the script (ps_syntax.py) and the facts about it (ps_facts.py).

check_powershell_tree(checker, text) adds the findings; script_standard.py calls it for each .ps1 and .psm1 file. checker has
file_path, is_changed(first, last) and add(severity, line, CODE, values..., sub_rule=...). A rule reports what the script itself
shows. A value it cannot follow to its source is left alone.
"""
import os
import re

from raccode.standards.ps_inner import inner_commands, readable
from raccode.standards.ps_facts import (
    ScriptFacts, command_name, constant, has_option, is_false, is_true, option, pairs, positional, repository_calls, session_settings, simple_value,
)

BLOCKING = "BLOCKING"   # review-check: allow DUPLICATE_CONSTANT the same severities as in core.py, this tool also runs alone
CHECK = "CHECK"   # review-check: allow DUPLICATE_CONSTANT the same severities as in core.py, this tool also runs alone
SHOWN_VALUE = 60
STATEMENTS_AFTER = 4   # where the exit code or the result of a program is looked for

# ---------- names and values ----------

WEB_DOWNLOADS = {"invoke-webrequest": "outfile", "invoke-restmethod": "outfile", "start-bitstransfer": "destination"}
EXECUTABLE = re.compile(r"(?i)\.(?:exe|msi|msu|msp|cab|ps1|psm1|psd1|dll|nupkg|zip|7z|msix|msixbundle|appx|appxbundle|cmd|bat|vbs|jar)(?:$|[?#'\"])")
NOT_RUN_FILE = re.compile(r"(?i)\.(?:json|ya?ml|xml|txt|csv|sql|md|html?|png|jpe?g|ico|pdf|iso|vhdx?|log|ini|cer|crt|crl|pem)(?:$|[?#'\"])")
CHECKS_FILE = re.compile(r"(?i)hash|checksum|signature|sha256|sha512|sigcheck|signtool")
RUNS_FILE = {"start-process", "import-module", "add-type", "expand-archive", "expand-7zip", "msiexec", "msiexec.exe", "wusa", "wusa.exe", "dism", "dism.exe",
             "add-appxpackage", "add-appxprovisionedpackage", "add-windowspackage", "invoke-expression", "powershell", "powershell.exe", "7z", "7z.exe", "tar",
             "install-package", "invoke-item", "cmd", "cmd.exe"}
LOCAL_HOST = re.compile(r"(?i)^https?://(?:localhost|127\.|\[?::1|169\.254\.|0\.0\.0\.0)")
PLAIN_HTTP = re.compile(r"(?i)^http://(?!localhost|127\.|\[?::1|169\.254\.|0\.0\.0\.0|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)")
PUBLIC_HTTPS = re.compile(r"(?i)^https://[\w-]+(?:\.[\w-]+)+(?:[:/?]|$)")
KNOWS_VERSION_7 = re.compile(r"(?i)PSVersion[^\n]*[^\d.][67](?:\.\d)?(?!\d)|PSEdition|IsCoreCLR")

LOCALIZED_ACCOUNTS = {name.lower() for name in (
    "Administrators", "Администраторы", "BUILTIN\\Administrators", "BUILTIN\\Администраторы", "Users", "Пользователи", "BUILTIN\\Users",
    "BUILTIN\\Пользователи", "Remote Desktop Users", "Пользователи удаленного рабочего стола", "Everyone", "Все", "Guests", "Гости",
    "Authenticated Users", "Прошедшие проверку", "NT AUTHORITY\\Authenticated Users", "NT AUTHORITY\\СИСТЕМА", "СИСТЕМА", "Backup Operators",
    "Операторы архива", "Remote Management Users", "Пользователи удаленного управления", "Event Log Readers", "Читатели журнала событий",
    "Power Users", "Опытные пользователи", "Performance Log Users", "Hyper-V Administrators", "Администраторы Hyper-V")}
ACCOUNT_TYPES = re.compile(r"(?i)(?:accessrule|auditrule|ntaccount)$")
LOCAL_GROUP_COMMANDS = re.compile(r"^(?:add|remove|get|set|new)-localgroup(?:member)?$")
GRANT_COMMANDS = re.compile(r"^(?:grant|revoke|block|unblock)-smbshareaccess$|^new-smbshare$|^add-ntfsaccess$|^(?:remove|set)-ntfsaccess$")

LOCALIZED_PROGRAMS = {"ipconfig", "systeminfo", "netstat", "whoami", "quser", "query", "qwinsta", "nltest", "route", "arp", "tasklist", "schtasks", "gpresult",
                      "net", "netsh", "driverquery", "getmac", "auditpol", "manage-bde", "powercfg", "w32tm", "dism", "bcdedit", "sfc", "vssadmin", "wevtutil"}
TEXT_OPERATORS = {"match", "notmatch", "like", "notlike", "eq", "ne", "contains", "notcontains", "in", "notin", "split", "replace"}
LANGUAGE_WORD = re.compile(r"[A-Za-zА-Яа-яЁё]{4,}")
NEUTRAL_TEXT = re.compile(r"(?i)^[\^\\(*.]*(?:S-1-|LISTENING|ESTABLISHED|TIME_WAIT|https?:|TCP|UDP|HKEY|HKLM|Microsoft|Windows|Hyper-V|Name:|\\\\)|\\d|\bB?SSID\b|\b(?:Inc|Corp|Corporation|GmbH|Ltd)\b")

# programs and the arguments with which they change something; None: every call does
CHANGING_CALLS = {
    "netsh": r"\b(?:set|add|delete|reset|import)\b", "reg": r"^\s*(?:add|delete|import|copy|load|unload|restore)\b",
    "sc": r"\b(?:config|create|delete|failure|sdset|start|stop)\b", "net": r"^\s*(?:user|localgroup|group|share|accounts|use|start|stop)\s+\S",
    "icacls": r"/(?:grant|deny|remove|reset|setowner|inheritance|restore)", "takeown": None, "cacls": None,
    "schtasks": r"/(?:create|change)\b", "certutil": r"-(?:f\s+)?-?(?:addstore|delstore|importpfx|setreg|setcatemplates|dspublish|repairstore|installcert|setextension)",
    "setspn": r"-[asdr]\b", "auditpol": r"/set|/restore", "secedit": r"/(?:configure|export|import)", "bcdedit": r"/(?:set|create|delete|import|default)",
    "dism": r"/(?:add|remove|enable|disable|apply|mount|unmount|capture|set|cleanup|export|import)", "msiexec": r"/(?:i|x|p|package|uninstall|update|quiet|q)", "wusa": None,
    "ntdsutil": None, "dcpromo": None, "manage-bde": r"-(?:on|off|protectors|unlock|lock)", "wevtutil": r"\b(?:cl|sl|im|um)\b", "vssadmin": r"\b(?:delete|create|resize)\b",
    "w32tm": r"/(?:config|register|unregister)", "robocopy": None, "xcopy": None, "diskpart": None,
    "git": r"^\s*(?:-c\s+\S+\s+|-C\s+\S+\s+)*(?:push|commit|clone|fetch|pull|checkout|switch|merge|rebase|reset|apply|am|cherry-pick|submodule)\b",
    "dotnet": r"^\s*(?:build|publish|restore|pack|test|run|tool\s+(?:install|restore)|nuget\s+(?:push|add))\b", "nuget": r"^\s*(?:restore|push|pack|install)\b",
    "npm": r"^\s*(?:ci|install|run|publish|i)\b", "yarn": None, "pip": r"^\s*install\b", "pip3": r"^\s*install\b", "docker": r"^\s*(?:build|push|pull|run|compose|load|tag|buildx)\b",
    "docker-compose": r"\b(?:up|build|pull|down)\b", "kubectl": r"^\s*(?:apply|create|delete|patch|replace|scale|set)\b", "helm": r"^\s*(?:install|upgrade|uninstall)\b",
    "terraform": r"^\s*(?:apply|destroy|init|import)\b", "choco": r"^\s*(?:install|upgrade|uninstall|push|pack)\b", "cinst": None, "winget": r"^\s*(?:install|upgrade|uninstall)\b",
    "msbuild": None, "sqlcmd": None, "bcp": None, "cmake": None, "signtool": r"^\s*sign\b", "ansible-playbook": None, "wsl": r"--(?:install|import|unregister|update|set)",
    "python": r"^\s*(?!--?V)\S", "python3": r"^\s*(?!--?V)\S", "py": r"^\s*(?!--?V)\S", "tar": r"^\s*-?\w*[xc]", "7z": r"^\s*[xea]\b", "dockerd": r"--(?:un)?register-service",
    "gpupdate": None, "appcmd": r"\b(?:set|add|delete|clear|start|stop|recycle)\b", "cipher": r"/[ed]", "fsutil": r"\bset\b", "djoin": None, "netdom": None, "dnscmd": r"/(?:\w*add|\w*delete|config)",
}
READS_BACK = re.compile(r"(?i)^\s*(?:list|ls|show|status|get|query|inspect|info|version|--version|describe)\b|/query|/get|\bshow\b")
# programs that write progress or warnings to stderr although nothing failed
TALKS_ON_STDERR = {
    "git": r"^\s*(?:-c\s+\S+\s+|-C\s+\S+\s+)*(?:clone|fetch|pull|push|checkout|switch|add|worktree|submodule|gc|merge|rebase)\b", "docker": r"^\s*(?:build|buildx|compose|pull|run|push|login)\b",
    "docker-compose": None, "kubectl": None, "helm": None, "npm": None, "npx": None, "yarn": None, "pnpm": None, "pip": None, "pip3": None, "curl.exe": None, "java": None, "ffmpeg": None,
    "az": None, "gcloud": None, "aws": r"^\s*s3\b", "terraform": None, "ssh": None, "scp": None, "wsl": None, "conda": None, "uv": None, "cargo": None, "go": None, "rustup": None, "poetry": None,
}
ASKS_PROGRAM = re.compile(r"(?i)(?:^|\s)(?:--?version|-v|-\?|/\?|--help|version)(?:\s|$)")
SAYS_DONE = re.compile(r"(?i)\b(?:added|installed|created|removed|deleted|enabled|disabled|configured|imported|registered|updated|applied|set to|was set|complete[d]?|finished|done|succe\w+|deployed|published|built|copied|pushed|started|stopped)\b|успешно|готово|установлен|добавлен|создан|удал[её]н|включ[её]н")
PRIVATE_FOLDER = re.compile(r"(?i)(?:^|/)(?:private|internal)/")
SUCCESS_FLAG = re.compile(r"(?i)install|success|done|complete|changed|created|ready|^ok$")
INSECURE_NAME = re.compile(r"insecure|skip_?cert|no_?cert|ignore_?cert|trust_?all|allow_?untrusted|skip_?(?:tls|ssl)|no_?verify")
GIT_LISTS = re.compile(r"^\s*(?:-c\s+\S+\s+|-C\s+\S+\s+)*(?:log|diff|diff-tree|rev-list|ls-files|status)\b")   # nothing found and failed look the same
QUIET_CALL = re.compile(r"(?:^|\s)(?:-q|--quiet|-s|--silent|-sS\w*)(?=\s|$)")
WRITES_OUT = {"write-host", "write-output", "write-verbose", "write-information", "write-warning", "write-error", "write-debug", "out-null", "out-host", "out-string", "out-file",
              "set-content", "add-content", "write-log", "write-message"}
MANAGER_COMMANDS = {"choco": r"^\s*(?:install|upgrade)\b", "winget": r"^\s*(?:install|upgrade)\b"}
GALLERY_COMMANDS = {"install-module", "install-script", "save-module", "update-module", "update-script", "install-psresource", "save-psresource"}
VERSION_OPTIONS = ("requiredversion", "maximumversion", "version")
PRODUCT_INSTALLER = re.compile(r"(?i)(?:^|/)(?:install|setup|bootstrap|get)\.ps1$")

SECURITY_PROTOCOL = re.compile(r"(?i)securityprotocol")
WEB_CALLS = {"invoke-webrequest", "invoke-restmethod"}
WEB_CLIENTS = re.compile(r"(?i)^(?:system\.)?net\.(?:webclient|http\.httpclient|httpwebrequest|webrequest)$")
# the cmdlet comes back before the state is there; Start-Service and Stop-Service wait for it themselves
STATE_CHANGE = re.compile(r"^(?:start|stop|restart)-(?:computer|webapppool|website|clustergroup|scheduledtask|dscconfiguration)$|^restart-vm$")
READS_STATE = re.compile(r"^(?:get|test|wait|invoke|connect|enter|new|remove|copy|move|set|start|stop|restart|rename)-")
REMOTE_AUTH_COMMANDS = {"new-pssession", "invoke-command", "enter-pssession", "connect-wsman", "new-cimsession", "test-wsman", "invoke-wmimethod", "connect-pssession", "start-job"}
DISCOVERED_PATH = {"get-childitem", "get-item", "resolve-path", "new-item", "split-path", "get-location", "new-temporaryfile", "get-random", "new-guid"}
PATH_CHECK = re.compile(r"(?i)resolve-path|getfullpath|startswith|assert-|test-\w*(?:dir|path|root)\w+|isnullor|newguid|getrandomfilename|getfolderpath")
VALIDATED = {"validatescript", "validateset", "validatepattern", "validaterange", "validatelength"}
NOT_EMPTY = {"validatenotnullorempty", "validatenotnullorwhitespace"} | VALIDATED
SAFE_FILTER_TYPES = re.compile(r"(?i)^(?:system\.)?(?:u?int(?:16|32|64)?|long|guid|bool|switch|datetime|security\.principal\.securityidentifier)(?:\[\])?$")
LDAP_SPECIAL = re.compile(r"(?i)escape|ldapvalue|ldapfilter|replace")
CUTS_TEXT = {"split", "trim", "trimstart", "trimend", "substring", "tolower", "toupper", "tostring"}
OUTSIDE_VALUES = {"read-host", "import-csv", "get-content", "import-excel", "convertfrom-csv", "invoke-restmethod", "convertfrom-json"}


def check_powershell_tree(checker, text):
    if checker.is_changed(1, text.count("\n") + 1):
        PowerShellRules(checker, ScriptFacts(checker.file_path, text)).check()


def program_of(command):
    """The external program a command starts: "git", "netsh", "setup.exe"; "" for a cmdlet, a function or & $variable."""
    name = command.name
    if name is None and command.target is not None and command.target.kind == "string":
        name = command.target.text.lower()   # & "$tools\setup.exe"
    if not name:
        return ""
    return program_name(name)


def program_name(path):
    name = re.split(r"[\\/]", path)[-1]
    if name.endswith(".exe") and name != "curl.exe":
        name = name[:-4] if name[:-4] in CHANGING_CALLS or name[:-4] in LOCALIZED_PROGRAMS or name[:-4] in TALKS_ON_STDERR else name
    if name.endswith((".exe", ".com")) or name in LOCALIZED_PROGRAMS or name in TALKS_ON_STDERR or name in CHANGING_CALLS and name != "sc":
        return name
    return ""


def arguments_text(facts, command):
    """The arguments as one line, without the redirections."""
    return " ".join(facts.script.source(item) for item in command.items if item.kind != "redirect")


def merges_stderr(command):
    return any(item.kind == "redirect" and item.word in ("2>&1", "*>&1") for item in command.items)


def drops_stderr(command):
    return any(item.kind == "redirect" and item.word.startswith(("2>", "*>")) and item.value is not None and item.value.kind == "variable" and item.value.name == "null"
               for item in command.items)


def is_null(node):
    return node.kind == "variable" and node.name == "null"


def mentions(node, name):
    return any(part.kind == "variable" and part.name == name for part in node.walk())


class InnerChecker:
    """Reports what is found inside a string at the line of the command that runs it."""

    def __init__(self, checker, command, place):
        self.checker = checker
        self.file_path = checker.file_path
        is_command_changed = checker.is_changed(command.line, command.last_line)
        self.is_changed_place = is_command_changed or checker.is_changed(place.line, place.last_line)
        self.line = command.line if is_command_changed else place.line

    def is_changed(self, _first, _last):
        return self.is_changed_place

    def add(self, severity, _line, *values, **named):
        self.checker.add(severity, self.line, *values, **named)


class InnerFacts(ScriptFacts):
    """A command text inside the script: its own tree, the place and the settings of the file around it."""

    def __init__(self, outer, text):
        super().__init__(outer.path, text)
        self.text = outer.text
        self.own_functions = outer.own_functions


class PowerShellRules:
    outer = None   # (rules, command) of the script around a command text

    def __init__(self, checker, facts):
        self.checker = checker
        self.facts = facts
        self.script = facts.script
        self.is_disposable = facts.is_test or facts.is_sample
        self.once = set()   # codes reported once per file

    def check(self):
        for node in self.script.nodes:
            if node.kind == "command":
                if not self.facts.is_shown_code(node):
                    if self.checker.is_changed(node.line, node.last_line):
                        self.check_command(node)
                    self.check_inner(node)
            elif node.kind == "assign":
                if self.checker.is_changed(node.line, node.last_line):
                    self.check_certificate_callback(node)
                    self.check_old_tls(node)
                    self.check_account_values(node, [part for part in (node.value.walk() if node.value is not None else ()) if part.kind == "cast" and ACCOUNT_TYPES.search(part.name)])
            elif node.kind == "member" and node.items is not None and self.checker.is_changed(node.line, node.last_line):
                self.check_member_call(node)
            elif node.kind == "string" and "win32_product" in node.text.lower() and self.checker.is_changed(node.line, node.last_line):
                self.check_win32_product(node)

    def check_inner(self, command, depth=3):
        """The commands inside a string this command runs, by the same rules."""
        level, rules = 0, self
        while rules.outer is not None:
            level, rules = level + 1, rules.outer[0]
        if level >= depth or command_name(command) in self.facts.own_functions:
            return
        for text, place in inner_commands(self.facts, command):
            checker = InnerChecker(self.checker, command, place)
            if not checker.is_changed_place or readable(text) is None:
                continue
            inner = PowerShellRules(checker, InnerFacts(self.facts, text))
            inner.outer, inner.once, inner.is_disposable = (self, command), self.once, self.is_disposable
            inner.check()

    def check_command(self, command):
        name = command_name(command)
        if re.search(r"web-?request|restmethod|download", name) and name not in WEB_CALLS:   # a wrapper of the project
            self.check_plain_http(command, self.facts.option(command, "uri", "url", "source")[1])
        if name in self.facts.own_functions:
            return
        program = program_of(command)
        if not program and command.target is not None and command.target.kind == "variable":   # & $git, one known path
            paths = {program_name(text.lower()) for text in self.facts.text_values(command.target)}
            program = paths.pop() if len(paths) == 1 else ""
        if program:
            self.check_stderr_under_stop(command, program)
            self.check_exit_code(command, program)
            self.check_localized_output(command, program)
            self.check_package_manager(command, program)
            self.check_program_protection(command, program)
        if (command.name or "").split("\\")[-1] in ("wmic", "wmic.exe") and not self.facts.is_test:
            self.checker.add(BLOCKING, command.line, "PS_LOCALIZED_OUTPUT", "wmic", sub_rule="wmic")
        self.check_remove(command, name)
        self.check_web(command, name)
        self.check_protection(command, name)
        self.check_credssp(command, name)
        self.check_accounts(command, name)
        self.check_directory(command, name)
        if name in GALLERY_COMMANDS or name == "install-package":
            self.check_gallery(command, name)
        if name == "start-sleep":
            self.check_sleep(command)

    def check_member_call(self, member):
        if member.name == "delete" and member.word == "::" and member.value.kind == "type" and member.value.name.endswith("io.directory"):
            if len(member.items) > 1 and is_true(member.items[1]):
                self.check_removed_path(member, member.items[0])
        elif member.name == "downloadfile" and len(member.items) > 1:
            self.check_download(member, member.items[0], member.items[1])
            self.check_plain_http(member, member.items[0])
            self.check_tls(member, member.items[0])
        elif member.items and (member.name in ("downloadstring", "downloaddata") or member.name in ("openread", "getstringasync", "getasync") and self.is_web_client(member.value)):
            self.check_plain_http(member, member.items[0])
            self.check_tls(member, member.items[0])
        elif member.name == "create" and member.value.kind == "type" and WEB_CLIENTS.match(member.value.name) and member.items:
            self.check_plain_http(member, member.items[0])
            self.check_tls(member, member.items[0])
        elif member.name == "new" and member.word == "::" and member.value.kind == "type" and ACCOUNT_TYPES.search(member.value.name):
            self.check_account_values(member, member.items)

    def is_web_client(self, value):
        for source in self.facts.sources(value):
            made = constant(next(iter(positional(source)), None)) if source.kind == "command" and command_name(source) == "new-object" else source.name if source.kind == "type" else None
            if source.kind == "member" and source.name == "new" and source.value.kind == "type":
                made = source.value.name
            if made and WEB_CLIENTS.match(made):
                return True
        return False

    # ---------- deleting ----------

    def check_remove(self, command, name):
        if name != "remove-item" or not any(given in ("r", "re", "rec", "recu", "recur", "recurs", "recurse") and not is_false(value) for given, value in pairs(command) if given):
            return
        found, path = self.facts.option(command, "path", "literalpath")
        if not found:
            path = next(iter(positional(command)), None)
        if path is not None and path.kind != "variable" or path is not None and path.word != "splat":
            self.check_removed_path(command, path)

    def check_removed_path(self, place, path):
        path = simple_value(path)
        if path is None:
            return
        for part in path.items if path.kind == "array" else [path]:
            written = constant(part)
            if written is not None and re.match(r"(?i)^(?:[a-z]:)?[\\/]?(?:windows|users|program files(?: \(x86\))?)?[\\/]?\*?$", written.strip()) and written.strip(" *"):
                self.checker.add(BLOCKING, place.line, "PS_REMOVE_RECURSE", "a root folder", sub_rule="root-folder")
                return
        if self.is_disposable:
            return
        for part in path.items if path.kind == "array" else [path]:
            unsafe = self.unsafe_path_part(part, place)
            if unsafe:
                self.checker.add(BLOCKING, place.line, "PS_REMOVE_RECURSE", "$" + unsafe, sub_rule="computed-path")
                return

    def unsafe_path_part(self, path, place, steps=4):
        """The variable that makes the path dangerous: the whole path is what the caller gave, or its last part may be empty, so
        that the folder above it goes. None when a check stands before the delete or the value cannot be followed."""
        if steps <= 0:
            return None
        path = simple_value(path)
        if path is None:
            return None
        if path.kind == "variable":
            if path.word == "env":
                return None
            parameter = self.facts.parameter_of(path)
            values = self.facts.values_of(path)
            if parameter is not None and not values:
                return path.name if self.is_unchecked_parameter(parameter, path, place) and self.is_folder_name(path.name) else None
            if values and len(values) == 1 and values[0].word == "=" and not self.is_path_checked(path.name, place):
                return self.unsafe_path_part(values[0].value, place, steps - 1)
            return None
        last = None
        if path.kind == "string" and path.word in ("double", "bare") and path.items:
            last = path.items[-1] if re.search(r"[\\/]$", self.script.text[path.start:path.items[-1].start]) and path.items[-1].end >= path.end - 1 else None
        elif path.kind == "command" and command_name(path) == "join-path":
            found, last = option(path, "childpath")
            last = last if found else (positional(path) + [None, None])[1]
            last = simple_value(last)
        if last is None or last.kind != "variable" or last.word == "env":
            return None
        parameter = self.facts.parameter_of(last)
        if parameter is None or self.facts.values_of(last):
            return None
        may_be_empty = parameter.value is None and not is_mandatory(parameter) and not {attribute.name for attribute in parameter.attributes} & NOT_EMPTY
        return last.name if may_be_empty and not self.is_path_checked(last.name, place) and not self.is_tested_not_empty(last.name, place) else None

    @staticmethod
    def is_folder_name(name):
        return not re.search(r"(?i)file|key|reg|item|object|session", name)

    def is_unchecked_parameter(self, parameter, variable, place):
        if {attribute.name for attribute in parameter.attributes} & VALIDATED or any("switch" in name or "io." in name for name in parameter.types):
            return False
        function = self.facts.function_of(place)
        if function is not None and self.is_called_with_known_paths(function, parameter):
            return False
        return not self.is_path_checked(variable.name, place)

    def is_called_with_known_paths(self, function, parameter):
        """Every call of the function in this file gives this parameter a value the file builds itself."""
        calls = [command for command in self.script.commands if command.name == function.name.lower()]
        if not calls:
            return False
        for call in calls:
            value = self.given_value(call, function, parameter)
            if value is None or any(source.kind == "parameter" for source in self.facts.sources(value)):
                return False
        return True

    def is_path_checked(self, name, place):
        function = self.facts.function_of(place) or self.script.root
        for part in function.walk():
            if part.start >= place.start:
                return False
            if part.kind in ("pipeline", "assign", "if") and mentions(part, name):
                source = self.script.source(part) if part.kind != "if" else " ".join(self.script.source(condition) for condition, _ in part.items if condition is not None)
                if re.search(r"\$\{?" + re.escape(name) + r"\b", source, re.I) and PATH_CHECK.search(source):
                    return True
        return False

    def is_tested_not_empty(self, name, place):
        """if ($name) { ... delete ... } or if (-not $name) { throw } before the delete."""
        if any(mentions(condition, name) for condition in self.facts.conditions(place)):
            return True
        function = self.facts.function_of(place) or self.script.root
        return any(part.kind == "if" and part.end < place.start and any(condition is not None and mentions(condition, name) and any(inner.kind == "flow" for inner in block.walk())
                                                                         for condition, block in part.items) for part in function.walk())

    # ---------- downloads ----------

    def check_web(self, command, name):
        if name in WEB_CALLS or name == "start-bitstransfer":
            found, address = self.facts.option(command, "uri", "source")
            address = address if found else next(iter(positional(command)), None)
            self.check_plain_http(command, address)
            if name in WEB_CALLS:
                self.check_tls(command, address)
            found, target = self.facts.option(command, WEB_DOWNLOADS[name])
            if not found and name == "start-bitstransfer":
                target = (positional(command) + [None, None])[1]
            if target is not None:
                self.check_download(command, address, target)
                if name == "invoke-webrequest":
                    self.check_progress(command, address, target)
        elif name == "new-object":
            made = constant(option(command, "typename")[1] or next(iter(positional(command)), None))
            if made and ACCOUNT_TYPES.search(made):
                found, values = option(command, "argumentlist")
                self.check_account_values(command, [values] if found else positional(command)[1:])

    def check_plain_http(self, place, address):
        if address is None or self.is_disposable or (self.facts.option(place, "outfile", "destination")[0] if place.kind == "command" else place.name == "downloadfile") and self.checks_files():
            return
        for text in self.facts.text_values(address):
            if PLAIN_HTTP.match(text) and not re.match(r"(?i)http://[^/.:$]+(?:[:/]|$)", text):   # http://server/: a name of the own network
                self.checker.add(BLOCKING, place.line, "PS_HTTP_DOWNLOAD", text[:SHOWN_VALUE], sub_rule="plain-http-url")
                return

    def check_tls(self, place, address):
        if "tls" in self.once or self.is_disposable or self.facts.runs_in_7 or SECURITY_PROTOCOL.search(self.facts.text) or KNOWS_VERSION_7.search(self.facts.text) \
                or self.facts.is_library and "tls" in session_settings(self.facts.root):
            return
        if address is None or not any(PUBLIC_HTTPS.match(text) for text in self.caller_texts(place, address)):   # a server of the own network speaks what it speaks
            return
        if any(command.start < place.start and command_name(command) in WEB_CALLS and not self.checker.is_changed(command.line, command.last_line) for command in self.script.commands):
            return   # the script made web requests before this change
        self.once.add("tls")
        self.checker.add(CHECK, place.line, "PS_TLS12", sub_rule="tls-not-set")

    def check_download(self, place, address, target):
        """The downloaded file is started, installed or loaded, and nothing in the script looks at its hash or signature."""
        if "download" in self.once or self.is_disposable or self.checks_files():
            return
        texts = (self.facts.text_values(address) if address is not None else []) + self.facts.text_values(target)
        if any(NOT_RUN_FILE.search(text) for text in texts):
            return
        if self.is_run_later(place, target) or any(EXECUTABLE.search(text) for text in texts) and self.runs_something_like(place, texts):
            self.once.add("download")
            self.checker.add(CHECK, place.line, "PS_DOWNLOAD_NO_HASH", sub_rule="file-not-verified")

    def checks_files(self):
        for node in self.script.nodes:
            if node.kind == "command" and (CHECKS_FILE.search(node.name or "") or node.name in ("certutil", "certutil.exe") and "hashfile" in self.script.source(node).lower()) \
                    or node.kind in ("member", "type") and node.name and CHECKS_FILE.search(node.name):
                return True
        return False

    def is_run_later(self, place, target):
        target = simple_value(target)
        if target is None:
            return False
        if target.kind != "variable":
            return self.runs_something_like(place, self.facts.text_values(target))
        parameter = self.facts.parameter_of(target)
        if parameter is not None and self.facts.values_of(target) is None:
            return self.callers_run_it(place, parameter)
        names = {target.name} | {value.name for assign in self.facts.values_of(target) or () for value in (simple_value(assign.value),) if value is not None and value.kind == "variable" and not value.word}
        return any(self.starts_file(command) and any(mentions(item, name) for name in names for item in self.parts_of(command)) for command in self.script.commands if command.start > place.start) \
            or self.runs_something_like(place, self.facts.known_texts(target))

    def callers_run_it(self, place, parameter):
        """A download function: some caller in this file gives it a path that it starts afterwards."""
        function = self.facts.function_of(place)
        if function is None or parameter not in function.parameters:
            return False
        for call in self.script.commands:
            if call.name != function.name.lower():
                continue
            value = self.given_value(call, function, parameter)
            if value is not None and self.is_run_later(call, value):
                return True
        return False

    def runs_something_like(self, place, texts):
        """A later command starts a file with the name the download has: C:\\tools\\setup.msi."""
        names = {re.split(r"[\\/]", re.sub(r"[?#].*", "", text))[-1].lower() for text in texts if EXECUTABLE.search(text)}
        names = {name for name in names if "$" not in name and len(name) > 4}
        if not names:
            return False
        for command in self.script.commands:
            if command.start > place.start and self.starts_file(command):
                written = self.script.source(command).lower()
                if any(name in written for name in names):
                    return True
                if any(name in text.lower() for item in self.parts_of(command) for text in self.facts.text_values(item) for name in names):
                    return True
        return False

    @staticmethod
    def parts_of(command):
        return ([command.target] if command.target is not None else []) + command.items

    @staticmethod
    def starts_file(command):
        return command_name(command) in RUNS_FILE or command.word in ("&", ".") and (command.name is None or EXECUTABLE.search(command.name) is not None) \
            or command.name is not None and command.name.endswith((".exe", ".ps1", ".msi"))

    def check_progress(self, command, address, target):
        if "progress" in self.once or self.is_disposable or self.facts.runs_in_7 or KNOWS_VERSION_7.search(self.facts.text) \
                or re.search(r"(?i)\$(?:\w+:)?ProgressPreference\s*=", self.facts.text) or self.facts.is_library and "progress" in session_settings(self.facts.root):
            return
        texts = self.caller_texts(command, address) + self.caller_texts(command, target)
        if any(re.search(r"(?i)(?:\.(?:msi|msu|zip|7z|iso|cab|vhdx?|nupkg|tar\.gz|tgz|msixbundle|appxbundle)|(?:setup|install)\w*[^/\\]*\.exe)(?:$|[?#])", text) for text in texts):
            self.once.add("progress")
            self.checker.add(CHECK, command.line, "PS_PROGRESS", "Invoke-WebRequest", sub_rule="web-download")

    def caller_texts(self, place, value):
        """The texts a value is made of; for a parameter of a function, what the calls in this file give it."""
        if value is None:
            return []
        source = simple_value(value)
        parameter = self.facts.parameter_of(source) if source is not None and source.kind == "variable" else None
        function = self.facts.function_of(place)
        if parameter is None or function is None or parameter not in function.parameters:
            return self.facts.known_texts(value)
        return [text for call in self.script.commands if call.name == function.name.lower() for given in (self.given_value(call, function, parameter),) if given is not None
                for text in self.facts.known_texts(given)]

    def given_value(self, call, function, parameter):
        """What a call gives the parameter by name or by place, None when it gives nothing."""
        found, value = self.facts.option(call, parameter.name)
        if found:
            return value
        given, index = positional(call), function.parameters.index(parameter)
        return given[index] if index < len(given) else None

    # ---------- external programs ----------

    def check_exit_code(self, command, program):
        """A program that changes something fails, and the script goes on as if it had worked: $ErrorActionPreference does not see
        exit codes."""
        if self.is_disposable or self.facts.is_shown_code(command) or re.search(r"(?i)PSNativeCommandUseErrorActionPreference\s*=\s*\$true", self.facts.text) \
                or self.is_best_effort(command):
            return
        text = arguments_text(self.facts, command)
        if ASKS_PROGRAM.search(text):
            return
        changing = CHANGING_CALLS.get(program, "")
        statement = self.facts.statement_of(command)
        if statement.kind == "assign" and (program == "git" and GIT_LISTS.search(text) or self.is_given_on(statement)):
            self.check_used_output(command, program, statement)
            return
        if changing is not None and not (changing and re.search(changing, text, re.I)):
            if program in CHANGING_CALLS or not self.is_installer(program, text):
                return
        if statement.kind == "assign" and not is_null(statement.target):
            self.check_used_output(command, program, statement)
            return
        if statement.kind == "flow" or any(parent.kind in ("if", "loop", "binary", "unary", "hash") and parent.start >= statement.start for parent in command.parents()):
            return   # the caller gets the output, or the condition reads it
        pipeline = command.parent
        if pipeline is not None and pipeline.kind == "pipeline" and pipeline.items.index(command) < len(pipeline.items) - 1:
            following = pipeline.items[pipeline.items.index(command) + 1]
            if following.kind != "command" or command_name(following) not in WRITES_OUT and command_name(following) != "foreach-object":
                return
        if not self.is_result_checked(command, program, statement) and (self.facts.in_try(command) is not None or self.says_it_worked(statement)):
            self.checker.add(BLOCKING, command.line, "PS_EXIT_CODE", program, sub_rule="result-ignored")

    def is_given_on(self, statement):
        """The output kept in a variable is an argument of one of the next programs."""
        target = simple_value(statement.target)
        return target is not None and target.kind == "variable" and any(part.kind == "command" and program_of(part) and any(mentions(item, target.name) for item in part.items)
                                                                       for step in self.facts.following(statement, STATEMENTS_AFTER) for part in step.walk())

    def says_it_worked(self, statement):
        """The next steps write that the change is made, or set a flag of success, whatever the program answered."""
        for step in self.facts.following(statement, STATEMENTS_AFTER):
            if step.kind == "assign" and step.target.kind == "variable" and SUCCESS_FLAG.search(step.target.name) and step.value is not None \
                    and simple_value(step.value) is not None and simple_value(step.value).kind == "variable" and simple_value(step.value).name == "true":
                return True
            for part in step.walk():
                if part.kind == "command" and (command_name(part) in WRITES_OUT or re.search(r"log|message|info|success", part.name or "")) and command_name(part) not in ("write-error", "write-warning"):
                    if any(SAYS_DONE.search(text) for item in part.items for text in self.facts.text_values(item)):
                        return True
        return False

    @staticmethod
    def is_installer(program, text):
        return program.endswith(".exe") and re.search(r"(?i)(?:^|\s)[/-]{1,2}(?:quiet|silent|verysilent|install|norestart|passive|uninstall|s)\b", text) is not None

    def is_best_effort(self, command):
        """Errors are thrown away on purpose: 2>$null, a cleanup in finally, a preference that ignores errors."""
        if drops_stderr(command) or re.search(r"(?im)^\$ErrorActionPreference\s*=\s*['\"](?:SilentlyContinue|Ignore)['\"]", self.facts.text):
            return True
        inner = command
        for parent in command.parents():
            if parent.kind == "try" and inner is not parent.body:
                return True
            inner = parent
        return False

    def is_result_checked(self, command, program, statement):
        """$LASTEXITCODE or $? is read after the call in the same function, or the next steps look at what the program did."""
        after = self.facts.following(statement, STATEMENTS_AFTER)
        arguments = {part.name for item in command.items for part in item.walk() if part.kind == "variable" and part.word != "env"}
        limit = after[-1].end if after else statement.end
        function = self.facts.function_of(command) or self.script.root
        for part in function.walk():
            if part.start >= command.start and part.kind == "variable" and (part.name == "lastexitcode" or part.name == "?" and part.start <= limit):
                return True
        for step in after:
            for part in step.walk():
                if part.kind != "command":
                    continue
                name = command_name(part)
                if re.search(r"-(?:content|path|item|module|csv|clixml|diskimage|vhd)$", name) and arguments & {item.name for item in part.walk() if item.kind == "variable"}:
                    return True   # it stops or speaks when the program did not make the file, or did not open it
                if name in ("test-path", "get-service", "get-itemproperty", "get-item") or name.startswith("wait-"):
                    return True
                if program_of(part) == program and READS_BACK.search(arguments_text(self.facts, part)):
                    return True
                if has_option(part, "erroraction") and (constant(option(part, "erroraction")[1]) or "").lower() == "stop" and re.match("(?:re)?start-", name):
                    return True   # the next step cannot work without this one and stops the script
        return False

    def check_used_output(self, command, program, statement):
        target = simple_value(statement.target)
        if target is None or target.kind != "variable" or self.is_result_checked(command, program, statement):
            return
        for step in self.facts.following(statement, STATEMENTS_AFTER):
            for part in step.walk():
                if part.kind == "if" and any(condition is not None and mentions(condition, target.name) for condition, _ in part.items) \
                        or part.kind == "binary" and mentions(part, target.name) and any(name in TEXT_OPERATORS for name in part.names) \
                        or part.kind in ("command", "member") and part.name in ("select-string", "contains") and mentions(part.parent or part, target.name):
                    return
        self.checker.add(BLOCKING, command.line, "PS_EXIT_CODE", program, sub_rule="output-used")

    def check_stderr_under_stop(self, command, program):
        if not merges_stderr(command) or program not in TALKS_ON_STDERR or self.facts.runs_in_7 or self.facts.is_test:
            return
        text = arguments_text(self.facts, command)
        if TALKS_ON_STDERR[program] and not re.search(TALKS_ON_STDERR[program], text) and not (program == "docker" and self.failure_is_expected(command)) or QUIET_CALL.search(text):
            return
        if self.preference_at(command) == "stop":
            self.checker.add(BLOCKING, command.line, "PS_NATIVE_STDERR_STOP", sub_rule="stderr-merged")

    def failure_is_expected(self, command):
        """A program that writes its error to stderr is a probe: the next statement asks $LASTEXITCODE and goes on without an error: the script means to live through the failure."""
        after = self.facts.following(self.facts.statement_of(command), 1)
        if not after or after[0].kind != "if" or after[0].items[0][0] is None:
            return False
        condition, block = after[0].items[0]
        if "lastexitcode" not in self.script.source(condition).lower():
            return False
        until_next_check = re.split(r"(?i)LASTEXITCODE", self.script.source(block))[0]
        return not re.search(r"(?i)\b(?:throw|exit|return|Write-Error)\b", until_next_check)

    def preference_at(self, command):
        """The value of $ErrorActionPreference at this place: the last one set before it in the function, then in the script."""
        for scope in dict.fromkeys((self.facts.function_of(command), None)):
            found = [node for node in self.facts.assignments.get((scope, "erroractionpreference"), []) if node.start < command.start or scope is None and self.facts.function_of(command)]
            for node in reversed(found):
                block = node.parent
                if block is None or block.start <= command.start and command.end <= block.end or block is self.script.root.body:
                    return (constant(simple_value(node.value)) or "").lower()
        return ""

    def check_localized_output(self, command, program):
        """The text of a program that speaks the language of Windows is compared with words of one language."""
        if program not in LOCALIZED_PROGRAMS or self.facts.is_test or re.search(r"(?i)/english|/xml\b", arguments_text(self.facts, command)):
            return
        for word in self.compared_words(command):
            if LANGUAGE_WORD.search(word) and not NEUTRAL_TEXT.search(word):
                self.checker.add(BLOCKING, command.line, "PS_LOCALIZED_OUTPUT", program, sub_rule="parsed-output")
                return

    def compared_words(self, command):
        """The constant texts the output of the command is compared with, directly or through the variable that keeps it."""
        places, inner = [], command
        for parent in command.parents():
            if parent.kind in ("block", "scriptblock", "function") or parent.kind == "switch" and parent.value is not inner:
                break   # the command only stands inside: its output goes elsewhere
            places.append(parent)
            inner = parent
        statement = self.facts.statement_of(command)
        names = set()
        if statement.kind == "assign" and simple_value(statement.target) is not None and simple_value(statement.target).kind == "variable":
            names.add(simple_value(statement.target).name)
            function = self.facts.function_of(command) or self.script.root
            places.extend(part for part in function.walk() if part.start > statement.end and part.kind in ("pipeline", "binary", "switch") and any(mentions(part, name) for name in names)
                          and not any(inner.kind == "assign" and inner is not part and simple_value(inner.target) is not None and simple_value(inner.target).name in names for inner in part.walk()))
        for place in places:
            if place.kind == "pipeline":
                for part in place.items:
                    if part.kind == "command" and command_name(part) in ("select-string", "findstr", "findstr.exe", "find", "find.exe", "where-object") and part.start > command.start:
                        for inner in part.walk():
                            if inner.kind == "string" and inner.word != "bare" or inner.kind == "string" and inner.parent is part and inner is not part.target:
                                yield inner.text
            elif place.kind == "binary" and any(name.lstrip("ic") in TEXT_OPERATORS or name in TEXT_OPERATORS for name in place.names):
                if self.compares_output(place, command, names):
                    yield from (part.text for part in place.items[1:] if part.kind == "string")
            elif place.kind == "switch":
                yield from (case.text for case, _ in place.items if case is not None and case.kind == "string")

    @staticmethod
    def compares_output(binary, command, names):
        first = binary.items[0]
        return any(part is command for part in first.walk()) or any(mentions(first, name) for name in names)

    def check_package_manager(self, command, program):
        wanted = MANAGER_COMMANDS.get(program)
        text = arguments_text(self.facts, command)
        if not wanted or not re.search(wanted, text, re.I) or self.is_disposable or self.is_asked_for_latest(command):
            return
        if re.search(r"(?i)(?:^|\s)(?:--version|-v)[\s=]|\bupgrade\s+(?:chocolatey|all|--all)\b|packages\.config", text):
            return
        self.checker.add(BLOCKING, command.line, "PS_UNPINNED_INSTALL", program + " " + re.split(r"\s+", text.strip())[0], sub_rule="package-manager")

    def is_asked_for_latest(self, command):
        """An installer for its user or a lab: the newest version is what is wanted. The version may also be a branch of the wrapper."""
        return PRODUCT_INSTALLER.search(self.facts.relative) is not None or self.facts.is_lab or self.facts.asks_the_user(command) \
            or self.has_version_branch(command)

    def has_version_branch(self, command):
        for parent in command.parents():
            if parent.kind == "if" and any(condition is not None and "version" in self.script.source(condition).lower() for condition, _ in parent.items):
                return True
        return False

    def check_gallery(self, command, name):
        given = {option_name for option_name, _ in pairs(command) if option_name} | set(self.facts.splat_options(command))
        if any(len(item) > 2 and wanted.startswith(item) for item in given for wanted in VERSION_OPTIONS) or self.is_disposable or self.has_unknown_part(command) or self.facts.is_ansible_module \
                or self.facts.is_lab or self.facts.asks_the_user(command) or self.has_version_branch(command):
            return
        if name == "install-package" and PRODUCT_INSTALLER.search(self.facts.relative):
            return
        if name == "install-package":
            self.checker.add(BLOCKING, command.line, "PS_UNPINNED_INSTALL", "Install-Package", sub_rule="package-provider")
        else:
            self.checker.add(BLOCKING, command.line, "PS_UNPINNED_INSTALL", "-".join(part.capitalize() for part in name.split("-")), sub_rule="gallery-module")

    def has_unknown_part(self, command):
        """The version may come from what cannot be seen: the pipeline, a table another value is added to, a table given to a function
        together with the name of a version parameter. A question to the user (ShouldProcess) decides too."""
        if command.parent is not None and command.parent.kind == "pipeline" and command.parent.items.index(command) > 0:
            return True
        if any("shouldprocess" in self.script.source(condition).lower() for condition in self.facts.conditions(command)):
            return True
        names = {item.name for item in command.items if item.kind == "variable" and item.word == "splat"}
        function = self.facts.function_of(command) or self.script.root
        for part in function.walk() if names else ():
            if part.start >= command.start:
                break
            if part.kind == "assign" and part.word == "+=" and part.target.name in names and simple_value(part.value) is not None and simple_value(part.value).kind != "hash":
                return True
            if part.kind in ("command", "member", "assign") and any(mentions(part, name) for name in names) and re.search(r"(?i)RequiredVersion|MaximumVersion|['\"]Version['\"]|(?<![\w.$-])Version\s*=", self.script.source(part)):
                return True
        return False

    # ---------- protection ----------

    def is_wanted(self, node, subject):
        """Turning this off is what the caller asked for or what the script is for: a switch around it, a function or a sandbox script
        named for it, a lab, a test."""
        if self.outer is not None and self.outer[0].is_wanted(self.outer[1], subject):
            return True
        if self.is_disposable or self.facts.is_lab or self.facts.is_machine_image or self.facts.is_asked_for(node) or self.facts.asks_the_user(node):
            return True
        if any(part.kind == "variable" and INSECURE_NAME.search(part.name) for condition in self.facts.conditions(node) for part in condition.walk()):
            return True
        function = self.facts.function_of(node)
        named = (function.name if function is not None else "") + " " + os.path.basename(self.facts.path)
        if self.is_in_sandbox_folder() and re.search(r"(?i)disabl|debloat|unharden", os.path.basename(self.facts.path)):
            return True
        return re.search(subject, named, re.I) is not None and (function is not None or "exclusion" in subject)

    def is_in_sandbox_folder(self):
        return re.search(r"(?i)(?:^|/)(?:[\w-]*-)?(?:guests?|sandbox(?:es)?|analy[sz]ers?|analysis|vms?|detonation|modules?)(?:-[\w-]*)?/", self.facts.relative) is not None

    def is_from_caller(self, value):
        return value is not None and any(source.kind == "parameter" or source.kind == "member" for source in self.facts.sources(value))

    def check_protection(self, command, name):
        if self.facts.is_ansible_module:
            return
        text = self.script.source(command)
        lowered = text.lower()
        if name == "set-mppreference":
            off = [value for given, value in pairs(command) if given and given.startswith("disable") and not is_false(value) and not self.is_from_caller(value)]
            if off and not self.is_wanted(command, "defender|disable"):
                self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "Set-MpPreference -Disable*", sub_rule="defender-off")
        elif name == "add-mppreference":
            if any(given and given.startswith("exclusion") for given, _ in pairs(command)) and not self.is_wanted(command, "exclusion|defender|antivirus|avexcl"):
                self.checker.add(CHECK, command.line, "PS_DISABLED_PROTECTION", "a Defender exclusion", sub_rule="defender-exclusion")
        elif name == "set-netfirewallprofile":
            found, value = option(command, "enabled")
            if found and value is not None and is_false(value) and not self.is_wanted(command, "firewall"):
                self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "Set-NetFirewallProfile -Enabled False", sub_rule="firewall-off")
        elif name == "set-executionpolicy":
            scope = (constant(option(command, "scope")[1]) or "").lower()
            words = [(constant(value) or "").lower() for given, value in pairs(command) if given in (None, "executionpolicy") and value is not None]
            if scope != "process" and any(word in ("bypass", "unrestricted") for word in words) and not self.is_wanted(command, "executionpolicy"):
                self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "Set-ExecutionPolicy Bypass outside -Scope Process", sub_rule="execution-policy-bypass")
        elif name in ("set-item", "winrm", "winrm.cmd", "set-wsmaninstance", "new-item"):
            if "trustedhosts" in lowered and re.search(r"(?:['\"]\*['\"]|\s\*(?:\s|$))", text) and not self.is_wanted(command, "trustedhost|remoting"):
                self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "TrustedHosts *", sub_rule="trusted-hosts-any")
            elif "allowunencrypted" in lowered and re.search(r"(?i)allowunencrypted\W.*(?:\$?true|\b1\b)", text) and not self.is_wanted(command, "unencrypted|remoting"):
                self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "AllowUnencrypted", sub_rule="winrm-unencrypted")
        elif name in ("set-itemproperty", "new-itemproperty", "reg", "reg.exe"):
            if re.search(r"(?i)\b(?:enablelua|consentpromptbehavioradmin)\b", text) and re.search(r"(?i)(?:-Value\s+['\"]?0(?:x0)?\b|/d\s+0\b|\s['\"]?0['\"]?\s*(?:-|$))", text) \
                    and not self.is_wanted(command, "uac|disable"):
                self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "turning UAC off", sub_rule="uac-off")
        value = next((value for given, value in pairs(command) if given and given.startswith("skipcert") and "skipcertificatecheck".startswith(given)), command)
        if value is not command and not is_false(value) and not self.is_from_caller(value) and not self.is_wanted(command, "insecure") and not self.goes_to_this_machine(command):
            self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "a certificate check bypass", sub_rule="certificate-check-off")
        if name == "add-type" and not re.search(r"(?i)::CertificatePolicy\s*=", self.facts.text) and re.search(r"(?i)ICertificatePolicy", " ".join(self.facts.text_values(option(command, "typedefinition")[1] or next(iter(positional(command)), None)) or [])) \
                and not self.is_wanted(command, "insecure|cert"):
            self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "a certificate check bypass", sub_rule="certificate-check-off")

    def goes_to_this_machine(self, command):
        address = option(command, "uri")[1] or next(iter(positional(command)), None)
        return address is not None and any(LOCAL_HOST.match(text) for text in self.facts.text_values(address))

    def check_program_protection(self, command, program):
        if program == "netsh" and re.search(r"(?i)advfirewall\s+set\b.*\bstate\s+off\b", arguments_text(self.facts, command)) and not self.is_wanted(command, "firewall"):
            self.checker.add(BLOCKING, command.line, "PS_DISABLED_PROTECTION", "netsh advfirewall ... state off", sub_rule="firewall-off")

    def check_certificate_callback(self, assign):
        target = assign.target
        if target.kind != "member" or target.name not in ("servercertificatevalidationcallback", "certificatepolicy", "servercertificatecustomvalidationcallback"):
            return
        value = simple_value(assign.value)
        if value is None or value.kind == "variable" and (value.name == "null" or value.word or self.is_kept_callback(value)):
            return
        if value.kind == "scriptblock" and not (value.body.items and simple_value(value.body.items[-1]) is not None and simple_value(value.body.items[-1]).kind == "variable"):
            if not re.search(r"(?i)\$true", self.script.source(value)):
                return   # a callback that compares the certificate
        if not self.is_wanted(assign, "insecure|cert|ssl|selfsigned"):
            self.checker.add(BLOCKING, assign.line, "PS_DISABLED_PROTECTION", "a certificate check bypass", sub_rule="certificate-check-off")

    def is_kept_callback(self, variable):
        """$old = [ServicePointManager]::ServerCertificateValidationCallback ... and back again."""
        return any(source.kind == "member" and source.name in ("servercertificatevalidationcallback", "certificatepolicy") for source in self.facts.sources(variable))

    def check_old_tls(self, assign):
        """An old protocol set without TLS 1.2 beside it: a comparison with an old one or a list that has 1.2 is no danger."""
        if assign.target.kind != "member" or assign.target.name != "securityprotocol":
            return
        names = {part.name for part in assign.value.walk() if part.kind == "member"} | {word.lower() for part in assign.value.walk() if part.kind == "string" for word in re.findall(r"\w+", part.text)}
        if names & {"ssl3", "tls", "tls11"} and not names & {"tls12", "tls13", "systemdefault"} and not self.is_wanted(assign, "tls"):
            self.checker.add(BLOCKING, assign.line, "PS_DISABLED_PROTECTION", "an old TLS or SSL version", sub_rule="old-tls")

    def check_credssp(self, command, name):
        turned_on = name == "enable-wsmancredssp" or name in REMOTE_AUTH_COMMANDS and self.asks_for_credssp(command) \
            or name in ("set-item", "winrm", "winrm.cmd") and re.search(r"(?i)auth[\\/]credssp\W.*\$?true|auth['\"]?\s+['\"]?@\{credssp\s*=\s*\"?true", self.script.source(command)) is not None
        if turned_on and not self.is_wanted(command, "credssp") and not any(command_name(other) == "disable-wsmancredssp" for other in self.script.commands):
            self.checker.add(CHECK, command.line, "PS_CREDSSP", sub_rule="credssp-auth")

    def asks_for_credssp(self, command):
        found, value = self.facts.option(command, "authentication")
        return found and value is not None and any(text.lower() == "credssp" for text in self.facts.text_values(value))

    # ---------- accounts and the language of Windows ----------

    def check_accounts(self, command, name):
        if LOCAL_GROUP_COMMANDS.match(name):
            values = [value for given, value in pairs(command) if given in (None, "group", "name", "member") and value is not None]
        elif GRANT_COMMANDS.match(name):
            values = [value for given, value in pairs(command) if given and (given.endswith("access") or given.startswith("account")) and value is not None]
        elif name in ("icacls", "icacls.exe"):
            for item in command.items:
                written = item.text if item.kind == "string" else ""
                account = re.match(r"([^:*]+):", written)
                if account and account.group(1).lower() in LOCALIZED_ACCOUNTS and not self.is_disposable:
                    self.checker.add(BLOCKING, command.line, "PS_LOCALIZED_NAME", account.group(1), sub_rule="account-name")
                    return
            return
        elif name in ("net", "net.exe") and len(command.items) > 1 and constant(command.items[0]) == "localgroup":
            values = command.items[1:2]
        else:
            return
        self.check_account_values(command, values)

    def check_account_values(self, place, values):
        if self.is_disposable or self.facts.is_walkthrough or self.facts.is_machine_image:
            return
        for value in values:
            value = simple_value(value)
            for part in value.items if value is not None and value.kind == "array" else [value]:
                for text in self.facts.text_values(part) if part is not None else []:
                    if text.strip().lower() in LOCALIZED_ACCOUNTS:
                        self.checker.add(BLOCKING, place.line, "PS_LOCALIZED_NAME", text.strip(), sub_rule="account-name")
                        return

    # ---------- Active Directory ----------

    def check_directory(self, command, name):
        if not re.match(r"^(?:get|search|set|remove)-ad(?!t)\w+$", name) or self.facts.is_test:
            return
        self.check_all_objects(command, name)
        found, properties = self.facts.option(command, "properties")
        if found and name in ("get-aduser", "get-adcomputer", "get-adgroup") and any(text.strip() == "*" for text in self.facts.text_values(properties)) and self.reads_many(command) and not self.is_disposable:
            self.checker.add(BLOCKING, command.line, "PS_AD_ALL_PROPERTIES", sub_rule="properties-all")
        for wanted, label in (("filter", "-Filter"), ("ldapfilter", "-LDAPFilter")):
            found, value = option(command, wanted)
            if not found or value is None or not self.has_outside_value(value, wanted):
                continue
            if wanted == "filter":
                self.checker.add(BLOCKING, command.line, "PS_AD_FILTER_INJECTION", label, sub_rule="filter-expanded")
            else:
                self.checker.add(BLOCKING, command.line, "PS_AD_FILTER_INJECTION", label, sub_rule="ldap-filter-unescaped")

    def reads_many(self, command):
        """No -Identity, no name as the first argument, and a filter that is not one object by its own name."""
        found, value = self.facts.option(command, "identity")
        if found:
            return self.is_each_of_many(value)
        if any(item.kind == "variable" and item.word == "splat" for item in command.items) and not self.facts.splat_options(command) or any(value.kind != "variable" or value.word != "splat" for value in positional(command)):
            return False
        text = " ".join(self.facts.text_values(option(command, "filter")[1] or option(command, "ldapfilter")[1])).lower()
        return not re.search(r"(?:samaccountname|distinguishedname|objectguid|objectsid|userprincipalname|name)\s*(?:-eq|=)\s*[^*]+$", text) and not has_option(command, "searchbase")

    def is_each_of_many(self, value):
        """The object of a loop or of a pipeline: the command runs once for each of them."""
        value = simple_value(value)
        return value is not None and value.kind == "variable" and (value.name in ("_", "psitem") or self.facts.loop_of(value) is not None)

    def check_all_objects(self, command, name):
        found, value = option(command, "filter")
        if not found or not any(text.strip() == "*" for text in self.facts.text_values(value)) or self.is_disposable:
            return
        pipeline = command.parent
        following = pipeline.items[pipeline.items.index(command) + 1:] if pipeline is not None and pipeline.kind == "pipeline" else []
        if following and following[0].kind == "command" and command_name(following[0]) == "where-object":
            if name in ("get-aduser", "get-adcomputer", "get-adgroup", "get-adobject"):   # sites, controllers, trusts: a handful in any domain
                self.checker.add(BLOCKING, command.line, "PS_AD_FILTER_ALL", "-Filter *", sub_rule="filter-all-then-where")
        else:
            self.checker.add(CHECK, command.line, "PS_AD_FILTER_ALL", "-Filter *", sub_rule="filter-all")

    def has_outside_value(self, value, kind):
        """A part of the filter text comes from the caller, a file or a prompt without a check or an escape."""
        for source in self.facts.sources(value):
            if source.kind == "string" and source.word in ("double", "here-double", "bare"):
                if any(self.is_outside(part) for part in source.items):
                    return True
            elif source.kind == "binary" and ("+" in source.names or "f" in source.names):
                if any(self.is_outside(part) for part in source.items if part.kind != "string") and not (kind == "ldapfilter" and LDAP_SPECIAL.search(self.script.source(source))):
                    return True
        return False

    def is_outside(self, part, steps=6):
        if LDAP_SPECIAL.search(self.script.source(part)) or steps <= 0:
            return False
        part = simple_value(part)
        if part is None:
            return False
        if part.kind == "index" or part.kind == "member" and part.items is not None and part.name in CUTS_TEXT:   # $name.Split("\\")[1] is still the text of the caller
            return self.is_outside(part.value, steps - 1)
        if self.facts.is_ansible_module and part.kind == "member" and re.match(r"(?i)\$module\.params\.\w+$", self.script.source(part)):
            return not re.search(r"(?i)\b" + re.escape(part.name) + r"['\"]?\s*=\s*@\{[^}]*(?:\btype\s*=\s*['\"](?!str|list|raw|path)|\bchoices\s*=|\[guid\])", self.facts.text)
        if part.kind == "member" and part.value.kind == "variable":
            loop = self.facts.loop_of(part.value)
            if loop is not None and loop.value is not None:
                return any(source.kind == "command" and command_name(source) in OUTSIDE_VALUES for source in self.facts.sources(loop.value))
            return False
        if part.kind == "variable" and re.search(r"(?:computer|domain|server)(?:s|_?names?|_?fqdn|_?dns\w*)?$|^dc$", part.name):   # these names cannot hold a quote
            return False
        for source in self.facts.sources(part):
            if source.kind == "parameter" and not {attribute.name for attribute in source.attributes} & {"validateset", "validatepattern", "validatescript"} \
                    and not self.is_called_with_constants(self.facts.function_of(part), source) and not any(SAFE_FILTER_TYPES.match(name) for name in source.types) and all(re.match(r"(?i)^(?:system\.)?string(?:\[\])?$|^object$", name) for name in source.types):
                return True
            if source.kind == "command" and command_name(source) in OUTSIDE_VALUES:
                return True
            if source.kind in ("index", "member") and source is not part and self.is_outside(source, steps - 1):
                return True
        return False

    def is_called_with_constants(self, function, parameter):
        """A function of a private folder: its callers in the repository are all there are, and each gives this parameter a text of its own."""
        if function is None or not self.facts.root or not PRIVATE_FOLDER.search(self.facts.relative):
            return False
        values = [self.given_value(call, function, parameter) for _, call in repository_calls(self.facts.root, function.name)]
        return bool(values) and all(value is not None and constant(value) is not None for value in values)

    def check_win32_product(self, node):
        """The class read by a command, in a WQL text or as [wmiclass]; a name in help text, a message or a comment is no use."""
        if self.facts.is_test:
            return
        for parent in node.parents():
            if parent.kind == "command":
                if re.search(r"(?i)wmi|cim", parent.name or ""):
                    self.checker.add(BLOCKING, node.line, "PS_WIN32_PRODUCT", sub_rule="win32-product-query")
                return
            if parent.kind == "cast" and "wmi" in parent.name:
                self.checker.add(BLOCKING, node.line, "PS_WIN32_PRODUCT", sub_rule="win32-product-query")
                return
            if parent.kind in ("block", "function"):
                return

    # ---------- waiting ----------

    def check_sleep(self, command):
        """A fixed pause between a step that needs time and the step that needs its result, with no look at the state."""
        if self.is_disposable or self.facts.is_walkthrough or any(parent.kind == "loop" or parent.kind == "scriptblock" and parent.parent is not None and parent.parent.kind == "command"
                                     and command_name(parent.parent) == "foreach-object" for parent in command.parents()):
            return
        before, after = self.facts.preceding(command), self.facts.following(self.facts.statement_of(command), 1)
        if before is None or not after:
            return
        started = [part for part in before.walk() if part.kind == "command" and (STATE_CHANGE.match(command_name(part)) or program_of(part) == "shutdown" or command_name(part) == "sc.exe")
                   and not has_option(part, "wait") or part.kind == "member" and part.items is not None and part.name in ("stopservice", "startservice", "start", "stop", "reboot")
                   and part.value.kind == "variable" and before.kind == "pipeline"]
        if started and any(part.kind == "command" and READS_STATE.match(command_name(part)) or part.kind == "member" and part.items is not None for part in after[0].walk()):
            self.checker.add(CHECK, command.line, "PS_SLEEP_WITHOUT_LOOP", sub_rule="fixed-wait")


def is_mandatory(parameter):
    for attribute in parameter.attributes:
        if attribute.name == "parameter" and attribute.named and "mandatory" in attribute.named and not is_false(attribute.named["mandatory"]):
            return True
    return False
