"""Commands inside a string that a command of the script runs: powershell -Command "...", cmd /c "...", schtasks /tr "...",
Start-Process powershell -ArgumentList ..., New-ScheduledTaskAction -Argument ..., Invoke-Expression "...".

inner_commands(facts, command) gives [(text, node)]: the text to read as PowerShell and the node it is written in. A string that
no command runs (a message, a file content) is not given.
"""
import re

from raccode.standards.ps_facts import command_name, option, positional, simple_value
from raccode.standards.ps_syntax import read_script

POWERSHELL_PROGRAMS = {"powershell", "powershell.exe", "pwsh", "pwsh.exe"}
COMMAND_LINES = {"cmd", "cmd.exe"}
HOST_OPTIONS_WITH_VALUE = {"executionpolicy", "ep", "ex", "exec", "version", "windowstyle", "w", "inputformat", "outputformat", "configurationname", "settingsfile",
                           "workingdirectory", "wd", "psconsolefile", "encodedcommand", "e", "ec", "enc"}
TASK_PROGRAM = re.compile(r"(?i)^/tr$")
CMD_SWITCH = re.compile(r"(?i)^/[a-z](?::\w+)?$")
CMD_RUNS = re.compile(r"(?i)^/[ck]$")
CMD_SEPARATOR = re.compile(r"(?<![&>])\s&\s(?!&)")   # cmd: first & second


def program_name(command):
    return re.split(r"[\\/]", command.name or "")[-1]


def written_text(node):
    """The text of a string as the started program gets it: `$x and \\" lose the mark that kept them."""
    return node.text.replace("`$", "$").replace('`"', '"').replace('\\"', '"')


def joined(script, items):
    """The rest of a command line: one quoted text, or the words as they are written."""
    items = [item for item in items if item.kind != "redirect"]
    if len(items) == 1 and items[0].kind == "string":
        return written_text(items[0])
    return " ".join(script.source(item) for item in items)


def host_text(script, command):
    """What powershell.exe gets with -Command, "" for -File, a script block (its commands are in the tree already) or nothing."""
    index = 0
    items = command.items
    while index < len(items):
        item = items[index]
        index += 1
        if item.kind == "option":
            if item.name and "command".startswith(item.name) or item.name == "commandwithargs":
                rest = items[index:] if item.value is None else [item.value, *items[index:]]
                return "" if any(part.kind == "scriptblock" for part in rest) else joined(script, rest)
            if item.name and ("file".startswith(item.name) or "encodedcommand".startswith(item.name) and item.name not in ("ex", "exec")):
                return ""
            if item.name in HOST_OPTIONS_WITH_VALUE and item.value is None:
                index += 1
        elif item.kind == "string" and not re.search(r"(?i)\.ps1$", item.text):
            return joined(script, items[index - 1:])   # powershell "Get-Item x": -Command is what it takes without a name
        else:
            return ""
    return ""


def cmd_text(script, command):
    """What cmd.exe gets after /c or /k."""
    items = command.items
    for index, item in enumerate(items):
        if item.kind != "string" or not CMD_SWITCH.match(item.text):
            return ""
        if CMD_RUNS.match(item.text):
            return CMD_SEPARATOR.sub(" ; ", joined(script, items[index + 1:]))
    return ""


def task_text(command):
    """schtasks /create /tr "program arguments"."""
    for item, following in zip(command.items, command.items[1:]):
        if item.kind == "string" and TASK_PROGRAM.match(item.text) and following.kind == "string":
            return written_text(following)
    return ""


def started_line(facts, program, arguments):
    """The command line of Start-Process and New-ScheduledTaskAction, "" when the program is no shell."""
    program = simple_value(program)
    if program is None or program.kind != "string" or re.split(r"[\\/]", program.text.lower())[-1] not in POWERSHELL_PROGRAMS | COMMAND_LINES:
        return ""
    found = [source for source in facts.sources(arguments) if source.kind in ("string", "array")] if arguments is not None else []
    if len(found) != 1:
        return ""
    parts = found[0].items if found[0].kind == "array" else found
    if any(simple_value(part) is None or simple_value(part).kind != "string" for part in parts):
        return ""
    return re.split(r"[\\/]", program.text.lower())[-1] + " " + " ".join(written_text(simple_value(part)) for part in parts)


def inner_commands(facts, command):
    script, name, program = facts.script, command_name(command), program_name(command)
    if program in POWERSHELL_PROGRAMS:
        return [(host_text(script, command), command)]
    if program in COMMAND_LINES:
        return [(cmd_text(script, command), command)]
    if program in ("schtasks", "schtasks.exe"):
        return [(task_text(command), command)]
    if name in ("start-process", "saps", "new-scheduledtaskaction"):
        if name == "new-scheduledtaskaction":
            started, arguments = facts.option(command, "execute")[1], facts.option(command, "argument")[1]
        else:
            started, arguments = facts.option(command, "filepath")[1], facts.option(command, "argumentlist", "args")[1]
        given = positional(command)
        if started is None and given:
            started, given = given[0], given[1:]
        if arguments is None and given:
            arguments = given[0]
        return [(started_line(facts, started, arguments), command)]
    if name in ("invoke-expression", "iex"):
        given = option(command, "command")[1] or next(iter(positional(command)), None)
        texts = [source for source in facts.sources(given) if source.kind == "string"] if given is not None else []
        return [(written_text(source), source) for source in texts]
    return []


def readable(text):
    """The tree of the text, None when it is empty or no PowerShell."""
    script = read_script(text) if text.strip() else None
    return script if script is not None and script.commands else None
