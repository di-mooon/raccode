"""Checks of the script standard for PowerShell, bash and Ansible files.
Python 3.8+, standard library only.

    raccode script-standard <file> [...]
        whole files, every finding (BLOCKING and CHECK); exit code 0.
The report imports this module: after an edit of a script (BLOCKING findings on changed lines)
and in the report (changed lines of the branch).

PowerShell files are checked by the own checks only: PowerShell itself is never started (no parser, no
PSScriptAnalyzer). Linters run when they are installed, their rules are not written here:
  - shellcheck: quoting, cd without a check and the rest of its rules ("shellcheck SC<n>");
  - ansible-lint (Linux only): FQCN, latest packages, changed_when and the rest ("ansible-lint <rule>").
Own checks: only what these linters do not have (see FINDING_TEXTS). File-level checks (StrictMode, Stop,
ShouldProcess, set -euo pipefail) run only for new files: old scripts are not blocked for one changed line.
"""
import contextlib
import codecs
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from raccode.false_findings import false_findings, is_at, problems_of_marks
from raccode.runtime import DEFAULTS_FILE_VARIABLE, SETTINGS_FILE_VARIABLE, command_for_a_mark, ops_areas, passed_file, problems_of_passed_files
from raccode.standards.curl_calls import read_curl_calls
from raccode.standards.ps_calls import check_script_calls
from raccode.standards.ps_copies import check_unneeded_functions
from raccode.standards.ps_facts import repository_root, tracked_files
from raccode.standards.ps_rules import check_powershell_tree

HELP_FOR_BASH = """Checks of the script standard for bash scripts.

    raccode script-standard <file> [...]
        whole files, every finding (BLOCKING and CHECK); exit code 0.
The report runs them too: after an edit of a script (BLOCKING findings on changed lines)
and in the report (changed lines of the branch).

shellcheck runs when it is installed, its rules are not written here: quoting, cd without a check and the
rest ("shellcheck SC<n>"). Own checks: only what it does not have. set -euo pipefail is asked only of new
files: old scripts are not blocked for one changed line.
"""

BLOCKING = "BLOCKING"   # review-check: allow DUPLICATE_CONSTANT the same severities as in core.py, this tool also runs alone
CHECK = "CHECK"   # review-check: allow DUPLICATE_CONSTANT the same severities as in core.py, this tool also runs alone
EXTERNAL_LINTER_TIMEOUT_SECONDS = 60
LINES_TO_FIND_EXIT_CODE_CHECK = 5
HERE_STRING_LOOKAHEAD = 2   # @' then the line end, maybe after a space
MAXIMUM_SHOWN_VALUE_LENGTH = 60
MAXIMUM_SHOWN_PATH_LENGTH = 40
TEXT_AFTER_TEMP_PATH_LENGTH = 60

POWERSHELL_EXTENSIONS = (".ps1", ".psm1")
BASH_EXTENSIONS = (".sh", ".bash")
YAML_EXTENSIONS = (".yml", ".yaml")
SKIPPED_FOLDER_PATTERN = re.compile(r"(^|/)(node_modules|\.venv|venv|\.git|dist|build)/")
ANSIBLE_PATH_PATTERN = re.compile(r"(^|/)(playbooks|roles|tasks|handlers|group_vars|host_vars|inventory|inventories)/")
ANSIBLE_NAME_PATTERN = re.compile(r"(^|/)(site|playbook[\w-]*|main|requirements)\.ya?ml$")
ANSIBLE_TEXT_PATTERN = re.compile(
    r"^[ \t]*-?[ \t]*(hosts|gather_facts|ansible\.\w+\.\w+|microsoft\.ad\.\w+|community\.windows\.\w+|win_\w+)\s*:",
    re.MULTILINE)
NOT_ANSIBLE_NAME_PATTERN = re.compile(r"(^|/)(\.gitlab-ci|docker-compose[\w.-]*|\.pre-commit-config|mkdocs|openapi)\.ya?ml$")
ALLOW_COMMENT_PATTERN = re.compile(r"review-check:\s*allow\s+([\w\-,/]+)\s+\S")
SUB_RULE_PATTERN = re.compile(r"\A([A-Z][A-Z0-9_]{2,})/([a-z][a-z0-9-]*)\Z")   # as in core.py
# The sub-rule of a form a check finds: code -> {form: sub-rule}, as in core.py. A call of add() gives
# sub_rule="<literal>" or sub_rule=sub_rule_of("<CODE>", form); ci/check_package.py checks every value against the
# catalog.
SUB_RULES_BY_FORM = {
    "SH_CURL_PIPE_SHELL": {"pipe": "pipe-to-shell", "substitution": "shell-reads-download"},
    "SH_INSECURE_TLS": {"curl -k": "curl-insecure", "wget --no-check-certificate": "wget-no-check",
                        "GIT_SSL_NO_VERIFY": "git-no-verify", "git http.sslVerify false": "git-no-verify",
                        "PYTHONHTTPSVERIFY=0": "runtime-no-verify", "NODE_TLS_REJECT_UNAUTHORIZED=0": "runtime-no-verify",
                        "strict-ssl false": "runtime-no-verify"},
    "SH_WORLD_WRITABLE": {"chmod": "chmod-mode", "a -m mode": "mode-option", "umask": "umask-open"},
    "SH_SECRET_LITERAL": {"variable": "assigned-value", "option": "option-value"},
}


def sub_rule_of(code, form):
    """The sub-rule of a form; KeyError for a form without a sub-rule (a new form needs its sub-rule first)."""
    return SUB_RULES_BY_FORM[code][form]


FINDING_TEXTS = {
    # code: (message, fix hint)
    "PS_NO_STRICT_MODE": ("new script without Set-StrictMode.",
                          "add Set-StrictMode -Version 3.0 at the start (a misspelled variable is an error then)"),
    "PS_NO_STOP": ("new script without $ErrorActionPreference = 'Stop'.",
                   "add $ErrorActionPreference = 'Stop' at the start and check $LASTEXITCODE after external programs"),
    "PS_NO_SHOULDPROCESS": ("new script changes the system ({}) but has no SupportsShouldProcess.",
                            "add [CmdletBinding(SupportsShouldProcess = $true, ConfirmImpact = 'Medium')] and put "
                            "every change inside if ($PSCmdlet.ShouldProcess(...))"),
    "PS_REMOVE_RECURSE": ("recursive delete of a computed path ({}) without a check of that path.",
                          "resolve it (Resolve-Path -LiteralPath or [IO.Path]::GetFullPath), check that it is not "
                          "empty and .StartsWith($allowedRoot + '\\') before the delete"),
    "PS_DISABLED_PROTECTION": ("{} turns protection off.", "keep the protection; a needed exception is narrow, "
                               "temporary and undone in finally, with a reason in an allow comment"),
    "PS_SECRET_LITERAL": ("secret written in the code ({}).",
                          "take a [pscredential] parameter or read it with Get-Secret (SecretManagement)"),
    "PS_HTTP_DOWNLOAD": ("download over plain HTTP ({}).", "use HTTPS and check the SHA256 of the file"),
    "PS_TLS12": ("web request without TLS 1.2 turned on (Windows PowerShell 5.1 may not use it).",
                 "add [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol "
                 "-bor [Net.SecurityProtocolType]::Tls12 before the first request"),
    "PS_DOWNLOAD_NO_HASH": ("downloaded file is not checked.",
                            "compare Get-FileHash -Algorithm SHA256 with a known hash, or check Get-AuthenticodeSignature"),
    "PS_PROGRESS": ("progress bar is on: {} is many times slower in Windows PowerShell 5.1.",
                    "add $ProgressPreference = 'SilentlyContinue' at the start"),
    "PS_EXIT_CODE": ("exit code of {} is not checked: $ErrorActionPreference does not stop on a failed program.",
                     "check $LASTEXITCODE right after the call (msiexec: 0, 3010, 1641 are success; robocopy: 0-7)"),
    "PS_NATIVE_STDERR_STOP": ("2>&1 on an external program with $ErrorActionPreference = 'Stop': Windows PowerShell 5.1 "
                              "stops on its first stderr line.",
                              "capture stderr with Start-Process -RedirectStandardError, or set "
                              "$ErrorActionPreference = 'Continue' just around this call and check $LASTEXITCODE"),
    "PS_LOCALIZED_OUTPUT": ("output of {} is parsed: it depends on the Windows language.",
                            "use cmdlets or CIM (Get-NetIPAddress, Get-CimInstance, Get-LocalGroupMember, "
                            "Get-ScheduledTask, [Security.Principal.WindowsIdentity])"),
    "PS_LOCALIZED_NAME": ("account or group by its localized name ({}).",
                          "use the SID: S-1-5-32-544 Administrators, S-1-5-32-545 Users, S-1-5-32-555 Remote Desktop "
                          "Users, S-1-1-0 Everyone, S-1-5-11 Authenticated Users, S-1-5-18 SYSTEM"),
    "PS_AD_FILTER_ALL": ("all AD objects are loaded ({}).",
                         "query exactly: -Identity, or -Filter / -LDAPFilter on an indexed attribute"),
    "PS_AD_ALL_PROPERTIES": ("-Properties * loads every attribute.", "list only the properties the script reads"),
    "PS_AD_FILTER_INJECTION": ("AD filter built from a string with values ({}): injection.",
                               "use -Identity, or a single-quoted -Filter with a plain variable "
                               "('sAMAccountName -eq $name'); -LDAPFilter only with every value escaped by RFC 4515"),
    "PS_AD_NO_SERVER": ("AD is changed and read without a pinned domain controller.",
                        "pass -Server $domainController to every AD call or set "
                        "$PSDefaultParameterValues['*-AD*:Server'] once"),
    "PS_WIN32_PRODUCT": ("Win32_Product runs a consistency check of every installed MSI.",
                         "read the Uninstall registry keys (HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall "
                         "and WOW6432Node)"),
    "PS_SLEEP_WITHOUT_LOOP": ("Start-Sleep outside a loop waits a fixed time.",
                              "poll the condition in a loop with a timeout (or Restart-Computer -Wait -For PowerShell -Timeout)"),
    "PS_ARRAY_PLUS_EQUALS": ("{} += in a loop copies the array each time.",
                             "assign the output of the loop ($items = foreach (...) { ... }) or use "
                             "[System.Collections.Generic.List[object]]"),
    "PS_SESSION_IN_LOOP": ("{} in a loop opens a new remote session per item.",
                           "Invoke-Command -ComputerName @(...) -ThrottleLimit <n>, or open the sessions once before "
                           "the loop and reuse them"),
    "PS_UNPINNED_INSTALL": ("{} without a fixed version.", "pin the version (-RequiredVersion, --version)"),
    "PS_CREDSSP": ("CredSSP sends the credentials to the remote host.",
                   "use Kerberos (or HTTPS 5986); keep CredSSP only with a reason in an allow comment"),
    "PS_FIXED_TEMP_NAME": ("temporary path with a fixed name ({}).",
                           "create a unique folder: Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid()), "
                           "remove it in finally"),
    "PS_CURRENT_FOLDER": ("path relative to the current folder ({}).", "build it from $PSScriptRoot or a parameter"),
    "PS_HARDCODED_TARGET": ("{} written in the code: another domain, server or share needs a code change.",
                            "take it from a parameter (with this value as the default) or a settings file next to "
                            "the script"),
    "PS_DEFAULT_ENCODING": ("{} without -Encoding: Windows PowerShell 5.1 writes UTF-16 or ANSI.",
                            "pass -Encoding UTF8, or [IO.File]::WriteAllText($path, $text, "
                            "(New-Object System.Text.UTF8Encoding $false))"),
    "PS_UNNEEDED_FUNCTION": ("{}.", "call the function that is there (move it to a file both load), or delete the one nothing calls"),
    "PS_SCRIPT_CALL": ("{}.", "make the call and the param block of the script agree: a script with [CmdletBinding()] or [Parameter()] stops at a "
                       "parameter it does not know, any other loses the value without a word; without a console a mandatory one that is left out stops the script"),
    "SH_NO_STRICT": ("new bash script without set -e: a failed step does not stop it (missing: {}).",
                     "add set -euo pipefail after the shebang"),
    "SH_CURL_PIPE_SHELL": ("downloaded code is run straight from the network.",
                           "download to a file, check its SHA256 (sha256sum -c), then run it"),
    "SH_INSECURE_TLS": ("{} turns the certificate check off.", "keep the check; add the internal CA to the trust store"),
    "SH_HTTP_DOWNLOAD": ("download over plain HTTP ({}).", "use HTTPS and check the SHA256 of the file"),
    "SH_CURL_FLAGS": ("curl without {}.", "use curl --fail --silent --show-error --max-time <seconds>"),
    "SH_RM_RF_VARIABLE": ("rm -r of {} without a guard: an empty variable deletes from the root.",
                          "use \"${name:?}\" (stops when empty) and -- before the path"),
    "SH_WORLD_WRITABLE": ("{} gives everyone write access.", "give the least rights (750, 640, u+x)"),
    "SH_SECRET_LITERAL": ("secret written in the code ({}).", "read it from an environment variable or a vault"),
    "SH_FIXED_TMP": ("temporary path with a fixed name ({}).",
                     "use work_dir=$(mktemp -d) and trap 'rm -rf -- \"$work_dir\"' EXIT"),
    "ANSIBLE_NO_CERT_CHECK": ("{} turns the certificate check off.",
                              "keep validation; trust the internal CA (ca_path, ansible_winrm_ca_trust_path)"),
    "ANSIBLE_SECRET_NO_LOG": ("task with {} has no no_log: true.", "add no_log: true to the task"),
    "ANSIBLE_PLAIN_SECRET": ("secret in plain text ({}).", "put it into Ansible Vault (ansible-vault encrypt_string)"),
    "ANSIBLE_LEGACY_MODULE": ("old module {} (removed from ansible.windows 2.0).",
                              "use microsoft.ad.user, microsoft.ad.group, microsoft.ad.computer, "
                              "microsoft.ad.membership, microsoft.ad.domain"),
    "ANSIBLE_SHELL_IN_LOOP": ("{} in a loop starts a new process per item.",
                              "one ansible.builtin.script task (or one shell task) with a script that handles the "
                              "whole list"),
    "ANSIBLE_GATHER_FACTS": ("play without gather_facts: facts are collected from every host.",
                             "set gather_facts: false (or gather_subset) when the play does not use facts"),
    "ANSIBLE_REBOOT_ALWAYS": ("reboot without a condition.", "reboot only by the flag from the script "
                              "(when: result.result.reboot_required)"),
    "ANSIBLE_UNPINNED_COLLECTION": ("collection {} without a version.", "add version: <exact version>"),
}

# ---------- PowerShell: names and patterns ----------

CHANGE_VERBS = ("Remove|Clear|Install|Uninstall|Restart|Stop|Disable|Enable|Reset|Grant|Revoke|Unlock|Register|"
                "Unregister|Set|Add|New|Rename|Move|Suspend|Resume|Mount|Dismount|Initialize|Format|Publish|Unpublish")
CHANGE_COMMAND_PATTERN = re.compile(r"(?i)(?<![\w-])((?:" + CHANGE_VERBS + r")-[A-Za-z]\w*)")
NOT_CHANGING_COMMANDS = {name.lower() for name in (
    "Format-List", "Format-Table", "Format-Wide", "Format-Custom", "Format-Hex",
    "Set-StrictMode", "Set-Location", "Set-Variable", "Set-Alias", "Set-PSDebug", "Set-PSBreakpoint", "Set-Content",
    "Set-Item", "Set-Date", "Add-Content", "Add-Type", "Add-Member", "Add-PSSnapin", "Add-History",
    "New-Object", "New-Guid", "New-TimeSpan", "New-Variable", "New-PSSession", "New-CimSession", "New-PSSessionOption",
    "New-CimSessionOption", "New-Item", "New-PSDrive", "New-Alias", "New-Event", "New-Module", "New-TemporaryFile",
    "New-ScheduledTaskTrigger", "New-ScheduledTaskAction", "New-ScheduledTaskSettingsSet", "New-ScheduledTaskPrincipal",
    "New-PSTransportOption", "New-WinEvent", "Remove-Item", "Remove-Variable", "Remove-PSSession", "Remove-CimSession",
    "Remove-Module", "Remove-PSDrive", "Remove-Job", "Remove-Event", "Remove-TypeData", "Stop-Transcript", "Stop-Job",
    "Register-ArgumentCompleter", "Register-ObjectEvent", "Register-EngineEvent", "Unregister-Event", "Move-Item",
    "Rename-Item", "Clear-Host", "Clear-Variable", "Clear-History", "New-ModuleManifest", "Set-Clipboard",
    "Set-PSReadLineOption")}
NATIVE_CHANGE_PATTERN = re.compile(
    r"(?i)(?:^\s*|[;|{(=&]\s*)(msiexec|dism|wusa|bcdedit|shutdown|takeown|manage-bde|ntdsutil|"
    r"reg(?:\.exe)?\s+(?:add|delete|import|copy|load|unload)|sc\.exe\s+(?:config|create|delete|stop|start|failure)|"
    r"net(?:\.exe)?\s+(?:user|localgroup|group|share|stop|start|accounts)|netsh(?:\.exe)?\s+.*\b(?:set|add|delete|reset)\b|"
    r"icacls(?:\.exe)?\s+.*/(?:grant|deny|remove|reset|setowner|inheritance)|"
    r"schtasks(?:\.exe)?\s+/(?:create|delete|change|run|end)|certutil(?:\.exe)?\s+-(?:addstore|delstore|importpfx)|"
    r"setspn(?:\.exe)?\s+-[asd]\b|auditpol(?:\.exe)?\s+/set|secedit(?:\.exe)?\s+/configure|wevtutil(?:\.exe)?\s+(?:cl|sl))")
START_PROCESS_INSTALLER_PATTERN = re.compile(r"(?i)Start-Process\b.*?\b(msiexec|wusa|dism|setup)(?:\.exe)?\b")
AUTOMATIC_VARIABLES = {"true", "false", "null", "_", "psitem", "args", "input", "this"}
POWERSHELL_AUTOMATIC_NAMES = {
    "psscriptroot", "pscommandpath", "myinvocation", "pscmdlet", "psboundparameters", "lastexitcode", "error",
    "matches", "home", "pwd", "host", "psversiontable", "pid", "profile", "pshome", "executioncontext", "iswindows",
    "islinux", "ismacos", "iscoreclr", "erroractionpreference", "progresspreference", "verbosepreference",
    "warningpreference", "informationpreference", "confirmpreference", "whatifpreference", "debugpreference",
    "psdefaultparametervalues", "psculture", "psuiculture", "shellid", "stacktrace", "sender", "eventargs",
    "event", "foreach", "switch", "ofs", "psitem", "nestedpromptlevel", "psemailserver", "pssessionoption",
    "maximumhistorycount", "psnativecommandargumentpassing", "psstyle", "consolefilename", "enabledexperimentalfeatures"}
DRIVE_ROOT_PATTERN = re.compile(r"(?i)^(?:[a-z]:)?[\\/]?(?:windows|users|program files)?[\\/]?$")
SECRET_VARIABLE_PATTERN = re.compile(
    r"(?i)\$(?:script:|global:)?(\w*(?:password|passwd|pwd|secret|token|apikey|api_key|accesskey|clientsecret)\w*)"
    r"\s*=\s*(['\"])(?P<value>[^'\"]*)\2")
SECRET_PARAMETER_PATTERN = re.compile(
    r"(?i)\s-(password|token|apikey|secret|accesskey|clientsecret)\s+(['\"])(?P<value>[^'\"]+)\2")
SECURE_STRING_LITERAL_PATTERN = re.compile(r"(?i)ConvertTo-SecureString\s+(?:-String\s+)?(['\"])(?P<value>[^'\"]+)\1")
NOT_SECRET_NAME_PATTERN = re.compile(
    r"(?i)(file|path|name|url|uri|dir|folder|field|header|type|length|count|prompt|message|label|variable|pattern|"
    r"regex|env|id|policy|expired|expires|required|changed)$|^tokens$")
PLACEHOLDER_VALUE_PATTERN = re.compile(r"^\s*$|^<.*>$|^\$|^\*+$|^\{\{")
SLOW_PROGRESS_PATTERN = re.compile(r"(?i)Expand-Archive|Compress-Archive|Copy-Item\b.*-ToSession")
AD_WRITE_PATTERN = re.compile(r"(?i)(?<![\w-])(?:Set|New|Add|Remove|Move|Rename|Enable|Disable|Unlock|Clear)-AD\w+")
AD_READ_PATTERN = re.compile(r"(?i)(?<![\w-])(?:Get|Search)-AD\w+")
STOP_PREFERENCE_PATTERN = re.compile(r"(?i)\$ErrorActionPreference\s*=\s*['\"]Stop['\"]")
OWN_DRY_RUN_PATTERN = re.compile(r"(?i)\[switch\]\s*\$(?:DryRun|Dry_Run|Simulate|NoOp|Preview|Plan)\b")
EMPTY_ARRAY_ASSIGNMENT_PATTERN = re.compile(r"\$(\w+)\s*=\s*@\(\s*\)")
PLUS_EQUALS_PATTERN = re.compile(r"\$(\w+)\s*\+=")
LOOP_START_PATTERN = re.compile(r"(?i)^\s*(?::\w+\s+)?(?:foreach|for|while|do|until)\b|(?:ForEach-Object|%)(?:\s+-Process)?\s*$|"
                                r"\}\s*until\b|\}\s*while\b")
# Pester: *.Tests.ps1 and a tests/ folder (tests/Unit, tests/Integration of a DSC module)
PESTER_TEST_PATH_PATTERN = re.compile(r"(?i)(?:^|/)tests/|\.tests\.ps1$")
FIXED_TEMP_PATTERN = re.compile(r"(?i)\$env:(?:TEMP|TMP)[\\/](?P<rest>[^\s'\")]*)|"
                                r"(?:Join-Path\s+(?:\$env:(?:TEMP|TMP)|\(\[(?:System\.)?IO\.Path\]::GetTempPath\(\)\))|"
                                r"GetTempPath\(\)\s*,)\s*(?:-ChildPath\s+)?(['\"])(?P<name>[^'\"]*)\2")
FUNCTION_DEFINITION_PATTERN = re.compile(r"(?im)^[ \t]*(?:function|filter)\s+(?:global:|script:)?([\w-]+)")
UNIQUE_NAME_PATTERN = re.compile(r"(?i)NewGuid|New-Guid|GetRandomFileName|\$PID|\$\(|\$\w")
RELATIVE_PATH_PATTERN = re.compile(r"(?<![\w$.:\\/])\.\.?[\\/][\w\-]")
FILE_COMMAND_PATTERN = re.compile(
    r"(?i)Get-Content|Set-Content|Add-Content|Import-\w+|Export-\w+|Out-File|-Path\b|-LiteralPath\b|-FilePath\b|"
    r"Test-Path|Copy-Item|Move-Item|Remove-Item|Join-Path|New-Item|Start-Process|Resolve-Path|^\s*\.\s")
WRITE_WITHOUT_ENCODING_PATTERN = re.compile(r"(?i)(?<![\w-])(Out-File|Set-Content|Add-Content|Export-Csv|Tee-Object)\b")
REDIRECT_TO_FILE_PATTERN = re.compile(r"(?<![\w\-=<>])(?:[1-6*])?>>?(?!\s*\$null|&|>|=)")


# ---------- bash and Ansible: patterns ----------

# the download goes into a shell through a pipe (curl ... | sudo -E bash -s --, wget -O- ... | tee x | sh)
SH_CURL_PIPE_PATTERN = re.compile(r"\b(?:curl|wget)\b(?:(?!&&|\|\||;).)*?(?<!\|)\|(?!\|)\s*(?:sudo\s+(?:-\S+\s+)*)?"
                                  r"(?:env\s+(?:\w+=\S*\s+)*)?(?:ba|z|da|k)?sh\b")
# the shell reads the download as a file or a string: bash <(curl ...), sh -c "$(curl ...)", eval "$(wget -qO- ...)",
# source <(curl ...)
SH_SHELL_FROM_DOWNLOAD_PATTERN = re.compile(r"(?:\b(?:ba|z|da|k)?sh\s+(?:-\w+\s+)*|\beval\s+|(?:^|[;&|]\s*|\bthen\s+)"
                                            r"(?:source|\.)\s+)[\"']?(?:<\(|\$\()\s*(?:sudo\s+(?:-\S+\s+)*)?(?:curl|wget)\b")
# commands that only print their arguments: «echo "curl ... | sh"» shows an install line, nothing runs
SH_PRINT_COMMANDS = {"echo", "printf", "info", "warn", "warning", "log", "error", "die", "fail", "msg", "note", "say",
                     "fatal", "usage"}
SH_INSECURE_PATTERNS = [
    (re.compile(r"\bcurl\b.*\s(?:-[a-zA-Z]*k[a-zA-Z]*|--insecure|--proxy-insecure)(?=\s|$)"), "curl -k"),
    (re.compile(r"\bwget\b.*--no-check-certificate"), "wget --no-check-certificate"),
    (re.compile(r"\bGIT_SSL_NO_VERIFY=[\"']?(?:1|true)"), "GIT_SSL_NO_VERIFY"),
    (re.compile(r"(?i)http\.sslVerify(?:\s+|=)[\"']?(?:false|0|no)\b"), "git http.sslVerify false"),
    (re.compile(r"\bPYTHONHTTPSVERIFY=[\"']?0"), "PYTHONHTTPSVERIFY=0"),
    (re.compile(r"\bNODE_TLS_REJECT_UNAUTHORIZED=[\"']?0"), "NODE_TLS_REJECT_UNAUTHORIZED=0"),
    (re.compile(r"\b(?:npm|yarn|pnpm)\s+config\s+set\s+strict-ssl\s+false\b"), "strict-ssl false"),
]
# a request to this machine: the certificate check protects nothing there (curl -k https://127.0.0.1/health,
# --resolve example.test:443:127.0.0.1)
SH_LOOPBACK_TARGET_PATTERN = re.compile(r"://(?:localhost|127\.\d+\.\d+\.\d+|\[::1\])(?:[:/\"'\s]|$)"
                                        r"|--(?:resolve|connect-to)[=\s][\"']?\S*:(?:127\.\d+\.\d+\.\d+|\[?::1\]?)\b")
SH_DOWNLOAD_COMMAND_PATTERN = re.compile(r"\b(?:curl|wget)\b")
SH_PLAIN_HTTP_PATTERN = re.compile(r"(?i)\bhttp://(?!localhost|127\.|\[?::1)[^\s'\"]+")
# --max-time 10, -m10, -sSm 10 (--retry-max-time only stops new retries, a hung attempt goes on)
SH_CURL_TIME_PATTERN = re.compile(r"\s--max-time(?:[\s=]|\d)")
# the HTTP status is read: -w '%{http_code}', or the headers (-i, -D) are read for the status line
SH_CURL_STATUS_FORMAT_PATTERN = re.compile(r"%\{(?:http_code|response_code)\}")
SH_CURL_HEADERS_PATTERN = re.compile(r"\s(?:--include|--dump-header)(?=\s|$)")
SH_STATUS_LINE_READ_PATTERN = re.compile(r"HTTP/|\bhead\s+-(?:n\s*)?1\b|(?i:\bstatus\b)")
# the body goes into a filter that keeps a field (grep tag_name, jq -r .tag, sed -n): an error page gives an empty
# value, and a [ -z "$value" ] after it catches the error
SH_FIELD_FILTER_PATTERN = re.compile(r"\|\s*(?:grep|egrep|jq|sed|awk|cut)\b")
SH_EMPTY_CHECK_TEMPLATE = r"(?:\[\[?|\btest)\s+(?:!\s+)?-[zn]\s+[\"']?\$\{{?{}\b"
SH_PROCESS_CHECK_PATTERN = re.compile(r"\bkill\s+-0\b|\bps\s+-p\b|\bpgrep\b")   # the process is still alive
SH_EXIT_STATUS_READ_PATTERN = re.compile(r"\$\?|\$\{\?\}|\bPIPESTATUS\b")
SH_CURL_FAIL_PATTERN = re.compile(r"\s--fail(?:-with-body)?(?=\s|$)")
# short curl options that take a value: in -XPOST or -sSo out the letters after X or o are the value, not flags
SH_CURL_VALUE_LETTERS = set("XHdouAebcwmxFTKErYyzCDQUhP")
SH_RM_RECURSIVE_PATTERN = re.compile(
    r"(?:^\s*|[;&|]\s*|\bthen\s+|\bdo\s+)(?:sudo\s+)?rm\s+(?:-\S*\s+)*?(?:-[a-zA-Z]*r[a-zA-Z]*|-R|--recursive)\b(?P<arguments>.*)")
# x=$(mktemp -d), local x="$(mktemp)", if ! x=$(mktemp -d ...), x=$(python -c '...tempfile.mkdtemp(...)')
SH_MKTEMP_ASSIGNMENT_PATTERN = re.compile(r"(?m)(?:^[ \t]*|[;&|]\s*|\bif\s+(?:!\s+)?|\bthen\s+)"
                                          r"(?:local\s+|readonly\s+|declare\s+(?:-\w+\s+)*|export\s+)?(\w+)="
                                          r"[\"']?\$\(\s*(?:mktemp\b|python3?\s+-c\s+.*\bmkdtemp\()")
SH_ASSIGNMENT_PATTERN = re.compile(r"(?m)^[ \t]*(?:export[ \t]+|local[ \t]+|readonly[ \t]+)?([A-Za-z_]\w*)=(\S*)")
SH_DEFAULTED_PATTERN = re.compile(r"^\$\{\w+:-[^}$]+\}[^$]*$")   # ${X:-./dist}: a literal default, nothing else
SOURCED_SEARCH_SECONDS = 10   # git grep for «source <file>» in the repository
SH_GUARDED_VARIABLE_PATTERN = re.compile(r"\$\{\w+:\?")
# a variable that is a whole path part: after the start, a quote, = or /, before the end, a quote, / or *
SH_PATH_VARIABLE_PATTERN = re.compile(r"(?:(?<=^)|(?<=[\s\"'=/]))\$\{?(\w+)\}?(?=$|[\s\"'/*;&|)])")
# [ -d "$x" ], test -n $x, also as a part of a longer test: [[ "$x" != default && -d "$x" ]]
SH_CHECKED_VARIABLE_TEMPLATE = (r"(?:\[\[?|\btest)\s+(?:[^\]\n]*?(?:&&|\|\||-a|-o)\s+)?(?:!\s+)?-[ndefsz]\s+"
                                r"[\"']?\$\{{?{}\b")
# a mode that gives others the write bit: 777, 0666, a+w, o+rwx, ugo=rwx, u+x,o+w (1777 is the sticky /tmp mode)
SH_WORLD_WRITE_MODE = (r"(?:0?[0246]?[0-7][0-7][2367](?![0-7])"
                       r"|(?:[ugoa]*[-+=][rwxXst]*,)*[ugoa]*[ao][ugoa]*[+=][rwxXst]*w[rwxXst]*(?:,[ugoa]*[-+=][rwxXst]*)*)")
SH_WORLD_WRITABLE_PATTERNS = [
    (re.compile(r"\bchmod\s+(?:-{1,2}[\w-]+\s+)*[\"']?(?P<mode>" + SH_WORLD_WRITE_MODE + r")[\"']?(?=\s|$)"), "chmod"),
    (re.compile(r"\b(?:mkdir|install|mknod|mkfifo)\b[^;&|]*\s(?:-m\s*|--mode[=\s])[\"']?(?P<mode>" + SH_WORLD_WRITE_MODE +
                r")[\"']?(?=\s|$)"), "a -m mode"),
    (re.compile(r"(?:^|[;&|]\s*|\bthen\s+|\bdo\s+)umask\s+(?P<mode>0*[0-5]?[0-7]?[0145])(?=\s|$|;)"), "umask"),
]
# NAME=value as a command, after export/local/readonly/declare, or before a command (PGPASSWORD=x psql ...)
SH_SECRET_PATTERN = re.compile(
    r"(?:^|[;&|(]\s*|\bthen\s+|\bdo\s+|\s)(?:export\s+|local\s+|readonly\s+|declare\s+(?:-\w+\s+)*|typeset\s+(?:-\w+\s+)*)?"
    r"(?P<name>\w*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|APIKEY)\w*)="
    r"(?P<quote>['\"]?)(?P<value>[^'\"\s$`]{3,})", re.IGNORECASE)
# a secret given as a command option: --password=x, --token x, sshpass -p x, mysql -px
SH_SECRET_OPTION_PATTERN = re.compile(
    r"(?:\s--(?P<name>(?:(?!no-|disabled?-|ask-|prompt-|stdin-)[\w]+-)*(?:password|passwd|token|secret|api-key|apikey))"
    r"(?:=|\s+(?!-))"
    r"|\bsshpass\s+-(?P<sshpass>p)\s*|\bmysql(?:dump|admin)?\b[^|;&]*\s-(?P<mysql>p)(?=\S))"
    r"(?P<quote>['\"]?)(?P<value>[^'\"\s$`]{3,})", re.IGNORECASE)
# a value that is a path, a URL, a sentence or a command, or Python/JS code in a here-document, not a secret
SH_NOT_SECRET_VALUE_PATTERN = re.compile(r"^(?:\.{0,2}/|~/|[a-z][\w+.-]*://)|\s|[\[\](){}]")
# a well-known default of a local service (PGPASSWORD=postgres) or a word typed as a placeholder (JWT_SECRET=foo)
SH_DEFAULT_CREDENTIALS = {"postgres", "postgresql", "mysql", "mariadb", "root", "admin", "administrator", "password",
                          "passwd", "pass", "secret", "guest", "redis", "rabbitmq", "minio", "minioadmin", "user", "foo",
                          "bar", "baz", "qwerty", "letmein", "default", "changeit", "none", "null", "true", "false"}
SH_SEQUENCE_PARTS = ("12345", "abcdef", "qwerty")   # sk-ab-1234567890, 0123456789abcdef: typed by a person
SH_LOCAL_SERVICE_PATTERN = re.compile(r"\blocalhost\b|\b127\.0\.0\.1\b|\[::1\]")
SH_LOCAL_SERVICE_LINES = 3   # a password next to localhost: the credentials of a local development service
SH_ANSIBLE_COMMAND_PATTERN = re.compile(r"(?:^|[;&|]\s*)\s*ansible(?:-playbook)?\s")
# curl run as a command, not the word curl (apt-get install curl, command -v curl, echo "curl ...")
SH_CURL_COMMAND_PATTERN = re.compile(r"(?:^|[;&|(]|\$\(|\bsudo|\bthen|\bdo|\bexec|\btime)\s*curl\s")
# the whole name: /tmp/out.$$ or /tmp/x-$RANDOM is not fixed (no backtracking to /tmp/out before ".$$")
SH_FIXED_TMP_PATTERN = re.compile(r"(?<![\w$])/tmp/[\w.\-]+(?![\w.\-$])")
# the path is written here: redirect, output option, tee/touch/mkdir, an assignment, the last argument of cp/mv
SH_TMP_WRITE_TEMPLATE = (r"(?:>|\s(?:-o|-O|--output|--output-document|-d|--directory)[=\s]"
                         r"|\b(?:tee|touch|mkdir)\b[^;&|]*\s|^\s*(?:export\s+|local\s+|readonly\s+)?[A-Za-z_]\w*=|\b(?:DESTDIR|PREFIX|prefix)=)"
                         r"\s*[\"']?{path}(?![\w.\-])"
                         r"|\b(?:cp|mv|install|ln|rsync)\b[^;&|]*\s[\"']?{path}[\"']?\s*(?:$|[;&|])")
# a container entrypoint: the container has its own /tmp, a fixed name there is how two processes find the file
SH_ENTRYPOINT_PATH_PATTERN = re.compile(r"(?:^|/)(?:(?:docker-)?entrypoint[\w.\-]*|entrypoints?/[^/]+)$")
# a script that runs in a container (docker/, files of a Dockerfile role, .devcontainer/, initdb.d/) or on a
# throwaway CI machine (ci/, gate/, .github/): its /tmp has no other user
SH_CONTAINER_PATH_PATTERN = re.compile(r"(?:^|/)(?:docker|dockerfiles?|\.?devcontainer|containers?|initdb\.d)/", re.I)
SH_CI_PATH_PATTERN = re.compile(r"(?:^|/)(?:\.?ci|gate|\.github|\.gitlab|\.circleci|\.forgejo|\.gitea|zuul\.d|\.zuul)/")
SH_CI_CONFIG_PATHS = [".github/workflows", ".gitlab-ci.yml", ".gitlab", ".circleci", "zuul.d", ".zuul.yaml",
                      "Jenkinsfile", ".travis.yml", "azure-pipelines.yml"]
SH_TEST_FILE_NAME_PATTERN = re.compile(r"(?:^|/)(?:[^/]*[-_.])?(?:tests?|smoke)(?:[-_.][^/]*)?$", re.I)
SH_PRIVATE_TMP_PATTERN = re.compile(r"\bmount\s+(?:-\S+\s+)*-t\s+tmpfs\b[^;&|]*\s/tmp/?(?:\s|$)")
SH_CACHE_VARIABLE_PATTERN = re.compile(r"(?i)^\s*(?:export\s+)?\w*CACHE\w*=")   # NODE_COMPILE_CACHE=/tmp/x: shared on purpose
SH_FOLDER_WRITE_TEMPLATE = (r"\b(?:mkdir|cd|pushd)\b[^;&|]*\s[\"']?{path}|\bDESTDIR=[\"']?{path}|"
                            r"\s(?:-d|--directory)[=\s][\"']?{path}|{path}[\"'\w.\-$}}]*/\S")
SH_SERVICE_SCRIPT_PATTERN = re.compile(r"(?m)^#\s*chkconfig:|^### BEGIN INIT INFO")
# a script of the initscripts family: it sources the functions of /etc/init.d (ifup-*, ifdown-*, a service script)
SH_INITSCRIPT_LIBRARY_PATTERN = re.compile(r"(?m)^\s*(?:\.|source)\s+[\"']?/etc/(?:rc\.d/)?init\.d/functions\b")
# set +e / set +o errexit: the script turns errexit off on purpose (a log collector goes on after a failed copy)
SH_ERREXIT_OFF_PATTERN = re.compile(r"(?m)(?:^|[;&|{]\s*|\bthen\s+)\s*set\s+(?:[-+]\w+\s+)*\+(?:[a-zA-Z]*e[a-zA-Z]*\b|o\s+errexit\b)")
# the folder of the script or of the repository: $(dirname "$0"), ${BASH_SOURCE[0]%/*}, $(git rev-parse --show-toplevel)
SH_SCRIPT_FOLDER_PATTERN = re.compile(r"[\"']?\$\(\s*(?:dirname|realpath|readlink\s+-f|cd)\b[^)]*(?:\$0|\$\{?BASH_SOURCE)|"
                                      r"\$\{?BASH_SOURCE|\$\(\s*git\s+rev-parse\s+--show-toplevel\s*\)")
# commands that only read, in the strict-mode check only: BOLD=$(tput bold), source ./lib.sh (a failed source shows
# at the first function it should have defined)
SH_STRICT_QUERY_COMMANDS = {"tput", "lsb_release", "source", ".", "nc", "getopts", "let"}
SH_HUSKY_HOOK_PATH_PATTERN = re.compile(r"(?:^|/)\.husky/[^/]+$")   # husky runs each hook with sh -e
# git subcommands that only read: VERSION=$(git describe --tags) changes nothing; git for-each-ref refs/tags,
# git tag -l and git tag -n99 list tags (a changelog generator)
SH_GIT_READ_PATTERN = re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?(?:rev-parse|name-rev|describe|log|show|diff|status|ls-files|"
                                 r"rev-list|symbolic-ref|config\s+(?:--(?:global|system|local)\s+)?--get\S*|remote\s+get-url|"
                                 r"branch\s+--show-current|for-each-ref|tag\s+(?:-l|--list|-n\d*)(?=\s|$))\b")
# commands that only delete: a cleanup script goes on after a delete that failed, -e would leave the rest in place
SH_DELETE_ONLY_PATTERN = re.compile(r"^\s*(?:sudo\s+)?(?:rm|rmdir|unlink)\s|^\s*find\s.*\s-(?:delete|exec\s+rm)\b")
SH_MOCK_COMMENT_PATTERN = re.compile(r"(?im)^#.*\b(?:mock|stub|fake)\b")   # a test double for a command
SH_HEADER_LENGTH = 1000   # the first characters of a script: its description comment
SH_SHORT_SCRIPT_COMMANDS = 3
# a script that handles errors itself (at least SH_OWN_ERROR_EXITS_MINIMUM exit 1 / || exit / || die) and leaves
# fewer than SH_UNCHECKED_STEPS_MINIMUM steps unchecked: the author checks what matters, -e would only stop the script
# at a step whose failure it accepts (echo $pid > pidfile in a scheduler, tty -s)
SH_UNCHECKED_STEPS_MINIMUM = 3
SH_OWN_ERROR_EXITS_MINIMUM = 3
SH_STATUS_TEST_LINES = 5   # lines after rc=$? (or a file test) where its exit 1 is looked for
SH_ERROR_EXIT_PATTERN = re.compile(r"\bexit\s+(?:[1-9]|\$)|(?:\|\||&&)\s*(?:exit|return|die|fail|fatal|error)\b")   # a list of up to 3 independent commands: each failure shows in the terminal
# curl output read by a program that sees the error body (a JSON-RPC error comes with HTTP 200 or 4xx)
SH_BODY_CHECK_LINES = 8   # lines after a curl where a check of its body is looked for (an empty check, then jq -e)
# a check of a saved body that an error page fails: jq -e, json.tool, json.load, cmp, diff, sha256sum -c
SH_BODY_VALIDATION_PATTERN = re.compile(r"\bjq\s+(?:-\w+\s+)*-\w*e|\bjson\.tool\b|\bjson\.loads?\b|\bcmp\b|\bdiff\b|"
                                        r"\bsha(?:1|256|512)sum\s+(?:-\w+\s+)*(?:-c|--check)\b")
SH_BODY_PARSER_PATTERN = re.compile(r"\|\s*(?:python3?|node|ruby|perl|php)\b")
SH_LOOP_DO_PATTERN = re.compile(r"(?:^|[;&]|\bthen|\belse)\s*do\b")
SH_LOOP_DONE_PATTERN = re.compile(r"(?:^|[;&])\s*done\b")
SH_LOOP_KEYWORD_PATTERN = re.compile(r"(?:^|[;&!]|\bthen|\belse|\bdo)\s*(?:for|while|until)\b")
SH_SIGNATURE_CHECK_PATTERN = re.compile(r"\bgpgv?\b.*--verify\b|\bgpgv\b|\bsha(?:1|256|512)sum\b.*(?:-c\b|--check)")
SH_SIGNATURE_CHECK_LINES = 5   # a gpg --verify or sha256sum -c this many lines after an HTTP download checks it
# a command printing an absolute path: realpath, readlink -f, python os.path.abspath / realpath
SH_ABSOLUTE_PATH_COMMAND_PATTERN = re.compile(r"^(?:realpath\b|readlink\s+-[fem]\b)|\s-c\s+['\"].*\bprint\(\s*os\.path\.(?:abspath|realpath)\(")
SH_SAMPLE_SECRET_PATTERN = re.compile(r"(?i)test|dummy|fake|example|sample|smoke|placeholder|demo|mock|insecure"
                                      r"|not-?a-?secret|xxx|<[^>]*>")   # SEARCH_TOKEN=smoke-test
# a placeholder a person typed: letters only, with the word secret or password in it (PASSWD="SuperShopSecret",
# DB_PASSWORD=changeme); a real secret has digits or symbols, a generated one is random
SH_PLACEHOLDER_SECRET_PATTERN = re.compile(r"(?i)^[a-z_\-]*(?:secret|passw(?:or)?d|change_?me)[a-z_\-]*$")
# MIGRATION_CONFIRMATION_TOKEN="applied": a word to type; SECRET_KEY_VAR, SECRETS_COMMAND: a name or a command
SH_NOT_SECRET_NAME_PATTERN = re.compile(r"(?i)confirm|_(?:var|vars|cmd|command|env)$")
# commands that change nothing: a script of only these has nothing -e would stop (grep without a match returns 1)
SH_READ_ONLY_COMMANDS = {
    "echo", "printf", "grep", "egrep", "fgrep", "sed", "awk", "sort", "uniq", "cut", "head", "tail", "wc", "tr",
    "cat", "comm", "diff", "ls", "find", "test", "[", "[[", "true", "false", ":", "local", "declare", "readonly",
    "read", "exit", "return", "shift", "basename", "dirname", "pwd", "date", "printenv", "env", "jq", "column",
    "xargs", "tee", "command", "type", "set", "export", "sleep", "wait", "trap", "readlink", "realpath", "uname",
    "id", "whoami", "hostname", "stat", "which", "getconf", "nproc", "lsmod", "modinfo", "findmnt", "lsblk", "df",
    "du", "ps", "pgrep", "getent", "seq", "expr", "base64", "md5sum", "sha256sum", "od", "file", "unset", "shopt",
    "getopts", "let", "break", "continue", "tac", "clear", "ulimit", "umask", "getopt", "mapfile", "readarray", "popd",
    "mktemp"}
SH_KEYWORDS = {"if", "then", "else", "elif", "fi", "for", "while", "until", "do", "done", "case", "esac", "in",
               "function", "{", "}", "!", "time", "select", ";;"}
SH_ENTRYPOINT_SETUP_COMMANDS = {"touch", "chown", "chmod", "ln", "mkdir", "cd", "groupmod", "usermod", "groupadd",
                                "useradd", "addgroup", "adduser", "source", "."}
SH_BLOCK_END_WORDS = {"else", "elif", "fi", "done", "esac", "}", ";;", ")"}
SH_FUNCTION_START_PATTERN = re.compile(r"^(?P<indent>\s*)(?:function\s+[\w:.\-]+(?:\s*\(\))?|[\w:.\-]+\s*\(\))\s*\{?\s*$")
SH_COMMAND_SPLIT_PATTERN = re.compile(r"\|\||&&|[;|&]|\$\(|`|\(|\bthen\b|\bdo\b|\belse\b")
# a POSIX sh script, busybox and dash too: no pipefail, not a bash script
SH_POSIX_SHEBANG_PATTERN = re.compile(r"#![ \t]*(?:/usr)?/bin/(?:env[ \t]+|busybox[ \t]+)?(?:sh|dash|ash)\b")
SH_CASE_BRANCH_PATTERN = re.compile(r"^\s*\(?[^()$`;]+\)\s+(\S.*?)\s*;;\s*$")   # one branch of a case on one line
SH_SET_PATTERN = re.compile(r"(?:^|[;&|{]\s*|\bthen\s+|\bdo\s+)\s*set\s+(?P<options>[^;&|]+)")
SH_SHOPT_OPTION_PATTERN = re.compile(r"(?:^|[;&|]\s*)\s*shopt\s+(?:-s\s+-o|-o\s+-s|-so|-os)\s+(?P<names>[\w\s]+)")
SH_SET_LETTERS = {"e": "errexit", "u": "nounset"}
SH_FUNCTION_NAME_PATTERN = re.compile(r"^(?P<indent>\s*)(?:function\s+(?P<keyword_name>[\w:.\-]+)(?:\s*\(\s*\))?"
                                      r"|(?P<name>[\w:.\-]+)\s*\(\s*\))\s*(?:\{|\(|$)")
SH_CI_SCRIPT_CACHE = {}   # file path -> runs on a CI machine (is_ci_script: one git grep per file)
SH_HEREDOC_START_PATTERN = re.compile(r"(?<!<)<<(?!<)(-?)\s*(['\"]?)([A-Za-z_][\w.\-]*)\2")
YAML_ITEM_PATTERN = re.compile(r"^(?P<indent>\s*)-\s+(?P<key>[\w.]+)\s*:")
YAML_KEY_PATTERN = re.compile(r"^(?P<indent>\s*)(?:-\s+)?(?P<key>[\w.]+)\s*:\s*(?P<value>.*)$")
ANSIBLE_SECRET_KEY_PATTERN = re.compile(
    r"(?i)^(?:\w*_)?(?:password|passwd|pass|secret|token|api_key|apikey|client_secret|private_key)$")
ANSIBLE_NOT_SECRET_KEYS = {"update_password", "password_expired", "password_never_expires", "password_expires",
                           "user_cannot_change_password", "password_required", "password_lifetime", "pass_through"}
# a placeholder, not a secret: xxxxxx, ******, %p (a mail client puts the user's own password there), ${VAR}, <password>, ...@TODO
ANSIBLE_PLACEHOLDER_SECRET = re.compile(r"(?i)^(?:x{3,}|\*{3,}|%\w|\$\{?\w+\}?|<[^<>]+>|.*@TODO\b.*|your[\W_]\S*)$")
ANSIBLE_PASS_DIRECTIVE_KEY = re.compile(r"(?i)(?:^|_)pass$")   # proxy_pass, fastcgi_pass, uwsgi_pass, grpc_pass
ANSIBLE_ADDRESS_VALUE = re.compile(r"(?i)^(?:[a-z][a-z0-9+.-]*://[^@]*|unix:\S+|[\w.-]+:\d+)$")
# (pattern, description, sub-rule): a YAML key (block or flow mapping "{url: x, validate_certs: no}") or a module
# argument of the key=value form ("uri: url=https://x validate_certs=no")
ANSIBLE_CERT_PATTERNS = [
    (re.compile(r"(?i)(?:^\s*-?\s*|[{,]\s*)validate_certs\s*:\s*['\"]?(?:no|false|0|off)['\"]?\s*(?:[,}#]|$)"
                r"|(?:^|\s)validate_certs=['\"]?(?:no|false|0|off)['\"]?(?:\s|$)"),
     "validate_certs: false", "validate-certs-off"),
    (re.compile(r"(?i)\b(ansible_winrm_server_cert_validation|ansible_psrp_cert_validation|cert_validation)\s*[:=]\s*"
                r"['\"]?ignore"), "certificate validation: ignore", "cert-validation-ignore"),
]
# a local development stack (docker-compose, minikube, kind, devcontainer folders): the containers, their demo
# passwords, self-signed certificates and requirements exist only on the developer's machine
ANSIBLE_DEV_STACK_PATH = re.compile(r"(?:^|/)(?:docker-compose[\w.-]*|[\w.-]*minikube[\w.-]*|kind|\.?devcontainer)/")
# developer tools of the repository (tools/, dev/, hack/): a self-signed local server is the usual target; there a
# secret is skipped only when it is a placeholder (as in defaults/)
ANSIBLE_DEV_TOOLS_PATH = re.compile(r"(?:^|/)(?:tools|dev|devel|hack)/")
# the task (or the play) talks to this machine: url/host/addr values on localhost, 127.x, ::1 (not hosts: or
# ansible_host:, the machine Ansible connects to)
ANSIBLE_LOOPBACK_TARGET = re.compile(
    r"(?im)^[ \t]*-?[ \t]*(?!hosts[ \t]*:|ansible_host[ \t]*:)[\w.]*(?:url|host|addr|address|endpoint|server)\w*"
    r"[ \t]*:[ \t]*['\"]?(?:[a-z][a-z0-9+.-]*://)?"
    r"(?:localhost|127\.\d+\.\d+\.\d+|\[::1\])(?:[:/'\"\s]|$)")
ANSIBLE_LEGACY_MODULE_PATTERN = re.compile(
    r"^\s*-?\s*(?P<module>(?:ansible\.windows\.|community\.windows\.)?win_domain(?:_user|_group|_computer|_membership|"
    r"_controller|_group_membership|_object_info)?)\s*:")
ANSIBLE_COMMAND_MODULES = re.compile(
    r"^(?:ansible\.windows\.|ansible\.builtin\.)?(?:win_shell|win_command|win_powershell|shell|command|raw|script)$")
ANSIBLE_REBOOT_MODULES = re.compile(r"^(?:ansible\.windows\.|ansible\.builtin\.)?(?:win_reboot|reboot)$")
ANSIBLE_LOOP_KEYS = re.compile(r"^(?:loop|with_\w+)$")
ANSIBLE_WINDOWS_FIX = "one ansible.windows.win_powershell task with a script that handles the whole list"
# the file targets Windows: a task with a win_* or Windows collection module (ANSIBLE_WINDOWS_MODULE, a key of
# the task itself, not a variable such as "win_enabled" under vars), a WinRM/PSRP connection, a PowerShell shell type
ANSIBLE_WINDOWS_MODULE = re.compile(r"^(?:(?:ansible\.windows\.|community\.windows\.)?win_\w+|microsoft\.ad\.\w+)$")
ANSIBLE_WINDOWS_PATTERN = re.compile(
    r"(?im)^[ \t]*-?[ \t]*ansible_connection[ \t]*:[ \t]*['\"]?(?:winrm|psrp)\b"
    r"|\bansible_connection=['\"]?(?:winrm|psrp)\b"
    r"|^[ \t]*-?[ \t]*ansible_shell_type[ \t]*:[ \t]*['\"]?(?:powershell|cmd)\b"
    r"|\bansible_shell_type=['\"]?(?:powershell|cmd)\b")
# Event-Driven Ansible rulebook: a play with one of these keys runs rules on events, it never gathers facts
# (an Ansible play has no such keywords)
ANSIBLE_RULEBOOK_KEYS = ("sources", "rules")
# a play that reads facts (ansible_facts, ansible_distribution, hostvars) or runs roles, included tasks or templates
# (which may read them) needs gather_facts; connection variables (ansible_host, ansible_user...) are not facts
ANSIBLE_FACT_USE_PATTERN = re.compile(
    r"\bansible_facts\b|\bhostvars\b|\bansible_(?!connection\b|host\b|user\b|port\b|become\w*|password\b|"
    r"python_interpreter\b|ssh_\w+|shell_\w+|winrm_\w+|psrp_\w+|check_mode\b|play_\w+|run_tags\b|skip_tags\b|"
    r"limit\b|version\b|loop\b|parent_role_\w+|role_\w+|config_file\b|inventory_sources\b|verbosity\b)\w+"
    r"|\b(?:facter|ohai)_\w+"   # facts of facter and ohai, collected by the setup module
    r"|^\s*-?\s*(?:roles|(?:ansible\.(?:builtin|windows)\.)?(?:include_role|import_role|include_tasks|import_tasks|"
    r"include|template|win_template))\s*:",
    re.M)
# the README of a repository of examples says so in its first paragraphs
ANSIBLE_README_NAMES = ("README.md", "README.rst", "README.txt", "README")
ANSIBLE_README_HEAD_LENGTH = 1500
ANSIBLE_EXAMPLES_README_PATTERN = re.compile(
    r"(?i)\b(?:this|the)\s+(?:repo|repository)\s+(?:contains|holds|has|provides|is\s+a\s+collection\s+of)\s+"
    r"(?:[\w-]+\s+){0,3}(?:examples?|samples?|tutorials?|demos?)\b")
ANSIBLE_EXAMPLES_REPOSITORY_CACHE = {}   # folder of a playbook -> the repository is one of examples
# play sections with work; a play without them ("tasks: []") exists only to gather facts for later plays
ANSIBLE_PLAY_SECTIONS = ("tasks", "pre_tasks", "post_tasks", "roles", "handlers")
# role defaults/, docs and examples hold sample values: there only a placeholder is skipped (changeme, example...,
# secret, test, short or one repeated character, or a comment that asks to change it); a value like a real secret
# still blocks
ANSIBLE_SAMPLE_PATH = re.compile(r"(?:^|/)(?:defaults|docs?|examples?)/")
ANSIBLE_SAMPLE_COMMENT = re.compile(r"(?i)#.*\b(?:change|replace|override|set this|your own)\b")
ANSIBLE_SAMPLE_SECRET = re.compile(
    r"(?i)^(?:(?:change[_-]?me|example|test|demo|sample|dummy|fake)\w*|secret|password|passwd|pass)$")
# password: 'str' in a table of type names (json type -> python type): a type, not a secret
ANSIBLE_TYPE_NAMES = {"str", "string", "int", "integer", "float", "number", "bool", "boolean", "dict", "list",
                      "object", "array", "raw", "path", "bytes"}
# a module argument of the key=value form: "mysql_user: name=drupal password=1234"
ANSIBLE_INLINE_ARGUMENT = re.compile(r"(?:^|\s)(?P<key>\w+)=(?P<value>'[^']*'|\"[^\"]*\"|[^\s'\"]\S*)")
# keys that hold variables, not module arguments: a secret there is a variable value
ANSIBLE_VARIABLE_HOLDERS = {"vars", "set_fact", "include_vars", "vars_prompt", "environment", "extra_vars",
                            "host_vars", "group_vars", "defaults", "module_defaults"}
# a key that names the server of the credentials, and a host of the documentation domains (RFC 2606: example.com,
# example.org, example.net, *.example, *.test, *.invalid)
ANSIBLE_HOST_KEY = re.compile(r"(?i)(?:host|server|url|endpoint|address|addr)\w*$")
ANSIBLE_EXAMPLE_HOST = re.compile(r"(?i)(?:^|[/@.'\"\s])(?:[\w-]+\.)*"
                                  r"(?:example\.(?:com|org|net)|[\w-]+\.(?:example|test|invalid))(?:[:/'\"\s]|$)")
ANSIBLE_SAMPLE_MIN_LENGTH = 8
# a health probe (uri .../healthz): only the status is read, the answer carries no data to trust
ANSIBLE_HEALTH_URL = re.compile(r"(?m)^[ \t]*-?[ \t]*url[ \t]*:[ \t]*[^\n#]*/(?:healthz?|livez|readyz)['\"]?[ \t]*$")
# uri and get_url mask their own password arguments (no_log in the module argument spec)
ANSIBLE_URL_MODULES = re.compile(r"^(?:ansible\.builtin\.|ansible\.windows\.)?(?:uri|get_url|win_uri|win_get_url)$")
ANSIBLE_URL_MASKED_KEYS = {"url_password", "password", "proxy_password"}
# a value that is not the secret itself: a hash of the password (password_hash, grub_hash, a *_hash variable)
# or a flag ("{{ ... | bool }}")
ANSIBLE_NOT_SECRET_VALUE = re.compile(
    r"\|\s*(?:password_hash|grub_hash)\b|^['\"]?\{\{\s*\w+_hash\s*\}\}['\"]?$|\|\s*bool\s*\)?\s*\}\}['\"]?$")
# password: '$6$salt$...' of the user module is a crypt hash, not the password itself
ANSIBLE_CRYPT_HASH_PATTERN = re.compile(r"^['\"]?\$(?:1|2[aby]?|5|6|7|y|gy)\$")
# password: '*' or '!' in a user task locks the account: a marker, not a secret
ANSIBLE_LOCKED_PASSWORDS = {"*", "!", "!!", "'*'", '"*"', "'!'", '"!"', "'!!'", '"!!"'}
# molecule scenarios, tests/ and tests/integration/, a CI test role (roles/shop-deploy-test-database/,
# roles/test_x/): test data, test certificates and test speed, not deployed code
ANSIBLE_TEST_PATH_PATTERN = re.compile(
    r"(?:^|/)(?:molecule|tests?)/|(?:^|/)roles/(?:[\w.-]*[-_])?tests?(?:[-_][\w.-]+)?/")
# a value made at random in this run and hashed (a per-run session name), not a stored secret:
# '{{ 99999 | random | string | hash("sha256") }}'
ANSIBLE_RANDOM_NONCE = re.compile(r"\|\s*random\b[^}]*\|\s*(?:hash|checksum|password_hash)\b")
# the variable joined to a folder ("{{ name + '/' ...", "{{ name }}/") or given as path:/dest:/src:
ANSIBLE_PATH_USE_TEMPLATE = (r"(?m)\{{\{{\s*{name}\s*(?:\+\s*['\"]/|~\s*['\"]/|\}}\}}/)"
                             r"|^[ \t]*-?[ \t]*(?:path|dest|src|chdir)[ \t]*:[ \t]*['\"]?\{{\{{\s*{name}\s*\}}\}}")
# a collection from git: git+https://..., git@host:org/x.git, https://.../x.git (in name: or source:)
ANSIBLE_GIT_SOURCE_PATTERN = re.compile(
    r"(?m)^[ \t]*-?[ \t]*(?:name|source)[ \t]*:[ \t]*['\"]?(?:git\+|git@|[^\s'\"]+\.git\b)")
# modules whose arguments land in the log or the output (a collection module masks its own no_log parameters)
ANSIBLE_LOGGED_ARGUMENT_MODULES = re.compile(
    r"^(?:ansible\.builtin\.|ansible\.windows\.|community\.windows\.)?(?:shell|command|raw|script|win_shell|win_command|"
    r"win_powershell|uri|win_uri|get_url|win_get_url|debug|set_fact|assert|fail|add_host|expect|lineinfile|copy|"
    r"template)$")
SHELLCHECK_LINE_PATTERN = re.compile(
    r"^.+?:(?P<line>\d+):\d+:\s*(?P<level>error|warning|note|style):\s*(?P<message>.*?)\s*\[(?P<rule>SC\d+)\]$")
# shellcheck rules that repeat an own check on the same line: the own finding stays (it also works without shellcheck)
SHELLCHECK_RULES_COVERED_BY_OWN = {"SC2115": "SH_RM_RF_VARIABLE"}
ANSIBLE_LINT_LINE_PATTERN = re.compile(
    r"^.+?:(?P<line>\d+)(?::\d+)?:\s*\[?(?P<rule>[\w\-]+(?:\[[\w\-]+\])?)\]?:?\s+(?P<message>.*)$")


# ---------- settings and programs ----------

def read_setting(name, default_value):   # review-check: allow DUPLICATE_FUNCTION this tool also runs without the report
    for value in (os.environ.get(name), passed_file(SETTINGS_FILE_VARIABLE)[0].get(name), passed_file(DEFAULTS_FILE_VARIABLE)[0].get(name)):
        if value:
            return str(value)
    return default_value


def read_number_setting(name, default_value):
    try:
        return int(read_setting(name, str(default_value)))
    except ValueError:
        return default_value


def run_program(command, time_limit):
    """(exit code, output, error output); exit code None when the program is missing or did not finish in time."""
    try:
        completed_process = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=time_limit,
                                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as error:
        return None, "", str(error)
    return (completed_process.returncode, completed_process.stdout.decode("utf-8", errors="replace"),
            completed_process.stderr.decode("utf-8", errors="replace"))


def find_program(names):
    for name in names:
        program_path = shutil.which(name)
        if program_path and "\\WindowsApps\\" not in program_path:   # the Microsoft Store stub is not the program
            return program_path
    return None


def read_text(file_path):
    """The text of a script. Windows PowerShell saves scripts and the output of > in UTF-16 with a byte order mark."""
    try:
        content = Path(file_path).read_bytes()
    except OSError:
        return ""
    encoding = "utf-16" if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
    return content.decode(encoding, errors="replace").replace("\r\n", "\n").replace("\r", "\n")


# ---------- which files ----------

def script_kind(file_path, source_text=None):
    """powershell and ansible (ops_areas), bash or None for a path relative to the repository root (forward slashes)."""
    normalized_path = file_path.replace("\\", "/")
    if SKIPPED_FOLDER_PATTERN.search("/" + normalized_path):
        return None
    lower_path = normalized_path.lower()
    if lower_path.endswith(POWERSHELL_EXTENSIONS):
        return "powershell" if ops_areas() else None
    if lower_path.endswith(BASH_EXTENSIONS):
        return "bash"
    if ops_areas() and lower_path.endswith(YAML_EXTENSIONS) and not NOT_ANSIBLE_NAME_PATTERN.search(lower_path):
        if ANSIBLE_PATH_PATTERN.search("/" + lower_path):
            return "ansible"
        text = source_text if source_text is not None else read_text(file_path)
        if ANSIBLE_NAME_PATTERN.search(lower_path) and re.search(r"^[ \t]*-?[ \t]*(collections|roles)[ \t]*:", text, re.MULTILINE):
            return "ansible"
        if ANSIBLE_TEXT_PATTERN.search(text):
            return "ansible"
        return None
    if "." not in os.path.basename(normalized_path):
        first_line = (source_text if source_text is not None else read_text(file_path))[:200].split("\n", 1)[0]
        if re.match(r"^#!.*\b(ba)?sh\b", first_line):
            return "bash"
    return None


# ---------- PowerShell: text without strings and comments ----------

class PowerShellScanner:
    """Walks the text once and builds two copies of the same length: code (strings and comments replaced by spaces,
    quotes stay) and uncommented code (only comments replaced), plus the string literals (line, quote, value)."""

    def __init__(self, text):
        self.text = text
        self.position = 0
        self.line_number = 1
        self.code = []
        self.uncommented = []
        self.strings = []

    def scan(self):
        while self.position < len(self.text):
            pair = self.text[self.position:self.position + 2]
            if pair == "<#":
                self.skip_comment_until("#>")
            elif pair[0] == "#":
                self.skip_comment_until("\n", keep_end=True)
            elif self.is_here_string_start(pair):
                self.read_here_string(pair[1])
            elif pair[0] in ("'", '"'):
                self.read_quoted_string(pair[0])
            else:
                self.copy(2 if pair[0] == "`" else 1)   # a backtick escapes the next character
        return self.code, self.uncommented, self.strings

    def copy(self, length):
        part = self.text[self.position:self.position + length]
        self.code.append(part)
        self.uncommented.append(part)
        self.line_number += part.count("\n")
        self.position += len(part)

    def blank(self, part, keep_in_uncommented):
        for character in part:
            self.code.append("\n" if character == "\n" else " ")
            self.uncommented.append(character if keep_in_uncommented or character == "\n" else " ")
        self.line_number += part.count("\n")
        self.position += len(part)

    def skip_comment_until(self, end_text, keep_end=False):
        end = self.text.find(end_text, self.position)
        if end < 0:
            end = len(self.text)
        elif not keep_end:
            end += len(end_text)
        self.blank(self.text[self.position:end], False)

    def is_here_string_start(self, pair):
        after_opening = self.text[self.position + len(pair):self.position + len(pair) + HERE_STRING_LOOKAHEAD]
        return pair in ("@'", '@"') and after_opening.lstrip(" \t")[:1] in ("\n", "\r")

    def read_here_string(self, quote):
        closing = "\n" + quote + "@"
        end = self.text.find(closing, self.position + 2)
        end = len(self.text) if end < 0 else end + len(closing)
        part = self.text[self.position:end]
        self.strings.append((self.line_number, quote, part[2:-2]))
        self.copy(1)
        self.blank(part[1:], True)

    def quoted_string_end(self, quote):
        end = self.position + 1
        while end < len(self.text):
            character = self.text[end]
            is_doubled_quote = character == quote and self.text[end + 1:end + 2] == quote   # '' or "" inside
            if (quote == '"' and character == "`") or is_doubled_quote:
                end += 2
            elif character == quote:
                return end
            else:
                end += 1
        return len(self.text) - 1

    def read_quoted_string(self, quote):
        end = self.quoted_string_end(quote)
        value = self.text[self.position + 1:end]
        self.strings.append((self.line_number, quote, value))
        self.copy(1)
        self.blank(value, True)
        if self.position < len(self.text):
            self.copy(1)


class PowerShellText:
    """The script split into lines: code (strings and comments blanked), code with strings (comments blanked),
    string literals, statements joined over ` and | line ends, block depth and loop lines."""

    def __init__(self, source_text):
        self.raw_lines = source_text.splitlines()
        code_characters, uncommented_characters, self.strings = PowerShellScanner(source_text).scan()
        self.code_lines = "".join(code_characters).splitlines()
        self.uncommented_lines = "".join(uncommented_characters).splitlines()
        line_count = len(self.raw_lines)
        for line_list in (self.code_lines, self.uncommented_lines):
            line_list.extend([""] * (line_count - len(line_list)))
        self.statements = self.join_statements()
        self.depth_at_line_start, self.loop_lines, self.headers_at_line_start = BlockTracker().measure(self.code_lines)

    def join_statements(self):
        """(first line, last line, code, code with strings) for each statement; ` or | at a line end continues it."""
        statements, index = [], 0
        while index < len(self.code_lines):
            first_index = index
            while self.code_lines[index].rstrip().endswith(("`", "|")) and index + 1 < len(self.code_lines):
                index += 1
            code_parts = self.code_lines[first_index:index + 1]
            uncommented_parts = self.uncommented_lines[first_index:index + 1]
            statements.append((first_index + 1, index + 1, " ".join(part.rstrip().rstrip("`") for part in code_parts),
                               " ".join(part.rstrip().rstrip("`") for part in uncommented_parts)))
            index += 1
        return statements

    def strings_on_lines(self, first_line, last_line):
        return [(quote, value) for line_number, quote, value in self.strings if first_line <= line_number <= last_line]


class BlockTracker:
    """Depth of { and ( at the start of each line, the lines inside loop blocks (foreach, for, while, do,
    ForEach-Object) and the headers of the blocks around each line (the code before each open {)."""

    def __init__(self):
        self.block_stack = []   # True for a loop block
        self.header_stack = []   # the code before each open { ("(" for a parenthesis)
        self.parenthesis_depth = 0   # ; inside ( ) does not end the statement: for ($i = 0; $i -lt 5; $i++)
        self.statement_text = ""
        self.last_statement_text = ""

    def measure(self, code_lines):
        depth_at_line_start, loop_lines, headers_at_line_start = [], set(), []
        for line_index, code_line in enumerate(code_lines):
            depth_at_line_start.append(len(self.block_stack))
            headers_at_line_start.append(tuple(header for header in self.header_stack if header != "("))
            is_loop_line = any(self.block_stack)
            self.statement_text = ""
            for character in code_line:
                is_loop_line = self.read_character(character) or is_loop_line
            if self.statement_text.strip():
                self.last_statement_text = self.statement_text
            if is_loop_line or any(self.block_stack):
                loop_lines.add(line_index + 1)
        return depth_at_line_start, loop_lines, headers_at_line_start

    def read_character(self, character):
        """Returns True when a loop block opens here."""
        if character == "{":
            prefix = self.statement_text if self.statement_text.strip() else self.last_statement_text
            is_loop_block = bool(LOOP_START_PATTERN.search(prefix.rstrip()))
            self.block_stack.append(is_loop_block)
            self.header_stack.append(prefix.strip())
            self.statement_text, self.last_statement_text = "", ""
            return is_loop_block
        if character == ";" and self.parenthesis_depth == 0:
            self.statement_text, self.last_statement_text = "", ""
            return False
        if character == "(":   # parentheses count for the depth, the statement goes on
            self.block_stack.append(False)
            self.header_stack.append("(")
            self.parenthesis_depth += 1
        elif character in "})" and self.block_stack:
            self.block_stack.pop()
            self.header_stack.pop()
            if character == ")" and self.parenthesis_depth > 0:
                self.parenthesis_depth -= 1
        self.statement_text += character
        return False


# ---------- form helpers ----------
# One way of writing is read here once; the checks below ask these helpers and do not parse the text themselves.

ASSIGNMENT_TEMPLATE = r"(?im)^[ \t;{{]*\$(?:script:|global:|local:)?{}\s*=(?!=)\s*(?P<value>.+)$"
FIXED_ROOT_PATTERN = re.compile(r"(?i)^\$(?:env:\w+|PSScriptRoot|HOME|PWD)$")   # never empty: a root plus a fixed name
TEST_SCRIPT_PATTERN = re.compile(r"(?i)(?:^|/)(?:tests?|spec)/|\.tests?\.ps1$|(?:^|[/_.-])(?:test|smoke)[\w-]*\.ps1$|"
                                 r"[_.-](?:test|smoke)\.ps1$")


def tracked_powershell_files(file_path):
    """Other PowerShell scripts of the repository of this file (git ls-files), as paths to read."""
    folder = os.path.dirname(os.path.abspath(file_path))
    return [path for path in _tracked_powershell_files_in(folder)
            if os.path.normcase(path) != os.path.normcase(os.path.abspath(file_path))]


_TRACKED_FILES_CACHE = {}


def _tracked_powershell_files_in(folder):
    if folder not in _TRACKED_FILES_CACHE:
        root = repository_root(folder)
        _TRACKED_FILES_CACHE[folder] = [os.path.abspath(os.path.join(root, name)) for name in tracked_files(root)
                                        if name.lower().endswith(POWERSHELL_EXTENSIONS)]
    return _TRACKED_FILES_CACHE[folder]


def project_powershell_convention(file_path, pattern):
    """True when the repository has other PowerShell scripts and none of them matches pattern: the project does
    not use that line (Set-StrictMode, $ErrorActionPreference = 'Stop'); a new script follows the project."""
    others = [path for path in tracked_powershell_files(file_path) if os.path.isfile(path)]
    return bool(others) and not any(pattern.search(read_text(path)) for path in others)


def is_powershell_test_script(file_path):
    """A test or smoke-test script: *.tests.ps1, *.test.ps1, test-*.ps1, smoke-*.ps1, a tests/ folder."""
    return bool(TEST_SCRIPT_PATTERN.search(file_path.replace("\\", "/")))


def script_variables(ps_text):
    """Variables the code reads or writes, lower case, without automatic ones ($true, $_, $args...) and env:."""
    names = set()
    for variable_match in re.finditer(r"\$(?:\{)?(?:(script|global|local|env|using):)?(\w+)", "\n".join(ps_text.code_lines)):
        if variable_match.group(1) and variable_match.group(1).lower() in ("env", "using"):
            continue
        if variable_match.group(2).lower() not in AUTOMATIC_VARIABLES:
            names.add(variable_match.group(2).lower())
    return names


def assigned_values(ps_text, variable_name, before_line):
    """The right sides (code with strings) of $name = ... before the line, nearest first."""
    pattern = re.compile(ASSIGNMENT_TEMPLATE.format(re.escape(variable_name)))
    values = []
    for line_text in reversed(ps_text.uncommented_lines[:before_line - 1]):
        for assignment_match in pattern.finditer(line_text):
            values.append(assignment_match.group("value").split(";")[0].strip())
    return values


def is_fixed_path_value(ps_text, value, before_line, steps=3):
    """A path that is never empty or a root: a literal, or Join-Path / a string of a root ($env:X, $PSScriptRoot,
    $HOME) or of other fixed values with a literal part. Variables are followed back up to steps assignments."""
    value = value.strip()
    join_match = re.match(r"(?i)^\(?\s*Join-Path\s+(?:-Path\s+)?(\S+)\s+(?:-ChildPath\s+)?(\S+)\s*\)?$", value)
    if join_match:
        parts = [join_match.group(1), join_match.group(2)]
    elif re.match(r"^(['\"]).*\1$", value):
        inner = value[1:-1]
        if value[0] == "'" or "$" not in inner:
            return bool(inner.strip()) and not DRIVE_ROOT_PATTERN.match(inner.strip())
        parts = re.findall(r"\$\{?(?:env:)?\w+\}?|[^$]+", inner)
        has_literal = any(not part.startswith("$") and part.strip("\\/ ") for part in parts)
        return has_literal and all(part_is_fixed(ps_text, part, before_line, steps) for part in parts
                                   if part.startswith("$"))
    else:
        return False
    literal_part = any(re.match(r"^(['\"])[^$]*\1$", part) and part.strip("'\"\\/ ") for part in parts)
    named_part = any(part.startswith("$") and not FIXED_ROOT_PATTERN.match(part) for part in parts)
    if not literal_part and not named_part:
        return False
    return all(part_is_fixed(ps_text, part, before_line, steps) for part in parts)


def part_is_fixed(ps_text, part, before_line, steps):
    part = part.strip().replace("{", "").replace("}", "")
    if FIXED_ROOT_PATTERN.match(part):
        return True
    if re.match(r"^(['\"])[^$]*\1$", part):
        return bool(part.strip("'\" "))
    name_match = re.match(r"(?i)^\$(?:script:|global:|local:)?(\w+)$", part)
    if not name_match or steps <= 0:
        return False
    values = assigned_values(ps_text, name_match.group(1), before_line)
    return bool(values) and all(is_fixed_path_value(ps_text, item, before_line, steps - 1) for item in values)


VARIABLE_USE_PATTERN = re.compile(r"\$(?:\{)?(?:(script|global|local|env|using|private):)?(\w+)\}?(?P<assign>\s*(?:[-+*/]?=(?!=)|\+\+|--))?")
DECLARING_PATTERN = re.compile(r"(?i)(?:\]\s*$|\(\s*$|,\s*$|foreach\s*\(\s*$|\[ref\]\s*$|-(?:Variable|OutVariable|ErrorVariable|"
                               r"PipelineVariable)\s+$)")


def reads_unset_variable(ps_text):
    """A variable is read before any line sets it (=, a param or a [type] declaration, foreach, -OutVariable):
    what Set-StrictMode catches. Reading in the order of the text; every scope counts as one."""
    known = set()
    expanded_by_line = {}
    for line_number, quote, value in ps_text.strings:
        if quote == '"':   # "Hello $name" reads $name; '...' is literal text
            expanded_by_line.setdefault(line_number, []).append(value)
    for line_index, line_text in enumerate(ps_text.code_lines):
        for value in expanded_by_line.get(line_index + 1, ()):
            for use in VARIABLE_USE_PATTERN.finditer(value.replace("`$", "")):
                name = use.group(2).lower()
                if (use.group(1) or "").lower() not in ("env", "using") and name not in known \
                        and name not in AUTOMATIC_VARIABLES and name not in POWERSHELL_AUTOMATIC_NAMES:
                    return True
        for use in VARIABLE_USE_PATTERN.finditer(line_text):
            scope, name = (use.group(1) or "").lower(), use.group(2).lower()
            if scope in ("env", "using") or name in AUTOMATIC_VARIABLES or name in POWERSHELL_AUTOMATIC_NAMES:
                continue
            if use.group("assign") or DECLARING_PATTERN.search(line_text[:use.start()]):
                known.add(name)
            elif name not in known:
                return True
    return False


def has_param_block(ps_text):
    for line_index, code_line in enumerate(ps_text.code_lines):
        if ps_text.depth_at_line_start[line_index] == 0 and re.match(r"(?i)^\s*(?:\[CmdletBinding|param\s*\()", code_line):
            return True
    return False


# ---------- PowerShell checks ----------

class ScriptChecker:
    def __init__(self, file_path, changed_lines, is_new_file, findings):
        self.file_path = file_path
        self.changed_lines = changed_lines
        self.is_new_file = is_new_file
        self.findings = findings
        self.own_codes = set()   # (line, code) of own findings in this file

    def is_changed(self, first_line, last_line=None):
        return any(line in self.changed_lines for line in range(first_line, (last_line or first_line) + 1))

    def add(self, severity, line_number, code, *message_values, fix_hint=None, sub_rule=""):
        message, default_fix_hint = FINDING_TEXTS[code]
        fix_hint = fix_hint or default_fix_hint
        self.own_codes.add((line_number, code))
        self.findings.add(severity, self.file_path, line_number, code, message.format(*message_values), fix_hint,
                          sub_rule=sub_rule)


def check_calls_of_scripts(file_path, changed_lines, findings):
    """The parameters a Python, YAML or PowerShell file gives to a .ps1 of the repository against the param block of that script."""
    if ops_areas():
        check_script_calls(ScriptChecker(file_path, changed_lines, False, findings))


def targets_powershell_7(source_text):
    return bool(re.search(r"(?im)^[ \t]*#Requires[ \t]+-Version[ \t]+[67]", source_text))


def is_library_file(file_path, ps_text):
    """A .psm1, or a file of functions without its own param block (it is dot-sourced): StrictMode and Stop belong
    to the script that loads it."""
    if file_path.lower().endswith(".psm1"):
        return True
    code_text = "\n".join(ps_text.code_lines)
    if not FUNCTION_DEFINITION_PATTERN.search(code_text):
        return False
    for line_index, code_line in enumerate(ps_text.code_lines):
        if ps_text.depth_at_line_start[line_index] == 0 and re.match(r"(?i)^\s*(?:\[CmdletBinding|param\s*\()", code_line):
            return False
    return True


def defined_function_names(ps_text):
    return {name.lower() for name in FUNCTION_DEFINITION_PATTERN.findall("\n".join(ps_text.code_lines))}


class PowerShellContext:
    """What every statement check of one file needs."""

    def __init__(self, checker, source_text):
        self.checker = checker
        self.ps_text = PowerShellText(source_text)
        self.is_target_7 = targets_powershell_7(source_text)
        self.code_text = "\n".join(self.ps_text.code_lines)
        self.uncommented_text = "\n".join(self.ps_text.uncommented_lines)
        self.sets_stop = bool(STOP_PREFERENCE_PATTERN.search(self.uncommented_text))
        self.empty_arrays = set(EMPTY_ARRAY_ASSIGNMENT_PATTERN.findall(self.code_text))
        self.param_lines = param_block_lines(self.ps_text.code_lines)
        self.own_functions = defined_function_names(self.ps_text)


class Statement:
    """One statement: its lines, code without strings and comments, code with strings, string literals."""

    def __init__(self, ps_text, first_line, last_line, code, uncommented):
        self.first_line = first_line
        self.last_line = last_line
        self.code = code
        self.uncommented = uncommented
        self.strings = ps_text.strings_on_lines(first_line, last_line)

    def string_values(self):
        return [value for _, value in self.strings]


def check_powershell_file(checker, source_text):
    context = PowerShellContext(checker, source_text)
    if checker.is_new_file and not checker.file_path.lower().endswith(".tests.ps1"):
        check_powershell_structure(checker, context)
    for first_line, last_line, code, uncommented in context.ps_text.statements:
        if not code.strip() or not checker.is_changed(first_line, last_line):
            continue
        statement = Statement(context.ps_text, first_line, last_line, code, uncommented)
        for statement_check in STATEMENT_CHECKS:
            statement_check(context, statement)
    check_powershell_file_level(checker, context)
    check_powershell_tree(checker, source_text)
    check_unneeded_functions(checker, source_text)


STRICT_MODE_PATTERN = re.compile(r"(?i)Set-StrictMode\s+-Version|Set-PSDebug\s+-Strict")
ERROR_ACTION_STOP_PATTERN = re.compile(r"(?i)-ErrorAction\s+['\"]?Stop\b|\bErrorAction\s*=\s*['\"]Stop['\"]")
TRY_PATTERN = re.compile(r"(?i)(?<![\w-])try\s*\{|(?<![\w-])try\s*$")


def check_powershell_structure(checker, context):
    ps_text = context.ps_text
    if is_library_file(checker.file_path, ps_text):
        return
    has_variables = bool(script_variables(ps_text))   # a list of commands: StrictMode and Stop change nothing
    if not STRICT_MODE_PATTERN.search(context.code_text) and has_variables and reads_unset_variable(ps_text) \
            and not project_powershell_convention(checker.file_path, STRICT_MODE_PATTERN):
        checker.add(BLOCKING, 1, "PS_NO_STRICT_MODE", sub_rule="new-script")
    handles_errors = bool(ERROR_ACTION_STOP_PATTERN.search(context.uncommented_text)
                          and TRY_PATTERN.search(context.code_text))
    if not context.sets_stop and has_variables and not handles_errors \
            and not project_powershell_convention(checker.file_path, STOP_PREFERENCE_PATTERN):
        checker.add(BLOCKING, 1, "PS_NO_STOP", sub_rule="new-script")
    if re.search(r"(?i)SupportsShouldProcess", context.code_text) or not has_param_block(ps_text) \
            or is_powershell_test_script(checker.file_path) or OWN_DRY_RUN_PATTERN.search(context.code_text):
        return
    own_processes = started_process_variables(ps_text)
    for first_line, _, code, _ in ps_text.statements:
        change_command = first_change_command(code, context.own_functions, own_processes, context.code_text)
        if change_command:
            checker.add(BLOCKING, first_line, "PS_NO_SHOULDPROCESS", change_command, sub_rule="system-change")
            return


def started_process_variables(ps_text):
    """Variables that hold processes the script started itself (Start-Process -PassThru), and the loop variables
    over them."""
    names = set()
    for line_text in ps_text.code_lines:
        started = re.search(r"(?i)\$(\w+)\s*\+?=\s*(?:@\()?\s*Start-Process\b.*-PassThru", line_text)
        if started:
            names.add(started.group(1).lower())
    for line_text in ps_text.code_lines:
        loop = re.search(r"(?i)foreach\s*\(\s*\$(\w+)\s+in\s+\$(\w+)", line_text)
        if loop and loop.group(2).lower() in names:
            names.add(loop.group(1).lower())
    return names


def stops_own_process(code, own_processes, code_text):
    """Stop-Process of a process this script started: Stop-Process -Id $child.Id, $proc | Stop-Process, or
    Get-Process <name> | Stop-Process in a script that starts programs itself."""
    if not re.search(r"(?i)(?<![\w-])(?:Stop-Process|kill|spps)\b", code):
        return False
    used = {name.lower() for name in re.findall(r"\$(\w+)", code)}
    if used & own_processes:
        return True
    return bool(re.search(r"(?i)Get-Process\b[^|]*\|\s*Stop-Process", code)) and \
        bool(re.search(r"(?i)(?<![\w-])Start-Process\b", code_text))


def first_change_command(code, own_functions, own_processes=frozenset(), code_text=""):
    """The first command of the statement that changes the system; functions of this file are not counted
    (PSScriptAnalyzer checks ShouldProcess of functions), nor Stop-Process of the script's own processes."""
    for command_match in CHANGE_COMMAND_PATTERN.finditer(code):
        command_name = command_match.group(1).lower()
        if command_name in NOT_CHANGING_COMMANDS or command_name in own_functions:
            continue
        if command_name == "stop-process" and stops_own_process(code, own_processes, code_text):
            continue
        return command_match.group(1)
    native_match = NATIVE_CHANGE_PATTERN.search(code) or START_PROCESS_INSTALLER_PATTERN.search(code)
    return native_match.group(1).split()[0] if native_match else None




def is_secret_literal(secret_match, name):
    value = secret_match.group("value")
    if PLACEHOLDER_VALUE_PATTERN.search(value) or NOT_SECRET_NAME_PATTERN.search(name):
        return False
    is_expanded_string = secret_match.group(2) == '"' and "$" in value
    return not is_expanded_string


def check_secret_literals(context, statement):
    if PESTER_TEST_PATH_PATTERN.search(context.checker.file_path.replace("\\", "/")):
        return   # Pester tests sign in with fixture values, as SECRET_LITERAL skips test_*.py and tests/
        # (labelled noise in all 3 cases); not is_test_script: Test-Credential.ps1 and environments/test/ are product code
    for secret_pattern in (SECRET_VARIABLE_PATTERN, SECRET_PARAMETER_PATTERN, SECURE_STRING_LITERAL_PATTERN):
        for secret_match in secret_pattern.finditer(statement.uncommented):
            is_secure_string = secret_pattern is SECURE_STRING_LITERAL_PATTERN
            name = "ConvertTo-SecureString" if is_secure_string else secret_match.group(1)
            if is_secret_literal(secret_match, name):
                if is_secure_string:
                    context.checker.add(BLOCKING, statement.first_line, "PS_SECRET_LITERAL", name,
                                        sub_rule="secure-string-literal")
                elif secret_pattern is SECRET_PARAMETER_PATTERN:
                    context.checker.add(BLOCKING, statement.first_line, "PS_SECRET_LITERAL", name,
                                        sub_rule="parameter-literal")
                else:
                    context.checker.add(BLOCKING, statement.first_line, "PS_SECRET_LITERAL", name,
                                        sub_rule="variable-literal")
                return


OUTPUT_VARIABLE_PATTERN = re.compile(r"^\s*\$(?:script:|global:|local:)?(\w+)\s*=")




SESSION_PATTERN = re.compile(r"(?i)(?<![\w-])(New-PSSession|New-CimSession)\b")


def check_loops(context, statement):
    is_in_loop = statement.first_line in context.ps_text.loop_lines
    session_match = SESSION_PATTERN.search(statement.code)
    if session_match and is_in_loop:
        context.checker.add(CHECK, statement.first_line, "PS_SESSION_IN_LOOP", session_match.group(1),
                            sub_rule="session-per-item")
    growing_arrays = [name for name in PLUS_EQUALS_PATTERN.findall(statement.code) if name in context.empty_arrays
                      and not rewrites_file_lines(context.ps_text, name, statement)]
    if growing_arrays and is_in_loop:
        context.checker.add(CHECK, statement.first_line, "PS_ARRAY_PLUS_EQUALS", "$" + growing_arrays[0],
                            sub_rule="append-in-loop")


LINES_AROUND_FILE_REWRITE = 15


def rewrites_file_lines(ps_text, array_name, statement):
    """The array collects the lines of a text file read with Get-Content $path and is written back to the same
    $path (a .env or settings file edited in place): as many items as lines of a file a person edits."""
    before = ps_text.uncommented_lines[max(0, statement.first_line - 1 - LINES_AROUND_FILE_REWRITE):statement.first_line]
    paths = set()
    for line_text in before:
        paths.update(re.findall(r"(?i)Get-Content\s+(?:-(?:Literal)?Path\s+)?\$(\w+)", line_text))
    after = ps_text.uncommented_lines[statement.last_line:statement.last_line + LINES_AROUND_FILE_REWRITE]
    array_pattern = re.compile(r"(?i)\$" + re.escape(array_name) + r"\b")
    return any(array_pattern.search(line_text) and re.search(r"(?i)\$" + re.escape(path) + r"\b", line_text)
               for line_text in after for path in paths)


TEMP_REMOVE_LINES = 10   # a temporary file removed this many lines after it is made lives only for these lines


def removed_soon_after(ps_text, statement):
    """$x = <temporary path> and Remove-Item $x a few lines later: the file lives only between them."""
    assignment = OUTPUT_VARIABLE_PATTERN.match(statement.code)
    if not assignment:
        return False
    variable = re.compile(r"(?i)(?:Remove-Item|del|rm|ri)\b[^;|]*\$" + re.escape(assignment.group(1)) + r"\b")
    after = ps_text.code_lines[statement.last_line:statement.last_line + TEMP_REMOVE_LINES]
    return any(variable.search(line_text) for line_text in after)


def check_powershell_fixed_temporary_path(context, statement):
    uncommented = statement.uncommented
    for temp_match in FIXED_TEMP_PATTERN.finditer(uncommented):
        path_part = temp_match.group("rest") if temp_match.group("rest") is not None else temp_match.group("name")
        text_after_path = uncommented[temp_match.end():temp_match.end() + TEXT_AFTER_TEMP_PATH_LENGTH]
        continues_name = re.match(r"(?i)\s*(?:\+|-f\b|-join\b)", text_after_path)   # 'app-' + $id: the name goes on
        if path_part and not UNIQUE_NAME_PATTERN.search(path_part) \
                and not (continues_name and UNIQUE_NAME_PATTERN.search(text_after_path)) \
                and not removed_soon_after(context.ps_text, statement):
            context.checker.add(CHECK, statement.first_line, "PS_FIXED_TEMP_NAME", path_part[:MAXIMUM_SHOWN_PATH_LENGTH],
                                sub_rule="fixed-temp-name")
            return


def check_relative_path(context, statement):
    if "$PSScriptRoot" in statement.uncommented or not FILE_COMMAND_PATTERN.search(statement.code):
        return
    relative_values = [value for value in statement.string_values() if RELATIVE_PATH_PATTERN.match(value)]
    bare_match = RELATIVE_PATH_PATTERN.search(statement.code)
    if relative_values or bare_match:
        shown_path = relative_values[0] if relative_values else bare_match.group(0)
        context.checker.add(CHECK, statement.first_line, "PS_CURRENT_FOLDER", shown_path, sub_rule="relative-path")


# An OU or object of AD (OU=Users,DC=corp,DC=local) and a share (\\fs01\deploy) in a string: the place the script
# works on, not code. A param() block is fine: its defaults are the parameters.
DISTINGUISHED_NAME_PATTERN = re.compile(r"(?i)\b(?:OU|CN)=[^,]+(?:,[^,]+)*?,DC=[\w-]+(?:,DC=[\w-]+)*"
                                        r"|\bDC=[\w-]+(?:,DC=[\w-]+)+")
UNC_PATH_PATTERN = re.compile(r"^\\\\(?!(?:localhost|127\.0\.0\.1)\\)[A-Za-z0-9][\w.-]*\\[^\\]", re.I)   # not this machine
PARAM_BLOCK_START_PATTERN = re.compile(r"(?i)(?:^|[\s{])param\s*\(")


def param_block_lines(code_lines):
    """Line numbers (from 1) of the param(...) blocks of the script and of its functions (code without strings)."""
    lines, depth = set(), 0
    for number, line in enumerate(code_lines, start=1):
        start = PARAM_BLOCK_START_PATTERN.search(line) if depth == 0 else None
        if depth == 0 and not start:
            continue
        lines.add(number)
        for character in line[start.end() - 1:] if start else line:
            depth += 1 if character == "(" else -1 if character == ")" else 0
            if depth == 0:
                break
    return lines


def check_hardcoded_target(context, statement):
    if context.param_lines & set(range(statement.first_line, statement.last_line + 1)) \
            or context.checker.file_path.lower().endswith(".tests.ps1"):
        return
    for value in statement.string_values():
        found = DISTINGUISHED_NAME_PATTERN.search(value)
        if found:
            context.checker.add(CHECK, statement.first_line, "PS_HARDCODED_TARGET",
                                ("AD path " + found.group(0))[:MAXIMUM_SHOWN_VALUE_LENGTH], sub_rule="ad-path")
            return
        if UNC_PATH_PATTERN.search(value):
            context.checker.add(CHECK, statement.first_line, "PS_HARDCODED_TARGET",
                                ("share " + value)[:MAXIMUM_SHOWN_VALUE_LENGTH], sub_rule="unc-share")
            return


ANSI_WRITE_COMMANDS = ("set-content", "add-content")   # Windows PowerShell 5.1 writes them in ANSI: ASCII is the same


def writes_ascii_literal(statement, command):
    """Set-Content / Add-Content -Value 'x' with only ASCII literals: ANSI and UTF-8 write the same bytes."""
    if command.lower() not in ANSI_WRITE_COMMANDS:
        return False
    value_match = re.search(r"(?i)-Value\s+(.*?)(?:\s-\w|\||$)", statement.uncommented)
    if not value_match:
        return False
    value_text = value_match.group(1).strip()
    literal_parts = re.findall(r"'[^']*'|\"[^\"$`]*\"", value_text)
    rest = re.sub(r"'[^']*'|\"[^\"$`]*\"|,|\s", "", value_text)
    return bool(literal_parts) and not rest and all(re.match(r"^[\x20-\x7e]*$", part) for part in literal_parts)


def check_default_encoding(context, statement):
    if context.is_target_7 or is_powershell_test_script(context.checker.file_path):
        return
    write_match = WRITE_WITHOUT_ENCODING_PATTERN.search(statement.code)
    if write_match and not re.search(r"(?i)-Encoding\b", statement.code):
        if not writes_ascii_literal(statement, write_match.group(1)):
            context.checker.add(CHECK, statement.first_line, "PS_DEFAULT_ENCODING", write_match.group(1),
                                sub_rule="write-cmdlet")
    elif REDIRECT_TO_FILE_PATTERN.search(statement.code.replace("2>&1", "    ")):
        context.checker.add(CHECK, statement.first_line, "PS_DEFAULT_ENCODING", "the > redirect", sub_rule="redirect")


STATEMENT_CHECKS = (
    check_secret_literals, check_loops, check_powershell_fixed_temporary_path, check_relative_path, check_default_encoding, check_hardcoded_target,
)


def first_matching_line(ps_text, pattern):
    for line_index, line_text in enumerate(ps_text.code_lines):
        if pattern.search(line_text):
            return line_index + 1
    return None


NAME_AS_ARGUMENT_PATTERN = re.compile(r"(?i)(?:Get-Command|Get-Help|gcm|Get-Alias)\s+(?:-Name\s+)?$")


def first_slow_command(ps_text):
    """(line, command, sub-rule) of the first command the progress bar slows down: an archive, a copy to a remote session. A
    command name given to Get-Command is not a call."""
    for first_line, _, code, _ in ps_text.statements:
        for slow_match in SLOW_PROGRESS_PATTERN.finditer(code):
            if NAME_AS_ARGUMENT_PATTERN.search(code[:slow_match.start()]):
                continue
            command = slow_match.group(0)
            if re.match(r"(?i)Copy-Item", command):
                return first_line, "Copy-Item -ToSession", "copy-to-session"
            return first_line, command, "archive"
    return None


def check_powershell_file_level(checker, context):
    """Checks that need the whole file; reported on the first line that needs them, only when it changed."""
    ps_text, uncommented_text, is_target_7 = context.ps_text, context.uncommented_text, context.is_target_7
    slow = first_slow_command(ps_text)
    if slow and checker.is_changed(slow[0]) and not is_target_7:
        if not re.search(r"(?i)\$ProgressPreference\s*=", uncommented_text):
            if slow[2] == "copy-to-session":
                checker.add(CHECK, slow[0], "PS_PROGRESS", slow[1], sub_rule="copy-to-session")
            else:
                checker.add(CHECK, slow[0], "PS_PROGRESS", slow[1], sub_rule="archive")
    ad_write_line = first_matching_line(ps_text, AD_WRITE_PATTERN)
    if ad_write_line and checker.is_changed(ad_write_line) and first_matching_line(ps_text, AD_READ_PATTERN):
        if not re.search(r"(?i)-Server\b|PSDefaultParameterValues", uncommented_text):
            checker.add(CHECK, ad_write_line, "PS_AD_NO_SERVER", sub_rule="no-pinned-controller")


# ---------- bash form helpers ----------
# One helper reads one part of a shell form in every way of writing it (quotes, continuation lines, here-documents,
# set options, function arguments); the checks below ask the helpers, a new way of writing goes into its helper once.

def strip_bash_comment(line):
    """The line without a # comment outside quotes."""
    quote = None
    for index, character in enumerate(line):
        if quote:
            if character == quote:
                quote = None
        elif character in ("'", '"'):
            quote = character
        elif character == "#" and (index == 0 or line[index - 1] in " \t;"):
            return line[:index]
    return line


def mask_shell_quotes(text):
    """The text with the inside of '...' and "..." (and an escaped character) replaced by _, same length, quotes
    kept: a > or | inside a quoted argument (curl -d '<?xml ...?>') is not a redirect or a pipe."""
    result, quote, escaped = [], None, False
    for character in text:
        if escaped:
            result.append("_")
            escaped = False
        elif character == "\\" and quote != "'":
            result.append("_" if quote else character)
            escaped = True
        elif quote:
            quote = None if character == quote else quote
            result.append(character if quote is None else "_")
        else:
            quote = character if character in ("'", '"') else None
            result.append(character)
    return "".join(result)


def shell_command_end(text):
    """Where the first simple command of the text ends: at | ; && || & or a ) it did not open, outside quotes.
    curl ... -H @<(printf ...) --max-time 5 | jq: the <(...) is a part of curl; 2>&1 and &> do not end it."""
    masked = mask_shell_quotes(text)
    depth = 0
    for index, character in enumerate(masked):
        if character == "(":
            depth += 1
        elif character == ")":
            if depth == 0:
                return index
            depth -= 1
        elif depth == 0 and character in "|;":
            return index
        elif depth == 0 and character == "&" and masked[index - 1:index] not in (">", "<") \
                and masked[index + 1:index + 2] != ">":
            return index
    return len(text)


def shell_words(text):
    """Words of a command text, quotes removed ("$x" stays $x, '' is an empty word); None when the quotes do not close."""
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return None


def shell_heredoc_bodies(lines):
    """Line index of each here-document body line and of its end word -> the line that opened it (cat > f <<'EOF',
    psql <<-EOSQL): the body is text for that command, not commands of the script."""
    bodies, index = {}, 0
    while index < len(lines):
        match = SH_HEREDOC_START_PATTERN.search(lines[index])
        if not match or mask_shell_quotes(lines[index])[match.start()] == "_":   # «<<» inside a quoted text
            index += 1
            continue
        opener, word, strip_tabs = lines[index], match.group(3), bool(match.group(1))
        index += 1
        while index < len(lines) and (lines[index].lstrip("\t") if strip_tabs else lines[index]).rstrip() != word:
            bodies[index] = opener
            index += 1
        if index < len(lines):
            bodies[index] = opener
        index += 1
    return bodies


def shell_logical_lines(lines, heredoc_bodies=None):
    """(first line index, text) of each command line: continuation lines joined, here-document bodies and empty
    lines left out."""
    bodies = shell_heredoc_bodies(lines) if heredoc_bodies is None else heredoc_bodies
    logical, current, start = [], "", 0
    for index, line in enumerate(lines):
        if index in bodies:
            continue
        stripped = line.strip()
        if not stripped and not current:
            continue
        if not current:
            start = index
        current = (current + " " + stripped).strip()
        if current.endswith("\\"):
            current = current[:-1].rstrip()
            continue
        if current:
            logical.append((start, current))
        current = ""
    if current:
        logical.append((start, current))
    return logical


def shell_options_in_effect(source_text, lines):
    """Shell options the script turns on, by name (errexit, nounset, pipefail, xtrace): set -e, set -eu,
    set -Eeuo pipefail, set -o errexit -o nounset (also after ; or then), shopt -so errexit, and the flags of the
    shebang (#!/bin/bash -e). lines: the lines without comments."""
    options, texts = set(), []
    first_line = source_text.split("\n", 1)[0]
    if first_line.startswith("#!"):
        texts.append(first_line[2:])
    for line in lines:
        texts.extend(match.group("options") for match in SH_SET_PATTERN.finditer(line))
        for match in SH_SHOPT_OPTION_PATTERN.finditer(line):
            options.update(match.group("names").split())
    for text in texts:
        words = text.split()
        for index, word in enumerate(words):
            if not re.match(r"^-[a-zA-Z]+$", word):
                continue
            options.update(SH_SET_LETTERS[letter] for letter in word[1:] if letter in SH_SET_LETTERS)
            if word.endswith("o") and index + 1 < len(words):   # -o pipefail, -euo pipefail
                options.add(words[index + 1])
            if "x" in word[1:]:
                options.add("xtrace")
    return options


def shell_function_spans(lines):
    """name -> (first line index, last line index) of each function: name() {, function name {, a one-line
    name() { ...; }."""
    spans, index = {}, 0
    while index < len(lines):
        match = SH_FUNCTION_NAME_PATTERN.match(lines[index])
        if not match:
            index += 1
            continue
        name, indent = match.group("keyword_name") or match.group("name"), len(match.group("indent"))
        if "{" in lines[index] and re.search(r"\}\s*;?\s*$", lines[index][match.end():]):
            spans[name] = (index, index)
            index += 1
            continue
        end = index + 1
        while end < len(lines) and not (lines[end].strip() in ("}", "};")
                                        and len(lines[end]) - len(lines[end].lstrip()) <= indent):
            end += 1
        spans[name] = (index, min(end, len(lines) - 1))
        index = end + 1
    return spans


def function_of_line(spans, line_index):
    return next((name for name, (start, end) in spans.items() if start <= line_index <= end), None)


def literal_function_parameters(lines, spans):
    """name -> positions ("1", "2", ...) at which every call of the function in the file passes a non-empty
    literal: sweep node_modules; sweep .turbo → $1 of sweep is never empty. A function never called here
    gets nothing."""
    calls = {name: [] for name in spans}
    for line in lines:
        if SH_FUNCTION_NAME_PATTERN.match(line):
            continue   # the definition, not a call
        for segment in SH_COMMAND_SPLIT_PATTERN.split(line):
            words = shell_words(segment.strip())
            if not words or words[0] not in calls:
                continue
            calls[words[0]].append(words[1:])
    literal = {}
    for name, arguments_list in calls.items():
        if not arguments_list:
            continue
        literal[name] = {str(position + 1) for position in range(max(len(arguments) for arguments in arguments_list))
                         if all(position < len(arguments) and arguments[position]
                                and not re.search(r"[$`]", arguments[position]) for arguments in arguments_list)}
    return literal


def is_never_empty_word(word, never_empty):
    """A for-loop word that never gives an empty item: a literal (.config, *.txt) or a glob under a never-empty
    variable ($FOLDER_PATH/*)."""
    word = word.strip("'\"")
    if not word:
        return False
    if not re.search(r"[$`]", word):
        return True
    leading = re.match(r"^\$\{?(\w+)\}?/", word)
    return bool(leading and leading.group(1) in never_empty and not re.search(r"[$`]", word[leading.end():]))


def loop_literal_variables(lines, never_empty):
    """Variables of for loops over never-empty words: for item in .config .cache; for dir in $FOLDER_PATH/*."""
    names = set()
    for line in lines:
        for match in re.finditer(r"\bfor\s+(\w+)\s+in\s+(.*?)\s*(?:;|\bdo\b|$)", line):
            words = match.group(2).split()
            if words and all(is_never_empty_word(word, never_empty) for word in words):
                names.add(match.group(1))
    return names


def fixed_part_of(value, never_empty):
    """The value with the variables that may be empty removed and the never-empty ones kept as N, outer quotes
    removed: "${work}/kit-tree" → /kit-tree, ${CURRENT_DIR}/${NAME} with NAME a literal → /N."""
    def replacement(match):
        name = re.match(r"[$`({]*\{?(\w+)", match.group(0))
        guarded = re.match(r"\$\{\w+:[?\-][^}]+\}|\$\{\w+:\?\}", match.group(0))
        return "N" if guarded or (name and name.group(1) in never_empty) else ""
    return re.sub(r"\$\{[^}]*\}|\$\(.*\)|\$\w+|`[^`]*`", replacement, value.strip("'\"")).replace('"', "").replace("'", "")


def is_ci_script(file_path):
    """The script runs on a throwaway CI machine: it lies in ci/, gate/, .github/ (also through a symlink), or a CI
    configuration of the repository calls it by its path (run: bash backend/scripts/make_foss_repo.sh)."""
    normalized = file_path.replace("\\", "/")
    if normalized not in SH_CI_SCRIPT_CACHE:
        real_path = os.path.relpath(os.path.realpath(file_path)).replace("\\", "/") if os.path.exists(file_path) \
            else normalized
        found = any(SH_CI_PATH_PATTERN.search(path) for path in (normalized, real_path))
        if not found:
            code, output, _ = run_program(["git", "grep", "-l", "-F", normalized, "--"] + SH_CI_CONFIG_PATHS,
                                          SOURCED_SEARCH_SECONDS)
            found = code == 0 and bool(output.strip())
        SH_CI_SCRIPT_CACHE[normalized] = found
    return SH_CI_SCRIPT_CACHE[normalized]


def is_test_script(file_path):
    """tests/ or molecule/ folders, or a file named for a test or a smoke run (test-orders.sh, setup_test_env.sh)."""
    normalized = file_path.replace("\\", "/")
    return is_ansible_test_path(normalized) or bool(SH_TEST_FILE_NAME_PATTERN.search(normalized))


def is_printed_text(line, position):
    """The character at position is inside a quoted argument of echo/printf (or a log function): «echo "curl ...
    | sh"» shows a command, nothing runs. bash -c '...' and eval '...' run their text."""
    masked = mask_shell_quotes(line)
    if position >= len(masked) or masked[position] != "_":
        return False
    segment = re.split(r"\|\||&&|[;|&]|\bthen\b|\bdo\b|\belse\b", masked[:position])[-1]
    words = [word for word in segment.split() if not re.match(r"^\d?>&?\d?$|^>&2$", word)]
    return bool(words) and words[0].lstrip("(") in SH_PRINT_COMMANDS


# ---------- bash checks ----------

def check_bash_file(checker, source_text):
    lines = [strip_bash_comment(line) for line in source_text.splitlines()]
    options = shell_options_in_effect(source_text, lines)
    heredoc_bodies = shell_heredoc_bodies(lines)
    if checker.is_new_file and not SH_POSIX_SHEBANG_PATTERN.match(source_text) \
            and not is_sourced_snippet(checker.file_path, source_text):
        check_bash_strict_mode(checker, source_text, lines, options, heredoc_bodies)
    uses_mktemp = "mktemp" in source_text
    delete_context = recursive_delete_context(source_text, lines, options)
    curl_calls = read_curl_calls(source_text)
    # a script, or a text inside it, that cannot be read as commands is read line by line
    polling_lines = polling_loop_lines(lines) - polling_loop_lines(lines, watched_only=True) if curl_calls is None or curl_calls.unread else ()
    for line_index, line in enumerate(lines):
        line_number = line_index + 1
        if not line.strip() or not checker.is_changed(line_number):
            continue
        check_bash_download(checker, line_number, line, command_with_continuations(lines, line_index),
                            line_index in polling_lines,
                            lines[line_index + 1:line_index + 1 + max(SH_SIGNATURE_CHECK_LINES, SH_BODY_CHECK_LINES * 2)],
                            heredoc_bodies.get(line_index), curl_calls)
        if curl_calls is not None and line_number in curl_calls.endless:
            add_curl_without_limit(checker, line_number)
        check_bash_recursive_delete(checker, line_number, line, delete_context, line_index)
        check_bash_line_patterns(checker, line_number, line, uses_mktemp, lines)


def command_with_continuations(lines, line_index):
    """The line joined with the lines it continues to with a trailing backslash (curl -fsS "$url" \\ --max-time 5)."""
    parts = [lines[line_index]]
    while parts[-1].rstrip().endswith("\\") and line_index + len(parts) < len(lines):
        parts[-1] = parts[-1].rstrip()[:-1]
        parts.append(lines[line_index + len(parts)])
    return " ".join(parts)


def polling_loop_lines(lines, watched_only=False):
    """Indexes of lines inside a for/while/until loop whose body sleeps (for _ in $(seq 1 60); do curl ...; sleep 1):
    a request there without a time limit can hang and the attempt limit never runs out. A loop over files is not
    polling: a hang there stops the script as it stops a single request."""
    open_loops, spans = [], []
    for line_index, line in enumerate(lines):
        events = sorted([(match.start(), "do") for match in SH_LOOP_DO_PATTERN.finditer(line)]
                        + [(match.start(), "done") for match in SH_LOOP_DONE_PATTERN.finditer(line)])
        for _, event in events:
            if event == "do":
                start_index = line_index
                while start_index > 0 and line_index - start_index < 3 \
                        and not SH_LOOP_KEYWORD_PATTERN.search(lines[start_index]):   # while ! curl ...\n do
                    start_index -= 1
                open_loops.append(start_index if SH_LOOP_KEYWORD_PATTERN.search(lines[start_index]) else line_index)
            elif open_loops:
                spans.append((open_loops.pop(), line_index))
    polling = set()
    watching_functions = {name for name, (start, end) in shell_function_spans(lines).items()
                          if any(SH_PROCESS_CHECK_PATTERN.search(line) for line in lines[start:end + 1])} \
        if watched_only else set()
    for start_index, end_index in spans:
        body = lines[start_index:end_index + 1]
        if not any(re.search(r"(?:^|[;&|]|\bdo|\bthen|\belse)\s*sleep\b", line) for line in body):
            continue
        # the loop waits for a server the script started and checks that process each round (kill -0 "$pid",
        # is_running): it gives up when the process dies
        watched = any(SH_PROCESS_CHECK_PATTERN.search(line) or set(command_words(line)) & watching_functions
                      for line in body) if watched_only else False
        if watched or not watched_only:
            polling.update(range(start_index, end_index + 1))
    return polling


def never_empty_variables(lines, seeds=()):
    """Variables that never hold an empty path: literal_variables, seeds (mktemp folders), and those every
    assignment of which has a fixed part or a never-empty variable (data="$HOME/Library/App",
    tree="${work}/kit-tree", old="${dest}.old.$$"), takes $(dirname ...), or takes $(pwd) / $(cd <dir> && pwd) /
    a function printing an absolute path in a script with set -e (a failed cd stops the script)."""
    source_text = "\n".join(lines)
    has_errexit = bool(re.search(r"(?m)^\s*set\s+-[a-zA-Z]*e|^\s*set\s+-o\s+errexit|^#!.*\s-[a-zA-Z]*e", source_text))
    values = {}
    for line in lines:
        assignment = re.match(r"^\s*(?:export\s+|local\s+|readonly\s+)?([A-Za-z_]\w*)=(.*)$", line)
        if assignment:
            values.setdefault(assignment.group(1), []).append(assignment.group(2).strip())
    never_empty = set(literal_variables(source_text)) | {"HOME", "PWD"} | set(seeds)
    path_functions = absolute_path_functions(lines) if has_errexit else set()
    changed = True
    while changed:
        changed = False
        for name, found in values.items():
            if name not in never_empty and all(is_never_empty_value(value, never_empty, has_errexit)
                                               or is_absolute_path_call(value, path_functions) for value in found):
                never_empty.add(name)
                changed = True
    return never_empty - {"HOME", "PWD"}


def absolute_path_functions(lines):
    """Functions whose body is one command that prints an absolute path (absolute() { python3 -c 'print(
    os.path.abspath(sys.argv[1]))' "$1"; }, realpath, readlink -f): the output is never empty, and under set -e
    a failed call in x=$(absolute "$2") stops the script."""
    names, index = set(), 0
    while index < len(lines):
        start = re.match(r"^\s*(?:function\s+)?([A-Za-z_][\w\-]*)\s*(?:\(\s*\))?\s*\{\s*(.*)$", lines[index])
        if not start or not (lines[index].strip().startswith("function") or "(" in lines[index]):
            index += 1
            continue
        body, end_index = [start.group(2)], index
        while "}" not in body[-1] and end_index + 1 < len(lines) and end_index - index < 3:
            end_index += 1
            body.append(lines[end_index])
        text = " ".join(part.strip() for part in body).rstrip().rstrip("}").strip().rstrip(";").strip()
        unquoted = re.sub(r"'[^']*'", "''", text)   # python3 -c 'import os, sys; print(...)': one command
        if text and not re.search(r"[;|&]", unquoted) and SH_ABSOLUTE_PATH_COMMAND_PATTERN.search(text):
            names.add(start.group(1))
        index = end_index + 1
    return names


def is_absolute_path_call(value, path_functions):
    value = value.strip("'\"")
    call = re.match(r"^\$\(\s*([\w\-]+)\s+[^()]*\)$", value)
    return bool(call and call.group(1) in path_functions)


def is_never_empty_value(value, never_empty, has_errexit):
    value = value.strip("'\"")
    if has_errexit and re.match(r"^\$\((?:cd\s.*(?:&&|;)\s*)?pwd(?:\s+-P)?\)$", value):
        return True
    if re.match(r"^\$\(\s*dirname\s.*\)$", value):   # dirname prints . for a bare name: never empty
        return True
    return bool(re.search(r"[\w.\-]", fixed_part_of(value, never_empty)))


def literal_variables(source_text):
    """Variables every assignment of which in the file is a non-empty literal (DOWNLOAD_FOL=./download) or
    ${X:-<non-empty default>} (DIST_DIR=${DIST_DIR:-./dist}): such a variable is never empty."""
    values = {}
    for name, value in SH_ASSIGNMENT_PATTERN.findall(source_text):
        values.setdefault(name, []).append(value.strip("'\""))
    return {name for name, found in values.items()
            if all(value and ("$" not in value or SH_DEFAULTED_PATTERN.match(value)) for value in found)}


def is_sourced_snippet(file_path, source_text):
    """A file without a shebang that another file of the repository reads by name with source or . (env.sh from
    run.sh): set -euo pipefail there would leak into the parent shell, the standard is not for it. Not by the
    executable bit: a new script is often 644 too. A snippet read through a folder glob
    (init.d/*) is not found this way."""
    if source_text.startswith("#!"):
        return False
    name = os.path.basename(file_path).replace(".", "\\.")
    first_command = next((line for line in map(strip_bash_comment, source_text.splitlines()) if line.strip()), "")
    if re.match(r"local\s", first_command):
        return True   # local outside a function: the file is read inside a function of its caller
    code, output, _ = run_program(["git", "grep", "-l", "-E", r"(^|[;&|[:space:]])(source|\.)[[:space:]]+[^[:space:]]*"
                                   + name + r"([[:space:]\"';)]|$)"], SOURCED_SEARCH_SECONDS)
    if code != 0:
        return False
    own = os.path.normpath(file_path)
    return any(os.path.normpath(found) != own for found in output.splitlines() if found.strip())


def check_bash_download(checker, line_number, line, command="", in_polling_loop=False, next_lines=(),
                        heredoc_opener=None, curl_calls=None):
    """command: the line with its continuation lines; next_lines: the lines after it (a gpg --verify there);
    heredoc_opener: the line that opened the here-document this line is in (cat <<EOF: text, not a command);
    curl_calls: what read_curl_calls says about the script, None when it cannot read it."""
    command = command or line
    if heredoc_opener is not None and re.match(r"^\s*cat\b(?![^|]*>)", heredoc_opener):
        return   # cat <<EOF printing a usage text
    check_download_into_shell(checker, line_number, line)
    for pattern, description in SH_INSECURE_PATTERNS:
        if pattern.search(line) and not SH_LOOPBACK_TARGET_PATTERN.search(command) \
                and not is_test_script(checker.file_path):
            checker.add(BLOCKING, line_number, "SH_INSECURE_TLS", description,
                        sub_rule=sub_rule_of("SH_INSECURE_TLS", description))
            break
    http_match = SH_PLAIN_HTTP_PATTERN.search(line) if SH_DOWNLOAD_COMMAND_PATTERN.search(line) else None
    # wget http://nginx.org/x.tar.gz.asc; gpg --verify x.tar.gz.asc: the signature checks what HTTPS would
    if http_match and not any(SH_SIGNATURE_CHECK_PATTERN.search(next_line) for next_line in next_lines[:SH_SIGNATURE_CHECK_LINES]) \
            and not is_printed_text(line, http_match.start()):
        checker.add(BLOCKING, line_number, "SH_HTTP_DOWNLOAD", http_match.group(0)[:MAXIMUM_SHOWN_VALUE_LENGTH],
                    sub_rule="plain-http")
    curl_match = SH_CURL_COMMAND_PATTERN.search(line)
    # «    curl \» in an apt-get install list is a package name: a call has a URL, a variable or an option
    if curl_match and not re.search(r"://|\$|(?:^|\s)-", command[curl_match.end():]):
        curl_match = None
    if curl_match and not re.search(r"\bcurl\s+(?:--version|-V)\b", line):
        curl_start = curl_match.start() + curl_match.group(0).rfind("curl")   # command starts with the line
        check_curl_flags(checker, line_number, command, command[curl_start:], in_polling_loop, next_lines, curl_calls)


def check_download_into_shell(checker, line_number, line):
    """curl/wget output run by a shell: piped (curl ... | sh), or read as a file or a string (bash <(curl ...),
    sh -c "$(curl ...)", eval "$(wget -qO- ...)"). A command only printed (echo "curl ... | sh") runs nothing."""
    for pattern, form in ((SH_CURL_PIPE_PATTERN, "pipe"), (SH_SHELL_FROM_DOWNLOAD_PATTERN, "substitution")):
        match = pattern.search(line)
        if match and not is_printed_text(line, match.start() + match.group(0).find(
                "curl" if "curl" in match.group(0) else "wget")):
            checker.add(BLOCKING, line_number, "SH_CURL_PIPE_SHELL", sub_rule=sub_rule_of("SH_CURL_PIPE_SHELL", form))
            return


def curl_options(curl_text):
    """The curl command up to its end (shell_command_end): the -f of «| cut -d '"' -f 4» is not curl's."""
    return curl_text[:shell_command_end(curl_text)]


def curl_short_flags(masked_options):
    """Letters of the short curl options: -fsSL gives f s S L; -XPOST gives X (POST is its value); -sSo f gives s S o."""
    letters = set()
    for word in re.findall(r"(?:^|\s)-([a-zA-Z]+)", masked_options):
        for letter in word:
            letters.add(letter)
            if letter in SH_CURL_VALUE_LETTERS:
                break
    return letters


def is_curl_status_checked(options, rest, prefix, next_lines):
    """The script learns that the request failed without --fail: -w '%{http_code}', the status line of -i/-D read
    (| head -n1 | awk), the body read by a program that sees the error (| python3 -c), or tested (| grep -q
    pattern), or a field kept by a filter (| grep tag_name) and then tested with [ -z ]. Not $?: without --fail it
    is 0 for an HTTP error."""
    masked = mask_shell_quotes(options)
    flags = curl_short_flags(masked)
    if SH_CURL_FAIL_PATTERN.search(masked) or "f" in flags or SH_CURL_STATUS_FORMAT_PATTERN.search(options) \
            or SH_BODY_PARSER_PATTERN.search(rest) or re.match(r"\s*\|\s*grep\s+(?:-\w*\s+)*-\w*q", rest):
        return True
    following = "\n".join(next_lines[:LINES_TO_FIND_EXIT_CODE_CHECK])
    if (SH_CURL_HEADERS_PATTERN.search(masked) or "i" in flags or "D" in flags) \
            and SH_STATUS_LINE_READ_PATTERN.search(rest + "\n" + following):
        return True
    assigned = re.search(r"(\w+)=[\"']?\$\(\s*$|(\w+)=[\"']?`\s*$", prefix)
    if is_curl_body_validated(options, assigned and (assigned.group(1) or assigned.group(2)), rest, next_lines):
        return True
    if assigned and SH_FIELD_FILTER_PATTERN.match(rest.lstrip()):
        return bool(re.search(SH_EMPTY_CHECK_TEMPLATE.format(re.escape(assigned.group(1) or assigned.group(2))),
                              following))
    return False


def is_curl_body_validated(options, variable, rest, next_lines):
    """The saved body (the file of -o/--output/>, or the variable of $(curl ...)) is checked in the next lines by
    a test that an error page fails, and the script stops on it: jq -e, python -m json.tool, json.load, cmp, diff,
    sha256sum -c, or a grep -q for the content it needs (! grep -q X-Subject-Token file; grep -q "$PROJECT" file ||
    exit 1). A grep -q for a word of an error (grep -q error file) does not count: an error page without that word
    passes."""
    targets = []
    output = re.search(r"(?:\s-o\s*|\s--output[=\s]|(?<![0-9&])>\s*)[\"']?([^\s\"'|;&]+)", " " + options + " " + rest)
    if output and output.group(1) != "/dev/null":
        targets.append(re.escape(output.group(1)))
    headers = re.search(r"\s2>\s*[\"']?([^\s\"'|;&]+)", " " + options + " " + rest)   # curl -v ... 2>headers.txt: the headers
    if headers and re.search(r"(?:^|\s)-\w*v|--verbose", mask_shell_quotes(options)) and headers.group(1) != "/dev/null":
        targets.append(re.escape(headers.group(1)))
    if variable:
        targets.append(r"\$\{?" + re.escape(variable) + r"\b")
    if not targets:
        return False
    following = [text for text in next_lines if text.strip()][:SH_BODY_CHECK_LINES]
    for index, text in enumerate(following):
        if not any(re.search(target, text) for target in targets):
            continue
        stops = re.search(r"\|\|\s*\{?\s*(?:echo\b.*;\s*)?(?:exit|return)\b|^\s*(?:if|elif)\b", text) or any(
            re.match(r"^\s*(?:exit|return)\s+[1-9]", later) for later in following[index + 1:index + 4])
        if stops and (SH_BODY_VALIDATION_PATTERN.search(text) or re.search(
                r"(?:!\s*|\|\|.*\b(?:exit|return)\b.*$)", text) and re.search(r"\bgrep\s+(?:-\w+\s+)*-\w*q", text)
                and not re.search(r"\bgrep\s+(?:-\w+\s+)*-\w*q\w*\s+[\"']?(?:error|fail|40\d|50\d)", text, re.I)):
            return True
    return False


def add_curl_without_limit(checker, line_number):
    checker.add(CHECK, line_number, "SH_CURL_FLAGS", "--max-time (a hung request never lets the retry loop give up)",
                sub_rule="no-max-time")


def check_curl_flags(checker, line_number, command, curl_text, in_polling_loop, next_lines=(), curl_calls=None):
    """no-fail: the body is used (saved with -o/-O/>, piped, taken by $(...)) and nothing checks the HTTP status
    (is_curl_status_checked); a body only printed is read by the person. no-max-time: only in a polling loop (a
    single request hangs where the person running the script sees it; a hung attempt of a loop of 60 never lets the
    loop give up), or with --retry; --max-time or -m 10 end it (--retry-max-time does not end a hung attempt).
    curl_calls answers no-max-time for the whole script and knows a --fail that stands in a variable or an array."""
    options = curl_options(curl_text)
    masked = mask_shell_quotes(options)
    rest = curl_text[len(options):]
    prefix = command[:len(command) - len(curl_text)]
    flags = curl_short_flags(masked)
    body_used = bool(re.search(r"\s(?:--output|--remote-name(?:-all)?)\b|>\s*(?!&)\S", masked)) or bool(flags & set("oO")) \
        or rest.lstrip().startswith("|") or "$(" in prefix or "`" in prefix
    has_fail = curl_calls is not None and line_number in curl_calls.failing
    if body_used and not has_fail and not is_curl_status_checked(options, rest, prefix, list(next_lines)):
        checker.add(CHECK, line_number, "SH_CURL_FLAGS", "--fail (an HTTP error looks like success)", sub_rule="no-fail")
    if (curl_calls is None or line_number in curl_calls.unread) and not SH_CURL_TIME_PATTERN.search(masked) and "m" not in flags \
            and (in_polling_loop or "--retry" in masked):
        add_curl_without_limit(checker, line_number)


def check_bash_line_patterns(checker, line_number, line, uses_mktemp, lines=()):
    for pattern, description in SH_WORLD_WRITABLE_PATTERNS:
        match = pattern.search(line)
        if match and not is_printed_text(line, match.start()) and not is_test_script(checker.file_path):
            checker.add(BLOCKING, line_number, "SH_WORLD_WRITABLE", "{} {}".format(description, match.group("mode")),
                        sub_rule=sub_rule_of("SH_WORLD_WRITABLE", description))
            break
    check_secret_literal(checker, line_number, line, lines)
    check_fixed_temporary_path(checker, line_number, line, uses_mktemp, lines)


def is_sample_secret_value(checker, value, line_number, lines):
    """A value that is not a secret: a path, URL, sentence, command or code (SH_NOT_SECRET_VALUE_PATTERN), a sample
    word (smoke-test, filled-later-placeholder), a well-known default (postgres, foo), a typed sequence
    (sk-ab-1234567890, 000...001), a value next to localhost (the local development database), or any value in a
    test script."""
    lower = value.lower()
    return bool(SH_NOT_SECRET_VALUE_PATTERN.search(value) or SH_SAMPLE_SECRET_PATTERN.search(value)
                or SH_PLACEHOLDER_SECRET_PATTERN.match(value) or lower in SH_DEFAULT_CREDENTIALS
                or len(set(value)) <= 3 or any(part in lower for part in SH_SEQUENCE_PARTS)
                or any(SH_LOCAL_SERVICE_PATTERN.search(nearby)
                       for nearby in lines[max(0, line_number - 1 - SH_LOCAL_SERVICE_LINES):line_number + SH_LOCAL_SERVICE_LINES])
                or is_test_script(checker.file_path))


def full_shell_value(line, start, quote):
    """The whole value that starts at start: up to the closing quote, or up to a space for an unquoted one
    (OPENSEARCH_PASSWORD="Aa1!$(openssl rand -hex 12)" is computed, SECRETS_COMMAND="openssl rand" is a command)."""
    if quote:
        end = line.find(quote, start)
        return line[start:end if end >= 0 else len(line)]
    return re.match(r"\S*", line[start:]).group(0)


def check_secret_literal(checker, line_number, line, lines):
    for pattern, form in ((SH_SECRET_PATTERN, "variable"), (SH_SECRET_OPTION_PATTERN, "option")):
        for match in pattern.finditer(line):
            name = match.group("name") or ("sshpass -p" if match.group("sshpass") else "mysql -p")
            value = full_shell_value(line, match.start("value"), match.group("quote"))
            if NOT_SECRET_NAME_PATTERN.search(name) or SH_NOT_SECRET_NAME_PATTERN.search(name) \
                    or re.search(r"[$`]", value) or is_printed_text(line, match.start("value")) \
                    or is_sample_secret_value(checker, value, line_number, lines):
                continue
            checker.add(BLOCKING, line_number, "SH_SECRET_LITERAL", name, sub_rule=sub_rule_of("SH_SECRET_LITERAL", form))
            return


def is_marker_file(lines, path, line):
    """The fixed path is only a mark that a step ran: every use of it (or of the variable set to it) is touch, a test
    -f/-e, rm -f or the assignment (depschecked=/tmp/x.checked; [ -f "$depschecked" ] || ...; touch "$depschecked")."""
    assigned = re.match(r"^\s*(?:export\s+|local\s+|readonly\s+)?(\w+)=[\"']?" + re.escape(path) + r"[\"']?\s*$", line)
    references = [re.escape(path)] + ([r"\$\{?" + assigned.group(1) + r"\b\}?"] if assigned else [])
    touched = False
    for text in lines:
        for reference in references:
            for match in re.finditer(reference, text):
                before = text[:match.start()]
                if re.search(r"\btouch\s+(?:-\S+\s+)*[\"']?$", before):
                    touched = True
                elif not (re.search(r"(?:\s-[fes]|\brm\s+-f)\s+[\"']?$", before)
                          or re.match(r"^\s*(?:export\s+|local\s+|readonly\s+)?\w+=[\"']?$", before)):
                    return False
    return touched


def check_fixed_temporary_path(checker, line_number, line, uses_mktemp, lines):
    """A fixed /tmp name the script writes. Not a finding: tests/ and test scripts, a tmpfs mounted on /tmp by the
    script, a path given to ansible for the remote hosts, a marker file (touch and test only), a cache shared on
    purpose (NODE_COMPILE_CACHE=/tmp/x), a path only read here (store_artifacts /tmp/report.txt: a file another
    program writes, its name is fixed). A file (not a folder) where /tmp has no other user: a container (docker/,
    an entrypoint, .devcontainer/), a CI machine (ci/, gate/, a script a CI configuration calls). A fixed folder there
    is still a finding: a second run (a restarted container) finds the old one (cp -r nests the copy inside it)."""
    tmp_match = SH_FIXED_TMP_PATTERN.search(line)
    if not tmp_match or uses_mktemp:
        return
    path = tmp_match.group(0)
    file_path = checker.file_path.replace("\\", "/")
    if is_test_script(file_path) or SH_ANSIBLE_COMMAND_PATTERN.search(line) or SH_CACHE_VARIABLE_PATTERN.match(line) \
            or not re.search(SH_TMP_WRITE_TEMPLATE.format(path=re.escape(path)), line) \
            or any(SH_PRIVATE_TMP_PATTERN.search(text) for text in lines) or is_marker_file(lines, path, line):
        return
    private_tmp = SH_ENTRYPOINT_PATH_PATTERN.search(file_path) or SH_CONTAINER_PATH_PATTERN.search(file_path) \
        or is_ci_script(checker.file_path)
    if is_fixed_folder(lines, path, line):
        if not private_tmp or is_copied_into(lines, path, line):
            checker.add(CHECK, line_number, "SH_FIXED_TMP", path, sub_rule="fixed-folder")
    elif not private_tmp:
        checker.add(CHECK, line_number, "SH_FIXED_TMP", path, sub_rule="fixed-file",
                    fix_hint="use tmp_file=$(mktemp) and trap 'rm -f -- \"$tmp_file\"' EXIT")


def is_fixed_folder(lines, path, line):
    """The fixed path is a folder: made or filled on this line (mkdir, cd, DESTDIR=, -d, a path inside it), or the
    variable this line sets to it is used so (WORK_DIR=/tmp/x; cp -r "$src" "${WORK_DIR}"; cd "${WORK_DIR}")."""
    if re.search(SH_FOLDER_WRITE_TEMPLATE.format(path=re.escape(path)), line):
        return True
    assigned = re.match(r"^\s*(?:export\s+|local\s+|readonly\s+)?(\w+)=[\"']?" + re.escape(path) + r"[\"']?\s*$", line)
    if not assigned:
        return False
    reference = r"\$\{?" + assigned.group(1) + r"\b\}?"
    return any(re.search(SH_FOLDER_WRITE_TEMPLATE.format(path=reference), text) for text in lines) \
        or is_copied_into(lines, path, line)


def is_copied_into(lines, path, line):
    """cp -r copies a folder into the fixed path (or the variable this line sets to it): on a second run the folder
    is there and the copy lands inside it (cp -r src /tmp/x makes /tmp/x/src)."""
    assigned = re.match(r"^\s*(?:export\s+|local\s+|readonly\s+)?(\w+)=[\"']?" + re.escape(path) + r"[\"']?\s*$", line)
    references = [re.escape(path)] + ([r"\$\{?" + assigned.group(1) + r"\b\}?"] if assigned else [])
    return any(re.search(r"\bcp\s+(?:-\S+\s+)*-\w*[rRa]\w*\b[^;&|]*\s[\"']?" + reference + r"[\"']?\s*(?:$|[;&|])", text)
               for text in lines for reference in references)


def check_bash_strict_mode(checker, source_text, lines=None, options=None, heredoc_bodies=None):
    """no-errexit: a failed step does not stop the script. Only set -e is asked for: a script with set -e and
    without -u or pipefail is not reported (they change little there, and pipefail is not POSIX). Not a finding:
    set -o pipefail without -e, or set +e (the script chose to go on after a failed step: a runner of several suites,
    a log collector), a husky hook (husky runs it with sh -e), one command with environment variables, a library of
    functions, a service init script (status greps for a pid that is not there) or an initscripts helper (sources
    /etc/init.d/functions), a test mock, a list of up to 3 independent commands, a script without a command whose
    failure goes unnoticed (unchecked_state_changes), a cleanup script whose unchecked steps only delete, a script
    that keeps failures in a flag and exits non-zero on it, and a script that handles errors itself (exit 1, ||
    exit, or exit $status of a saved $?) with fewer than SH_UNCHECKED_STEPS_MINIMUM unchecked steps."""
    if lines is None:   # check_bash_strict_mode(checker, lines)
        lines, source_text = list(source_text), "\n".join(source_text)
    options = shell_options_in_effect(source_text, lines) if options is None else options
    heredoc_bodies = shell_heredoc_bodies(lines) if heredoc_bodies is None else heredoc_bodies
    if "errexit" in options or "pipefail" in options or SH_ERREXIT_OFF_PATTERN.search("\n".join(lines)) \
            or SH_HUSKY_HOOK_PATH_PATTERN.search(checker.file_path.replace("\\", "/")):
        return
    logical = shell_logical_lines(lines, heredoc_bodies)
    if is_single_command_wrapper(lines) or is_function_library(lines) or SH_SERVICE_SCRIPT_PATTERN.search(source_text) \
            or SH_INITSCRIPT_LIBRARY_PATTERN.search(source_text) \
            or (is_test_script(checker.file_path) and SH_MOCK_COMMENT_PATTERN.search(source_text[:SH_HEADER_LENGTH])) \
            or is_short_command_list(logical):
        return
    unchecked = [line for line in unchecked_state_changes(lines, logical)
                 if line not in steps_checked_by_output_test(logical)]
    if not unchecked or collects_failures_in_flag(logical) or all(SH_DELETE_ONLY_PATTERN.search(line) for line in unchecked) or (
            (len(SH_ERROR_EXIT_PATTERN.findall("\n".join(lines))) >= SH_OWN_ERROR_EXITS_MINIMUM
             or exits_with_saved_status(logical) or exits_on_saved_status(logical))
            and len(unchecked) < SH_UNCHECKED_STEPS_MINIMUM):
        return
    missing_options = ["-e"] + (["-u"] if "nounset" not in options else []) \
        + (["-o pipefail"] if "pipefail" not in options else [])
    # CHECK: a missing option is a standard, not a defect on a line; the reviewer judges the script
    checker.add(CHECK, 1, "SH_NO_STRICT", " ".join(missing_options), sub_rule="no-errexit")


def is_short_command_list(logical):
    """Up to SH_SHORT_SCRIPT_COMMANDS commands that do not hand anything to each other (no cd, no $(...), no
    assignment, no pipe; cd dir && cmd is one checked step): docker exec ... makemigrations; docker exec ...
    migrate. Each failure shows in the terminal and the next command does not depend on it."""
    commands = [text for _, text in logical if not set(command_words(text)) <= {"echo", "printf"}]
    return len(commands) <= SH_SHORT_SCRIPT_COMMANDS and not any(
        re.search(r"\$\(|`|(?:^|[;&|]\s*)(?:cd|pushd)\s|^\s*\w+=|(?<!\|)\|(?!\|)",
                  re.sub(r"^\s*(?:cd|pushd)\s+[^;&|]+&&", "", mask_shell_quotes(text)))
        or SH_FUNCTION_START_PATTERN.match(text) or re.match(r"^(?:if|for|while|until|case)\b", text)
        for text in commands)


def is_function_library(lines):
    """A file of function definitions (and assignments) only, meant to be sourced (tests/lib/notes.sh): set -e there
    would change the shell of the caller."""
    in_function_indent, has_function = None, False
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#!"):
            continue
        if in_function_indent is not None:
            if stripped == "}" and len(line) - len(line.lstrip()) <= in_function_indent:
                in_function_indent = None
            continue
        function_match = SH_FUNCTION_START_PATTERN.match(line)
        if function_match:
            in_function_indent, has_function = len(function_match.group("indent")), True
            continue
        if re.match(r"^(?:export\s+|readonly\s+|declare\s+(?:-\w+\s+)*)?[A-Za-z_]\w*=", stripped) \
                or re.match(r"^(?:source|\.)\s", stripped) or stripped in ("{", "}"):
            continue
        return False
    return has_function


def command_words(line):
    """First words of the simple commands of a line. Skipped: assignments before a command (also a[i]=x and an
    array a=(x y)), redirections before it (>&2 echo), keywords, sudo, case patterns (-h|--help)), and the inside of a
    process substitution (done < <(find ...): it only gives input)."""
    words = []
    text = re.sub(r"'[^']*'", "''", line)   # sed 's/a;b//': one command
    text = re.sub(r"\$\(<[^()]*\)", "x", text)   # $(<file): bash reads the file, no command
    # "text $(cmd) text": the string is one word, the commands inside it run: "" ; cmd
    text = re.sub(r'"((?:[^"\\]|\\.)*\$\((?:[^"\\]|\\.)*)"',
                  lambda match: '""' + "".join(" ; " + inner for inner in command_substitutions(match.group(1))), text)
    text = re.sub(r'"(?:[^"$`\\]|\\.|\$(?!\())*"', '""', text)   # "a (b) & c" without $(...) inside
    text = re.sub(r"<\((?:[^()]|\([^()]*\))*\)", "", text)
    text = re.sub(r"\b([A-Za-z_]\w*(?:\[.*?\])?)=\([^()]*\)", r"\1=", text)
    text = re.sub(r"\$\(\((?:[^()]|\([^()]*\))*\)\)", "0", text)   # $(( arithmetic ))
    text = re.sub(r"\d*>&\d*-?|&>>?", ">", text)   # 1>&2, &>/dev/null: a redirection, not a background &
    text = re.sub(r"^\s*\(?[^()\s;]+(?:\|[^()\s;]+)*\)\s", " ", text)   # -h|--help) Usage: a case pattern
    for segment in SH_COMMAND_SPLIT_PATTERN.split(text):
        tokens = segment.split()
        if tokens and tokens[0] in ("for", "select", "case"):
            continue   # for name in ...: the name is not a command
        while tokens and (re.match(r"^[A-Za-z_]\w*(?:\[.*\])?\+?=", tokens[0]) or tokens[0] in SH_KEYWORDS
                          or tokens[0] == "sudo" or re.match(r"^\d*[<>]{1,2}&?\S*$", tokens[0])
                          or re.match(r"^[^()]*\)$", tokens[0])):
            tokens = tokens[1:]
        if tokens:
            words.append(tokens[0].strip("\"'").rstrip(")\"'"))
    return words


def command_substitutions(text):
    """The commands inside the $(...) of a text (nested ones stay inside their outer command)."""
    found, index = [], text.find("$(")
    while index >= 0:
        depth, end = 0, index + 1
        while end < len(text):
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            if depth == 0:
                break
            end += 1
        found.append(text[index + 2:end])
        index = text.find("$(", end)
    return found


def changes_state(line, own_functions=()):
    """The line runs a command that changes something: not only reading and printing (grep, sed, echo), not mkdir -p
    (its failure shows at the next write), not a function of this file (its body is checked line by line), and no
    redirect into a file other than /dev/null or a stream."""
    line = SH_CASE_BRANCH_PATTERN.sub(r"\1", line)   # debian | ubuntu) apt-get install -y git ;;
    line = re.sub(r"'[^']*'", "''", line)
    # DIR=$(cd "$(dirname "$0")" && pwd), SHA=$(git rev-parse HEAD): a cd in a subshell and a git read change nothing
    line = SH_GIT_READ_PATTERN.sub("true", re.sub(r"(\$\(\s*)(?:cd|pushd)\b", r"\1true", line))
    # cd .., cd /tmp and cd "$HOME" never fail; docker buildx create fails when the builder is there from the last run,
    # and the build after it fails by itself when there is no builder: -e there only stops a second run
    if re.match(r"^\s*(?:cd(?:\s+(?:\.\.|/|/tmp/?|-|~|[\"']?\$\{?HOME\}?[\"']?))?|docker\s+buildx\s+create\b[^;&|]*)\s*$", line):
        return False
    if re.search(r"(?<![0-9&<])>>?\s*(?!/dev/null|&)[^\s>&]", mask_shell_quotes(line)) \
            or re.search(r"\bsed\b[^|;]*\s-i|\bfind\b.*\s-(?:delete|exec)\b", line):
        return True
    return any(word not in SH_READ_ONLY_COMMANDS and word not in SH_KEYWORDS
               and not (word == "mkdir" and re.search(r"\bmkdir\s+-p\b", line)) and word not in own_functions
               and not re.match(r"^\W*$", word) for word in command_words(line))


def unchecked_state_changes(lines, logical=None):
    """Commands that change something, are followed by another command, and whose failure is not handled: not
    chained with && or ||, not the condition of if/while/until, not followed by a read of $? (rc=$?, if [ $? -ne 0 ]),
    not the last command of a branch or of the script (its exit status is the script's), not run in the background
    (cmd &: -e never sees its status). Here-document bodies are text, not commands; the lines of a quoted text or an
    array written over several lines are one command. Without one, -e changes nothing: an analysis script of grep and
    echo, a chain of &&, an entrypoint whose one real command comes last."""
    logical_lines = joined_open_lines([text for _, text in (shell_logical_lines(lines) if logical is None else logical)])
    own_functions = set(shell_function_spans(lines)) | {match.group(1) for match in (
        re.match(r"^\s*(?:function\s+)?([\w:.\-]+)\s*\(\s*\)\s*\{?\s*$", line) for line in lines) if match}
    own_folder_variables = script_folder_variables(logical_lines)
    found = []
    ends_with_exec = bool(logical_lines) and logical_lines[-1].startswith("exec ")
    for index, line in enumerate(logical_lines[:-1]):
        next_line = logical_lines[index + 1]
        next_word = next_line.split()[0]
        # an entrypoint that ends with exec of the service: touch/chown of its log files, cd to its folder, the user
        # it runs as before it fail at the service start, where the container log shows them
        if ends_with_exec and (set(command_words(line)) <= SH_ENTRYPOINT_SETUP_COMMANDS
                               or re.match(r"^\s*cat\s+<<-?\s*['\"]?\w+['\"]?\s*>>?\s*\S+\s*$", line)):
            continue   # cat <<EOF > /etc/passwd: a config file written for the service exec starts
        # the last command of an if/case branch hands its status on, except before the exec that ends an
        # entrypoint: a failed migrate in a branch, and the service still starts
        if re.match(r"^(?:if|elif|while|until)\b", line) or re.search(r"(?:&&|\|\|)\s*$|\|\|", line) \
                or (next_word in SH_BLOCK_END_WORDS and not (ends_with_exec and next_word in ("fi", "else", "elif", ";;", "esac"))) \
                or line.startswith("exec ") \
                or SH_EXIT_STATUS_READ_PATTERN.search(next_line) or SH_EXIT_STATUS_READ_PATTERN.search(line) \
                or re.search(r"(?<![&|])&\s*$", mask_shell_quotes(line)) or is_script_folder_cd(line, own_folder_variables):
            continue
        if SH_FUNCTION_START_PATTERN.match(line) or SH_FUNCTION_NAME_PATTERN.match(line) or line in ("{", "}") \
                or re.match(r"^\s*\(?[^()\s;]+(?:\|[^()\s;]+)*\)\s*$", line) or re.match(r"^[^()]+\)\s*$", line) \
                or (re.match(r"^\s*\w+=\(", line) and "$(" not in line and "`" not in line):
            continue   # a case pattern (-h|--help)), an array of words (B64ENC=( echo 'missing' \>\&2 ))
        if changes_state(line, own_functions | SH_STRICT_QUERY_COMMANDS) \
                and not is_only_printed_value(line, logical_lines[index + 1:]) \
                and not is_output_compared_next(line, next_line):
            found.append(line)
    return found


def is_output_compared_next(line, next_line):
    """eval "$CMD > $TEMP_FILE"; if diff -u "$SCHEMA_FILE" "$TEMP_FILE"; then ... else exit 1: a failed step leaves
    the file different and the check after it fails."""
    output = re.search(r"(?<![0-9&<])>\s*[\"']?([^\s\"'|;&>]+)", line)
    return bool(output) and bool(re.match(r"^\s*(?:if|elif)\s+(?:!\s*)?(?:diff|cmp)\b", next_line)) \
        and output.group(1) in next_line


def is_only_printed_value(line, later_lines):
    """ip=$(tailscale ip) and $ip only in echo/printf after it: a failure leaves an empty word in a message."""
    match = re.match(r"^\s*(?:export\s+|local\s+)?(\w+)=[\"']?\$\(", line)
    if not match:
        return False
    reference = re.compile(r"\$\{?" + match.group(1) + r"\b")
    uses = [text for text in later_lines if reference.search(text)]
    return all(set(command_words(text)) <= {"echo", "printf"} for text in uses)


def has_unchecked_state_change(lines, logical=None, minimum=1):
    return len(unchecked_state_changes(lines, logical)) >= minimum


def joined_open_lines(logical_lines):
    """Logical lines with a quote, a $(...) or an array =( left open joined with the lines up to where it closes:
    echo "a<newline>b", args=(<newline>--bind x<newline>) are one command, not a command per line."""
    joined, current = [], ""
    for text in logical_lines:
        current = current + "\n" + text if current else text
        if not has_open_quote_or_group(current):
            joined.append(current)
            current = ""
    if current:
        joined.append(current)
    return joined


def has_open_quote_or_group(text):
    quote, escaped, depth, previous = None, False, 0, ""
    for character in text:
        if escaped:
            escaped = False
        elif character == "\\" and quote != "'":
            escaped = True
        elif quote:
            quote = None if character == quote else quote
        elif character in ("'", '"'):
            quote = character
        elif character == "#" and previous in ("", " ", "\t", "\n"):
            break   # a comment to the line end (the lines are without comments; a # inside a word stays)
        elif character == "(" and previous in ("$", "=", "<", ">"):
            depth += 1
        elif character == ")" and depth:
            depth -= 1
        previous = character
    return bool(quote) or depth > 0


def script_folder_variables(logical_lines):
    """Variables set to the folder of the script or of the repository (DIR=$(dirname "$0"),
    ROOT=$(git rev-parse --show-toplevel)): a cd there does not fail."""
    names = set()
    for text in logical_lines:
        match = re.match(r"^\s*(?:export\s+|local\s+|readonly\s+)?(\w+)=(.*)$", text)
        if match and SH_SCRIPT_FOLDER_PATTERN.search(match.group(2)):
            names.add(match.group(1))
    return names


def is_script_folder_cd(line, own_folder_variables):
    """cd "$(dirname "$0")/../docs", cd "$SCRIPT_DIR": the folder of the script is there when it runs."""
    match = re.match(r"^\s*(?:cd|pushd)\s+[\"']?(.*?)\s*$", line)
    if not match or re.search(r"[;&|]", mask_shell_quotes(match.group(1))):
        return False
    target = match.group(1)
    variable = re.match(r"\$\{?(\w+)", target)
    return bool(SH_SCRIPT_FOLDER_PATTERN.match(target) or (variable and variable.group(1) in own_folder_variables))


def collects_failures_in_flag(logical):
    """failed="true" in a branch and, at the end, if [[ "$failed" == "true" ]]; then exit 1: the script runs every
    step, keeps that one failed and exits non-zero (a test runner, a pre-commit of several checks); -e would stop
    at the first failure and hide the others."""
    texts = [text for _, text in logical]
    names = {match.group(1) for match in (re.match(r"^\s*(\w*(?:fail|err)\w*)=[\"']?(?:1|true|yes)[\"']?\s*;?\s*$", text, re.I)
                                          for text in texts) if match}
    # ret+=$?, ((ret += $?)), ret=$((ret + $?)) after each step: the sum of the statuses is the flag
    names |= {match.group(1) or match.group(2) for match in (
        re.match(r"^\s*(?:\(\(\s*)?(\w+)\s*\+=\s*\$\?|^\s*(\w+)=\$\(\(\s*\$?\{?(\w+)\}?\s*\+\s*\$\?", text)
        for text in texts) if match and (match.group(1) or match.group(2) == match.group(3))}
    for index, text in enumerate(texts):
        tested = re.match(r"^\s*(?:if|elif)\s+.*\$\{?(\w+)\b|^\s*\[\[?\s.*\$\{?(\w+)\b.*\]\]?\s*&&\s*exit\s+[1-9]", text)
        name = tested and (tested.group(1) or tested.group(2))
        if name in names and (tested.group(2) or any(re.match(r"^\s*exit\s+(?:[1-9]|[\"']?\$)", later)
                                                     for later in texts[index + 1:index + 8])):
            return True
    return False


def exits_on_saved_status(logical):
    """rc=$? (or a test of $?) and, within SH_STATUS_TEST_LINES lines, exit 1: the script checks the status of the
    step that matters itself (sudo make in a build function) and stops on it."""
    texts = [text for _, text in logical]
    for index, text in enumerate(texts):
        saved = re.match(r"^\s*(?:local\s+)?(\w+)=[\"']?\$\?", text)
        tested = (saved and any(re.search(r"\$\{?" + saved.group(1) + r"\b", later)
                                for later in texts[index + 1:index + 1 + SH_STATUS_TEST_LINES])) \
            or re.match(r"^\s*(?:if|elif)\s.*\$\?", text)
        if tested and any(re.match(r"^\s*exit\s+[1-9]", later) for later in texts[index + 1:index + 1 + SH_STATUS_TEST_LINES]):
            return True
    return False


def steps_checked_by_output_test(logical):
    """aclocal; automake; autoreconf; if [ ! -f configure ]; then ... exit 1: the steps right before a test that the
    file they make is there, with exit 1 when it is not, fail closed (the failed step leaves no file)."""
    texts = [text for _, text in logical]
    checked = set()
    for index, text in enumerate(texts):
        if not re.match(r"^\s*(?:if\s+(?:\[\[?\s+!\s+|!\s+(?:\[\[?\s+|test\s+))-[efsd]\s|\[\[?\s+-[efsd]\s[^|]*\|\|\s*\{?\s*exit\s+[1-9])",
                        text):
            continue
        if not re.search(r"\|\|\s*\{?\s*exit\s+[1-9]", text) and not any(
                re.match(r"^\s*exit\s+[1-9]", later) for later in texts[index + 1:index + 1 + SH_STATUS_TEST_LINES]):
            continue
        before = index - 1
        while before >= 0 and not re.match(r"^(?:if|elif|else|then|fi|for|while|until|do|done|case|esac)\b|[{}]\s*$",
                                           texts[before]):
            checked.add(texts[before])
            before -= 1
    return checked


def exits_with_saved_status(logical):
    """status=$? ... exit $status at the end: the script hands on the status it chose (pytest, then pytest
    --last-failed; exit 5 'no tests' read as success)."""
    texts = [text for _, text in logical]
    if not texts:
        return False
    match = re.match(r"^\s*exit\s+[\"']?\$\{?(\w+)", texts[-1]) or (
        len(texts) > 1 and texts[-1] == "fi" and re.match(r"^\s*exit\s+[\"']?\$\{?(\w+)", texts[-2]))
    return bool(match) and any(re.match(r"^\s*(?:local\s+)?" + match.group(1) + r"=[\"']?\$\?", text) for text in texts)


def is_single_command_wrapper(lines):
    """IMPORTED_ORDERS=50000 \\ LOCUST_USERS=3 \\ locust --headless ...: the script is one command run with
    environment variables, over continuation lines, with no variable and no pipe: its exit status is the script's,
    so -e, -u and pipefail change nothing."""
    command_lines = []
    for line in lines:
        stripped = line.strip()
        if not command_lines and (not stripped or stripped.startswith("#")):
            continue
        if command_lines and not command_lines[-1].endswith("\\"):
            if stripped and not stripped.startswith("#"):
                return False   # a second command
            continue
        command_lines.append(stripped)
    text = " ".join(command_lines)
    return len(command_lines) > 1 and bool(re.match(r"[A-Z_][A-Z0-9_]*=", text)) and not re.search(r"[$|;&`]", text)


def recursive_delete_context(source_text, lines, options):
    """What check_bash_recursive_delete needs once per file: never-empty variables (also mktemp folders and loops
    over literal words), set -u, functions and their literal parameters, the lines."""
    temporary_folders = set(SH_MKTEMP_ASSIGNMENT_PATTERN.findall(source_text))
    never_empty = never_empty_variables(lines, temporary_folders)
    never_empty |= loop_literal_variables(lines, never_empty)
    spans = shell_function_spans(lines)
    return {"never_empty": never_empty, "nounset": "nounset" in options, "lines": lines, "spans": spans,
            "parameters": literal_function_parameters(lines, spans), "has_errexit": "errexit" in options}


def function_never_empty(context, function_name):
    """Never-empty names inside a function: the file-wide ones, its literal positional parameters ($1 when every
    call passes a literal) and its local variables set from them (local SERVICE_FOLDER=$4)."""
    names = set(context["never_empty"]) | set(context["parameters"].get(function_name, ()))
    start, end = context["spans"][function_name]
    for line in context["lines"][start:end + 1]:
        assignment = re.match(r"^\s*(?:local\s+|readonly\s+|declare\s+(?:-\w+\s+)*)?([A-Za-z_]\w*)=(\S*)\s*$", line)
        if assignment and is_never_empty_value(assignment.group(2), names, context["has_errexit"]):
            names.add(assignment.group(1))
    return names


def unguarded_path_variables(arguments, never_empty):
    """Variables of rm arguments that can turn a path into / or a parent folder: a whole path part ("$dir/",
    "$a/$b", /opt/$x, */$1), not glued to a fixed part (${f}.sig), not ${x:?}. A word that is only the variable
    ("$dir", $dir) is not one: empty, rm gets "" or no argument and deletes nothing."""
    masked = mask_shell_quotes(arguments)
    found = []
    for word_match in re.finditer(r"\S+", masked):
        word = re.sub(r"\$\{\w+:\?[^}]*\}", "G", arguments[word_match.start():word_match.end()])   # ${x:?}: stops when empty
        if re.match(r"^([\"']?)\$\{?\w+\}?\1$", word):
            continue
        found.extend(match.group(1) for match in SH_PATH_VARIABLE_PATTERN.finditer(word)
                     if match.group(1) not in never_empty)
    return found


def check_bash_recursive_delete(checker, line_number, line, context, line_index=0):
    """root-path: rm -r of / or /*. empty-variable: rm -r of a variable that may be empty (unguarded_path_variables).
    Guards: ${x:?}, set -u, a test before ([ -n "$x" ], [ -d "$x" ], [[ ... && -d "$x" ]], test -e $x, also earlier on
    this line), a never-empty value (mktemp, a literal, a fixed part, $(dirname ...), a loop over literal words, a
    function parameter every call passes as a literal)."""
    if not isinstance(context, dict):   # check_bash_recursive_delete(checker, 1, line, never_empty_names)
        context = {"never_empty": set(context), "nounset": False, "lines": [line], "spans": {}, "parameters": {},
                   "has_errexit": False}
    delete_match = SH_RM_RECURSIVE_PATTERN.search(line)
    if not delete_match:
        return
    arguments = re.split(r"&&|\|\||[;|&]", delete_match.group("arguments"))[0]
    if re.search(r"(?:^|\s)['\"]?/['\"]?(?:\s|$)|(?:^|\s)['\"]?/\*", arguments):
        checker.add(BLOCKING, line_number, "SH_RM_RF_VARIABLE", "/", sub_rule="root-path")
        return
    if context["nounset"]:
        return
    function_name = function_of_line(context["spans"], line_index)
    never_empty = function_never_empty(context, function_name) if function_name else context["never_empty"]
    checked_text = "\n".join(context["lines"][:line_index + 1])
    unguarded_variables = [name for name in unguarded_path_variables(arguments, never_empty)
                           if not re.search(SH_CHECKED_VARIABLE_TEMPLATE.format(re.escape(name)), checked_text)]
    if unguarded_variables:
        checker.add(BLOCKING, line_number, "SH_RM_RF_VARIABLE", "$" + unguarded_variables[0], sub_rule="empty-variable")


# ---------- Ansible checks ----------

def yaml_items(lines):
    """(first line index, last line index, indent) of each list item that is a mapping ("- key: ...")."""
    items = []
    for start_index, line in enumerate(lines):
        item_match = YAML_ITEM_PATTERN.match(line)
        if not item_match:
            continue
        indent = len(item_match.group("indent"))
        end_index = start_index
        for next_index in range(start_index + 1, len(lines)):
            next_line = lines[next_index]
            if not next_line.strip() or next_line.lstrip().startswith(("#", "{%", "{#")):
                continue   # a comment or a Jinja line of a templated playbook ({% if %} at column 0) ends nothing
            if len(next_line) - len(next_line.lstrip()) <= indent:
                break
            end_index = next_index
        items.append((start_index, end_index, indent))
    return items


def item_keys(lines, start_index, end_index, indent):
    """Keys of the item itself (level of "- key"), as {key: (line index, value)}."""
    keys = {}
    for line_index in range(start_index, end_index + 1):
        key_match = YAML_KEY_PATTERN.match(lines[line_index])
        if not key_match:
            continue
        key_indent = len(key_match.group("indent")) + (2 if lines[line_index].lstrip().startswith("- ") else 0)
        if key_indent == indent + 2:
            keys.setdefault(key_match.group("key"), (line_index, key_match.group("value").strip()))
    return keys


def check_ansible_file(checker, source_text):
    raw_lines = source_text.splitlines()
    lines = [strip_bash_comment(line) for line in raw_lines]
    items = yaml_items(lines)
    for line_index, line in enumerate(lines):
        line_number = line_index + 1
        if not line.strip() or not checker.is_changed(line_number):
            continue
        for cert_pattern, description, sub_rule in ANSIBLE_CERT_PATTERNS if not is_local_stack(checker.file_path) \
                and not ANSIBLE_DEV_TOOLS_PATH.search(checker.file_path.replace("\\", "/")) else []:
            if cert_pattern.search(line) and not is_health_probe(lines, items, line_index) \
                    and not is_loopback_target(lines, items, line_index):
                if sub_rule == "validate-certs-off":
                    checker.add(BLOCKING, line_number, "ANSIBLE_NO_CERT_CHECK", description,
                                sub_rule="validate-certs-off")
                else:
                    checker.add(BLOCKING, line_number, "ANSIBLE_NO_CERT_CHECK", description,
                                sub_rule="cert-validation-ignore")
        legacy_match = ANSIBLE_LEGACY_MODULE_PATTERN.match(line)
        if legacy_match:
            checker.add(BLOCKING, line_number, "ANSIBLE_LEGACY_MODULE", legacy_match.group("module"),
                        sub_rule="win-domain-module")
        if not is_local_stack(checker.file_path):
            check_plain_secret(checker, line_number, line, sample_comment(raw_lines, lines, line_index),
                               lines, items, line_index)
    targets_windows = bool(ANSIBLE_WINDOWS_PATTERN.search("\n".join(lines))) or any(
        ANSIBLE_WINDOWS_MODULE.match(key) for item in items for key in item_keys(lines, *item))
    for start_index, end_index, indent in items:
        if not checker.is_changed(start_index + 1, end_index + 1):
            continue
        check_ansible_item(checker, lines, items, start_index, end_index, indent, targets_windows)
    # requirements of a local dev stack still block: every developer gets another version of the collection
    if re.search(r"(?:^|/)requirements\.ya?ml$", checker.file_path) and not is_ansible_test_path(checker.file_path):
        check_collection_versions(checker, lines)


def is_local_stack(file_path):
    """Tests, molecule, a CI test role or a local development stack (docker-compose, minikube): not deployed."""
    return is_ansible_test_path(file_path) or bool(ANSIBLE_DEV_STACK_PATH.search(file_path.replace("\\", "/")))


def is_loopback_target(lines, items, line_index):
    """The task, or the play that holds it, sends the request to this machine (url: https://127.0.0.1:15000/...):
    the certificate of a local test server (pebble, a dev container) is self-signed."""
    holders = [item for item in items if item[0] <= line_index <= item[1]]
    return any(ANSIBLE_LOOPBACK_TARGET.search("\n".join(own_lines(lines, items, item))) for item in holders)


def own_lines(lines, items, item):
    """Lines of an item without the lines of the list items inside it at the play level (the tasks of a play are
    other tasks: the url of one task is not the target of another)."""
    start_index, end_index, indent = item
    if indent > 0:
        return lines[start_index:end_index + 1]
    inner = {index for other in items if other[2] > indent and start_index < other[0] <= end_index
             for index in range(other[0], other[1] + 1)}
    return [line for index, line in enumerate(lines[start_index:end_index + 1], start_index) if index not in inner]


def sample_comment(raw_lines, lines, line_index):
    """The comment on the line and on the line above: "# change this to your own password" marks a placeholder."""
    raw_line = raw_lines[line_index]
    own_comment = raw_line[len(lines[line_index]):] if raw_line.startswith(lines[line_index]) else ""
    above = raw_lines[line_index - 1] if line_index > 0 else ""
    return own_comment + "\n" + (above if above.lstrip().startswith("#") else "")


def check_plain_secret(checker, line_number, line, comment="", lines=None, items=None, line_index=None):
    key_match = YAML_KEY_PATTERN.match(line)
    if not key_match:
        return
    key, value = key_match.group("key"), key_match.group("value").strip()
    if is_secret_key(key):
        if is_plain_secret_value(checker.file_path, key, value, comment, lines, line_index):
            if lines is not None and is_task_argument(lines, items, line_index, key):
                checker.add(BLOCKING, line_number, "ANSIBLE_PLAIN_SECRET", key, sub_rule="task-argument")
            else:
                checker.add(BLOCKING, line_number, "ANSIBLE_PLAIN_SECRET", key, sub_rule="variable-value")
        return
    if ANSIBLE_COMMAND_MODULES.match(key) or key in ("name", "when", "debug", "msg"):
        return
    for argument_match in ANSIBLE_INLINE_ARGUMENT.finditer(value):   # mysql_user: name=x password=1234
        argument_key, argument_value = argument_match.group("key"), argument_match.group("value")
        if is_secret_key(argument_key) and is_plain_secret_value(checker.file_path, argument_key, argument_value,
                                                                 comment, lines, line_index):
            checker.add(BLOCKING, line_number, "ANSIBLE_PLAIN_SECRET", argument_key, sub_rule="task-argument")
            return


def is_plain_secret_value(file_path, key, value, comment="", lines=None, line_index=None):
    """The value is the secret itself: not a template, a vault, a flag, a hash, a placeholder or a sample."""
    if not value or value.startswith(("{{", "\"{{", "'{{", "${{", "\"${{", "'${{", "!vault", "|", ">")) \
            or value in ("~", "null", "''", '""') or is_yaml_boolean(value) or value in ANSIBLE_LOCKED_PASSWORDS \
            or ANSIBLE_CRYPT_HASH_PATTERN.match(value) or is_pass_directive_address(key, value) \
            or ANSIBLE_PLACEHOLDER_SECRET.match(value.strip("'\"")) or is_sample_secret(file_path, value, comment) \
            or value.strip("'\"").lower() == key.lower() \
            or value.strip("'\"").lower() in ANSIBLE_TYPE_NAMES:   # password: 'str' of a type table
        return False
    return not (lines is not None and has_example_host_sibling(lines, line_index))


def is_task_argument(lines, items, line_index, key):
    """password: under the module of a task (win_user:, mysql_user:), not a variable (vars:, set_fact:, a list
    of users in a variable, a vars file)."""
    holder = parent_key(lines, line_index)
    item = innermost_item(items, line_index)
    if not holder or not item or holder in ANSIBLE_VARIABLE_HOLDERS or holder.endswith(".set_fact"):
        return False
    return holder in item_keys(lines, *item)


def mapping_siblings(lines, line_index):
    """Values of the keys at the same level of the same mapping as this line, as {key: value}."""
    own_indent = key_indent_of(lines[line_index])
    siblings = {}
    for step in (-1, 1):
        index = line_index + step
        while 0 <= index < len(lines):
            if not lines[index].strip():
                index += step
                continue
            indent = key_indent_of(lines[index])
            if indent is None:
                index += step
                continue
            if indent < own_indent or (step == 1 and indent == own_indent and lines[index].lstrip().startswith("- ")):
                break
            if indent == own_indent:
                key_match = YAML_KEY_PATTERN.match(lines[index])
                siblings.setdefault(key_match.group("key"), key_match.group("value").strip())
                if step == -1 and lines[index].lstrip().startswith("- "):
                    break
            index += step
    return siblings


def has_example_host_sibling(lines, line_index):
    """shop_pass: nimda next to shop_host: shop.example.com: the credentials of an example host are a sample."""
    return any(ANSIBLE_HOST_KEY.search(key) and ANSIBLE_EXAMPLE_HOST.search(value)
               for key, value in mapping_siblings(lines, line_index).items())


def is_sample_secret(file_path, value, comment=""):
    """In defaults/, docs/, examples/ and developer tools/: a placeholder value, not a real secret."""
    normalized_path = file_path.replace("\\", "/")
    if not ANSIBLE_SAMPLE_PATH.search(normalized_path) and not ANSIBLE_DEV_TOOLS_PATH.search(normalized_path):
        return False
    text = value.strip("'\"")
    return bool(ANSIBLE_SAMPLE_COMMENT.search(comment)) or len(text) < ANSIBLE_SAMPLE_MIN_LENGTH or len(set(text)) == 1 or bool(ANSIBLE_SAMPLE_SECRET.match(text))


def is_pass_directive_address(key, value):
    """nginx proxy_pass / fastcgi_pass / uwsgi_pass: 'http://backend' is an address, not a password (no user:pw@)."""
    return bool(ANSIBLE_PASS_DIRECTIVE_KEY.search(key)) and bool(ANSIBLE_ADDRESS_VALUE.match(value.strip("'\"")))


def innermost_item(items, line_index):
    containing = [item for item in items if item[0] <= line_index <= item[1]]
    return max(containing, key=lambda item: item[2]) if containing else None


def is_health_probe(lines, items, line_index):
    item = innermost_item(items, line_index)
    return bool(item) and bool(ANSIBLE_HEALTH_URL.search("\n".join(lines[item[0]:item[1] + 1])))


def key_indent_of(line):
    key_match = YAML_KEY_PATTERN.match(line)
    if not key_match:
        return None
    return len(key_match.group("indent")) + (2 if line.lstrip().startswith("- ") else 0)


def parent_key(lines, line_index):
    """The key that holds this line's key ("environment" for a variable under environment:)."""
    own_indent = key_indent_of(lines[line_index])
    for previous_index in range(line_index - 1, -1, -1):
        previous_indent = key_indent_of(lines[previous_index])
        if previous_indent is not None and previous_indent < own_indent:
            return YAML_KEY_PATTERN.match(lines[previous_index]).group("key")
    return None


def has_outer_no_log(lines, items, start_index, end_index, indent):
    """no_log: true on an enclosing block or play covers the task."""
    for outer_start, outer_end, outer_indent in items:
        if outer_start < start_index and outer_end >= end_index and outer_indent < indent:
            no_log = item_keys(lines, outer_start, outer_end, outer_indent).get("no_log")
            if no_log and re.match(r"^(?:['\"]?(?:true|yes)\b|['\"]?\{\{)", no_log[1], re.I):
                return True
    return False


def is_ansible_test_path(file_path):
    return bool(ANSIBLE_TEST_PATH_PATTERN.search(file_path.replace("\\", "/")))


def is_fact_tuning_out_of_scope(file_path):
    """Fact gathering is tuning, not a defect, where the playbook is not run against a fleet: a tests/data playbook
    (run once on a test host), a CI playbook (.github/, .forgejo/: a throwaway CI machine), and a repository of
    examples (its README says so: a reader copies the task being shown, not the play settings)."""
    normalized = file_path.replace("\\", "/")
    return is_ansible_test_path(normalized) or bool(SH_CI_PATH_PATTERN.search(normalized)) \
        or is_examples_repository(file_path)


def is_examples_repository(file_path):
    """The README at the top of the repository says it holds examples ("This repository contains Ansible examples
    ...", "This repo is a collection of sample playbooks")."""
    folder = os.path.dirname(os.path.abspath(file_path))
    if folder not in ANSIBLE_EXAMPLES_REPOSITORY_CACHE:
        root = repository_root(folder) or folder
        readme_texts = [read_text(os.path.join(root, name)) or "" for name in ANSIBLE_README_NAMES
                        if os.path.isfile(os.path.join(root, name))]
        ANSIBLE_EXAMPLES_REPOSITORY_CACHE[folder] = any(
            ANSIBLE_EXAMPLES_README_PATTERN.search(text[:ANSIBLE_README_HEAD_LENGTH]) for text in readme_texts)
    return ANSIBLE_EXAMPLES_REPOSITORY_CACHE[folder]


def check_ansible_item(checker, lines, items, start_index, end_index, indent, targets_windows):
    keys = item_keys(lines, start_index, end_index, indent)
    body_text = "\n".join(lines[start_index:end_index + 1])
    if "hosts" in keys and indent == 0 and "gather_facts" not in keys \
            and not any(key in keys for key in ANSIBLE_RULEBOOK_KEYS) and not ANSIBLE_FACT_USE_PATTERN.search(body_text) \
            and any(keys[section][1] != "[]" for section in ANSIBLE_PLAY_SECTIONS if section in keys) \
            and not is_fact_tuning_out_of_scope(checker.file_path):
        checker.add(CHECK, keys["hosts"][0] + 1, "ANSIBLE_GATHER_FACTS", sub_rule="play-without-facts")
    module_names = [key for key in keys if "." in key or key.startswith("win_") or ANSIBLE_COMMAND_MODULES.match(key)
                    or ANSIBLE_REBOOT_MODULES.match(key) or ANSIBLE_LOGGED_ARGUMENT_MODULES.match(key)]
    delegates_per_item = "delegate_to" in keys and "item" in keys["delegate_to"][1]   # one host per item: no batch
    if any(ANSIBLE_LOOP_KEYS.match(key) for key in keys) and not is_ansible_test_path(checker.file_path) \
            and not delegates_per_item:
        for module_name in module_names:
            if ANSIBLE_COMMAND_MODULES.match(module_name):
                # script-standard: each loop item is a new PowerShell process (Windows); on Linux a command per item
                # (pg_ctlcluster, kubectl annotate, dpkg) is the usual Ansible task with changed per object
                if module_name.split(".")[-1].startswith("win_") or targets_windows:
                    checker.add(CHECK, start_index + 1, "ANSIBLE_SHELL_IN_LOOP", module_name,
                                fix_hint=ANSIBLE_WINDOWS_FIX, sub_rule="command-per-item")
                break
    if any(ANSIBLE_REBOOT_MODULES.match(name) for name in module_names) and "when" not in keys:
        checker.add(CHECK, start_index + 1, "ANSIBLE_REBOOT_ALWAYS", sub_rule="reboot-without-when")
    if is_local_stack(checker.file_path) or not any(
            ANSIBLE_LOGGED_ARGUMENT_MODULES.match(name) for name in module_names):
        return
    if not module_names or re.search(r"(?im)^[ \t]*no_log[ \t]*:\s*(?:['\"]?(?:true|yes)\b|['\"]?\{\{)", body_text) \
            or has_outer_no_log(lines, items, start_index, end_index, indent):
        return
    text_lines = block_scalar_lines(lines, start_index, end_index)
    for line_index in range(start_index, end_index + 1):
        key_match = YAML_KEY_PATTERN.match(lines[line_index])
        value = key_match.group("value").strip() if key_match else ""
        if key_match and line_index not in text_lines and is_secret_key(key_match.group("key")) \
                and value and not is_yaml_boolean(value) and value not in ANSIBLE_LOCKED_PASSWORDS \
                and not is_unlogged_secret_key(lines, line_index, key_match.group("key"), value):
            if any(name.split(".")[-1] == "set_fact" for name in module_names):   # also a list inside the fact
                checker.add(BLOCKING, line_index + 1, "ANSIBLE_SECRET_NO_LOG", key_match.group("key"),
                            sub_rule="secret-fact")
            else:
                checker.add(BLOCKING, line_index + 1, "ANSIBLE_SECRET_NO_LOG", key_match.group("key"),
                            sub_rule="secret-argument")
            return


def is_unlogged_secret_key(lines, line_index, key, value):
    """A variable under environment: (not in the module arguments), a password uri/get_url mask themselves,
    a hash of the password, a flag, a type name (password: 'str' of a type table), a random nonce made in this run,
    or a fact that holds a path."""
    holder = parent_key(lines, line_index)
    return holder == "environment" or (bool(holder) and bool(ANSIBLE_URL_MODULES.match(holder))
                                       and key in ANSIBLE_URL_MASKED_KEYS) \
        or bool(ANSIBLE_NOT_SECRET_VALUE.search(value)) or bool(ANSIBLE_RANDOM_NONCE.search(value)) \
        or value.strip("'\"").lower() in ANSIBLE_TYPE_NAMES \
        or ((holder or "").split(".")[-1] == "set_fact" and is_path_variable(lines, key))


def is_path_variable(lines, name):
    """The variable is used as a folder in the file: path: '{{ secret + "/" + item }}', dest: "{{ secret }}/x"."""
    text = "\n".join(lines)
    return bool(re.search(ANSIBLE_PATH_USE_TEMPLATE.format(name=re.escape(name)), text))


def is_yaml_boolean(value):
    """Unquoted true, false, yes, no, on, off: a flag such as "secret: true" of a field definition, not a secret value
    (a quoted "yes" is a string and can be a password)."""
    return value.lower() in ("true", "false", "yes", "no", "on", "off")


def block_scalar_lines(lines, start_index, end_index):
    """Indexes of lines inside a block scalar ("key: |" or "key: >"): text, not keys of the task."""
    inside, scalar_indent = set(), None
    for line_index in range(start_index, end_index + 1):
        line = lines[line_index]
        if not line.strip():
            continue
        line_indent = len(line) - len(line.lstrip())
        if scalar_indent is not None and line_indent > scalar_indent:
            inside.add(line_index)
            continue
        scalar_indent = None
        key_match = YAML_KEY_PATTERN.match(line)
        if key_match and re.match(r"^[|>][-+0-9]*$", key_match.group("value").strip()):
            scalar_indent = len(key_match.group("indent")) + (2 if line.lstrip().startswith("- ") else 0)
    return inside


def is_secret_key(key):
    return bool(ANSIBLE_SECRET_KEY_PATTERN.match(key)) and key not in ANSIBLE_NOT_SECRET_KEYS


def check_collection_versions(checker, lines):
    for start_index, end_index, indent in yaml_items(lines) + [(index, index, len(line) - len(line.lstrip()))
                                                                for index, line in enumerate(lines)
                                                                if re.match(r"^\s*-\s+[\w]+\.[\w]+\s*$", line)]:
        if not checker.is_changed(start_index + 1, end_index + 1):
            continue
        section = section_of_line(lines, start_index)
        if section != "collections":
            continue
        item_text = "\n".join(lines[start_index:end_index + 1])
        # a local folder (type: dir) or a tarball URL (type: url: ansible-galaxy ignores version, the URL names the
        # file) has no version to pin; type: git without version installs the branch HEAD and still blocks
        if re.search(r"(?m)^[ \t]*-?[ \t]*type[ \t]*:[ \t]*['\"]?(?:dir|url)\b", item_text):
            continue
        if re.search(r"(?m)^[ \t]*version[ \t]*:", item_text):
            continue
        if re.search(r"(?m)^[ \t]*-?[ \t]*type[ \t]*:[ \t]*['\"]?git\b", item_text) \
                or re.search(ANSIBLE_GIT_SOURCE_PATTERN, item_text):
            checker.add(BLOCKING, start_index + 1, "ANSIBLE_UNPINNED_COLLECTION", collection_name(item_text),
                        sub_rule="git-no-version")
        else:
            checker.add(BLOCKING, start_index + 1, "ANSIBLE_UNPINNED_COLLECTION", collection_name(item_text),
                        sub_rule="galaxy-no-version")


def collection_name(item_text):
    """What the item installs: its name:, a bare - a.b, else the value of the first key (- source: <url>)."""
    name_match = re.search(r"(?m)^[ \t]*-?[ \t]*name[ \t]*:[ \t]*['\"]?([^'\"\s#]+)", item_text)
    if name_match:
        return name_match.group(1)
    first_match = re.match(r"\s*-\s+(?:[\w-]+\s*:\s*)?['\"]?([^'\"\s#]+)", item_text)
    return first_match.group(1) if first_match else ""


def section_of_line(lines, line_index):
    for previous_index in range(line_index, -1, -1):
        section_match = re.match(r"^(\w+)\s*:", lines[previous_index])
        if section_match:
            return section_match.group(1)
    return None


# ---------- external linters for bash and Ansible ----------

def run_shellcheck(checker, blocking_only, notes):
    shellcheck_path = find_program(["shellcheck"])
    if not shellcheck_path:
        notes.append("shellcheck not found: its rules (quoting, cd without a check and others) were not checked.")
        return
    _, output, _ = run_program([shellcheck_path, "-f", "gcc", "-x", checker.file_path], EXTERNAL_LINTER_TIMEOUT_SECONDS)
    for output_line in output.splitlines():
        line_match = SHELLCHECK_LINE_PATTERN.match(output_line)
        if not line_match or line_match.group("level") not in ("error", "warning"):
            continue
        line_number = int(line_match.group("line"))
        severity = BLOCKING if line_match.group("level") == "error" else CHECK
        if not checker.is_changed(line_number) or (blocking_only and severity != BLOCKING):
            continue
        if (line_number, SHELLCHECK_RULES_COVERED_BY_OWN.get(line_match.group("rule"))) in checker.own_codes:
            continue
        checker.findings.add(severity, checker.file_path, line_number, "shellcheck " + line_match.group("rule"),
                             line_match.group("message").rstrip(".") + ".", "follow the shellcheck rule")


def run_ansible_lint(checker, notes):
    ansible_lint_path = find_program(["ansible-lint"])
    if not ansible_lint_path:
        notes.append("ansible-lint not found (it runs on Linux): FQCN and its other rules were not checked; "
                     "run it on the Ansible control node.")
        return
    _, output, _ = run_program([ansible_lint_path, "--nocolor", "-p", checker.file_path], EXTERNAL_LINTER_TIMEOUT_SECONDS)
    for output_line in output.splitlines():
        line_match = ANSIBLE_LINT_LINE_PATTERN.match(output_line)
        if line_match and checker.is_changed(int(line_match.group("line"))):
            checker.findings.add(CHECK, checker.file_path, int(line_match.group("line")),
                                 "ansible-lint " + line_match.group("rule"),
                                 line_match.group("message").rstrip(".") + ".", "follow the ansible-lint rule")


# ---------- entry points ----------

@contextlib.contextmanager
def one_file(file_path, notes):
    """A file a rule cannot read is named as not checked; the findings of the other files stay."""
    try:
        yield
    except (LookupError, ValueError, TypeError, AttributeError, RecursionError) as error:
        notes.append(f"{file_path}: not checked to the end by the script rules, the reader failed ({type(error).__name__}: {error}).")


def check_script_file(file_path, changed_lines, is_new_file, findings, notes, blocking_only):
    """Checks one script file; returns True when the file is a script of a known kind."""
    source_text = read_text(file_path)
    kind = script_kind(file_path, source_text)
    if not kind:
        return False
    checker = ScriptChecker(file_path, changed_lines, is_new_file, findings)
    if kind == "powershell":
        check_powershell_file(checker, source_text)
    elif kind == "bash":
        check_bash_file(checker, source_text)
        run_shellcheck(checker, blocking_only, notes)
    else:
        check_ansible_file(checker, source_text)
        if not blocking_only:
            run_ansible_lint(checker, notes)
    return True


def unique_notes(notes):
    seen_notes, kept_notes = set(), []
    for note in notes:
        if note not in seen_notes:
            seen_notes.add(note)
            kept_notes.append(note)
    return kept_notes


class StandaloneFindings:
    def __init__(self):
        self.findings = []
        self.seen_keys = set()
        self.sub_rules = {}   # id of a finding tuple -> its sub-rule, for the allow comments

    def add(self, severity, file_path, line_number, code, message, fix_hint, sub_rule=""):
        key = (file_path, line_number, code, sub_rule)
        if key not in self.seen_keys:
            self.seen_keys.add(key)
            finding = (severity, file_path, line_number, code, message, fix_hint)
            self.findings.append(finding)
            self.sub_rules[id(finding)] = sub_rule


def token_allows(token, short_code, sub_rule):
    """"allow C" turns off every form of C, "allow C/S" only the form S."""
    match = SUB_RULE_PATTERN.match(token)
    if match:
        return match.group(1) == short_code and match.group(2) == sub_rule
    return token == short_code


def is_allowed_by_comment(source_lines, line_number, code, sub_rule=""):
    short_code = code.split()[-1]
    for nearby_line in (line_number, line_number - 1):
        if 1 <= nearby_line <= len(source_lines):
            allow_match = ALLOW_COMMENT_PATTERN.search(source_lines[nearby_line - 1])
            if allow_match and any(token_allows(token, short_code, sub_rule)
                                   for token in allow_match.group(1).split(",")):
                return True
    return False


def is_allowed_by_a_mark(file_path, source_lines, line_number, code, sub_rule=""):
    """A mark (false_findings.py) for the finding: the same file from the root of the repository, a rule that allows its code (as a
    comment token), and its line."""
    marks = [mark for mark in false_findings() if token_allows(mark["rule"].split()[-1], code.split()[-1], sub_rule)]
    root = repository_root(os.path.dirname(os.path.abspath(file_path))) if marks else ""
    if not root:
        return False
    relative = os.path.relpath(os.path.abspath(file_path), root).replace(os.sep, "/")
    return any(mark["file"] == relative and is_at(mark, source_lines, [line_number]) for mark in marks)


def check_standalone_files(file_arguments):
    """Whole files from the command line: (findings without allowed ones, notes, checked file count)."""
    findings, notes, checked_count = StandaloneFindings(), problems_of_passed_files() + problems_of_marks(), 0
    for file_argument in file_arguments:
        if not os.path.isfile(file_argument):
            notes.append("{}: file not found.".format(file_argument))
            continue
        try:
            file_path = os.path.relpath(file_argument).replace(os.sep, "/")
        except ValueError:   # Windows: the file is on another drive than the current folder
            file_path = os.path.abspath(file_argument).replace(os.sep, "/")
        all_lines = set(range(1, len(read_text(file_path).splitlines()) + 1))
        with one_file(file_path, notes):
            if check_script_file(file_path, all_lines, True, findings, notes, blocking_only=False):
                checked_count += 1
            else:
                notes.append("{}: not a {}, not checked.".format(file_path, "PowerShell, bash or Ansible file" if ops_areas() else "bash script"))
    kept_findings = []
    for finding in findings.findings:
        source_lines = read_text(finding[1]).splitlines()
        sub_rule = findings.sub_rules.get(id(finding), "")
        if not (is_allowed_by_comment(source_lines, finding[2], finding[3], sub_rule)
                or is_allowed_by_a_mark(finding[1], source_lines, finding[2], finding[3], sub_rule)):
            kept_findings.append(finding)
    return kept_findings, notes, checked_count


def print_standalone_report(findings, notes, checked_count):
    blocking = sorted((item for item in findings if item[0] == BLOCKING), key=lambda item: (item[1], item[2]))
    to_check = sorted((item for item in findings if item[0] == CHECK), key=lambda item: (item[1], item[2]))
    print("Script standard checks: {} blocking, {} to check, in {} files.".format(len(blocking), len(to_check),
                                                                                  checked_count))
    for_a_wrong_one = command_for_a_mark("<CODE>", "<file>:<line>") or 'the comment "review-check: allow <CODE> <reason>" on its line'
    for title, items in (("BLOCKING (fix before giving the script):", blocking),
                         ("CHECK (decide; a wrong finding: {}):".format(for_a_wrong_one), to_check)):
        if items:
            print("")
            print(title)
        for _, file_path, line_number, code, message, fix_hint in items:
            print("  {}:{} [{}] {} Fix: {}.".format(file_path, line_number, code, message, fix_hint))
    if not findings:
        print("No findings from the checks.")
    for note in unique_notes(notes):
        print("Note: " + note)


def main(arguments):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if not arguments or arguments[0] in ("-h", "--help"):
        print(__doc__ if ops_areas() else HELP_FOR_BASH)
        return 0
    print_standalone_report(*check_standalone_files(arguments))
    return 0
